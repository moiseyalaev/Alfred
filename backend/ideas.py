"""Ideas for automations, found in what people do at home. For now in shadow mode: they are only noted.

Once a day this reads the new changes, looks for habits, and counts for every idea noted earlier how
often it would have run since then and how often people did the same thing themselves. So each idea is
judged on days it wasn't made from. Nothing here writes to Home Assistant or asks Claude anything.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from typing import Any, Optional

from . import bridge_client as bridge
from . import admin_only, changes, devices, habits, versions
from .diagnose import find_references

log = logging.getLogger(__name__)

_EVERY = 24 * 3600
_RETRY = 600
# The first time, the last days are left out of the search, so that there is something to judge ideas by at once
_JUDGED_DAYS = 3
_PRESENCE = {"motion", "occupancy", "presence"}
_SEARCHED_DAYS = 45  # more finds hardly anything new and takes longer
_look_lock = asyncio.Lock()
_running: Optional[asyncio.Task] = None


def _create_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS ideas (id TEXT PRIMARY KEY, idea TEXT NOT NULL, noted_at REAL NOT NULL, "
        "ran INTEGER NOT NULL DEFAULT 0, right INTEGER NOT NULL DEFAULT 0, verdict TEXT)"
    )


def is_watching() -> bool:
    return changes.get_fact("off") != 1


def set_watching(on: bool) -> None:
    global _running
    with changes.open_db() as conn:
        conn.execute("INSERT OR REPLACE INTO facts VALUES ('off', ?)", (0 if on else 1,))
        if not on:
            conn.execute("DELETE FROM facts WHERE name = 'look'")  # stops the one under way
    if not on:
        _running = None  # so that the next look doesn't join it


def forget() -> None:
    """Delete everything that was kept, and stop. A look that is under way can't write any more, see may_write."""
    global _running
    with changes.open_db() as conn:
        _create_table(conn)
        for table in ("changes", "ideas", "facts", "left_out"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("INSERT INTO facts VALUES ('off', 1)")
    _running = None  # so that the next look doesn't join it


def judge(idea_id: str, verdict: Optional[str]) -> bool:
    with changes.open_db() as conn:
        _create_table(conn)
        return conn.execute("UPDATE ideas SET verdict = ? WHERE id = ?", (verdict, idea_id)).rowcount == 1


def _id(idea: dict) -> str:
    # One idea per action, so that a slightly different one tomorrow doesn't start over
    what = [idea["kind"], idea["id"]] if "id" in idea else [idea.get("ids", idea["kind"]), idea.get("state")]
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()[:16]


async def _automated() -> list[set[str]]:
    """What each automation mentions, to leave out what one does already."""
    found = []
    for listed in await bridge.list_automations():
        try:
            config = await versions.read_listed("automation", listed)
        except Exception as exc:
            log.warning("ideas: could not read automation %s: %s", listed.get("id"), exc)
            continue
        found.append(find_references(config or {}, set())[0])
    return found


def _think(entities: list[dict], place: habits.Home, automations: list[set[str]], now: float, look: float) -> None:
    rows = changes.since()
    known = {e["entity_id"]: e for e in entities}
    device = {i: e.get("device_name") for i, e in known.items()}
    options = {
        "never": frozenset(i for i, e in known.items() if any(map(devices.is_risky_itself, admin_only.reach(e, known)))) | ({r["id"] for r in rows} - known.keys()),
        "same_device": lambda a, ids: bool(device.get(a)) and any(device.get(i) == device[a] for i in ids),
        "automated": lambda trigger, ids: any(trigger in used and used.intersection(ids) for used in automations),
    }
    rooms: dict[str, dict[str, list[str]]] = {}
    for i, e in known.items():
        if room := e.get("area_name"):
            inside = rooms.setdefault(room, {"sensors": [], "devices": []})
            if (e.get("attributes") or {}).get("device_class") in _PRESENCE:
                inside["sensors"].append(i)
            elif i.split(".", 1)[0] in ("light", "fan", "switch"):
                inside["devices"].append(i)
    sensors = {i for inside in rooms.values() for i in inside["sensors"]}

    noted: list[tuple[dict, float]] = []
    with changes.open_db() as conn:
        _create_table(conn)
        earlier = {i: (json.loads(idea), at) for i, idea, at in conn.execute("SELECT id, idea, noted_at FROM ideas")}
    if not earlier:
        until = now - _JUDGED_DAYS * 86400
        noted += [(i, until) for i in habits.find([r for r in rows if r["t"] < until], place, **options)]
    noted += [(i, now) for i in habits.find([r for r in rows if r["t"] > now - _SEARCHED_DAYS * 86400], place, **options)]

    recent = [r for r in rows if r["t"] > now - 14 * 86400]
    facts = [{"kind": "undone", **f} for f in habits.undone(recent, place)]
    facts += [{"kind": "blind", **f} for f in habits.blind_sensors(recent, place, rooms)]
    people = [i for i in known if i.startswith("person.")]
    if away := habits.away_but_active(recent, place, people, sensors):
        facts.append({"kind": "away", **away})

    # All the counting comes before the writing, which others have to wait for
    for idea, at in noted:
        earlier.setdefault(_id(idea), (idea, at))
    judged = [(*habits.check(idea, rows, place, at), i) for i, (idea, at) in earlier.items() if "ids" in idea]
    stopped = [(i,) for i, (idea, _) in earlier.items() if "ids" not in idea and i not in {_id(f) for f in facts}]
    with changes.open_db() as conn:
        if not changes.may_write(conn, look):
            return
        conn.executemany("INSERT OR IGNORE INTO ideas (id, idea, noted_at) VALUES (?, ?, ?)",
                         [(_id(i), json.dumps(i), at) for i, at in noted])
        conn.executemany("INSERT INTO ideas (id, idea, noted_at) VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET idea = excluded.idea",
                         [(_id(f), json.dumps(f), now) for f in facts])
        conn.executemany("UPDATE ideas SET ran = ?, right = ? WHERE id = ?", judged)
        conn.executemany("DELETE FROM ideas WHERE id = ? AND verdict IS NULL", stopped)
        conn.execute("INSERT OR REPLACE INTO facts VALUES ('looked_at', ?)", (now,))


async def look() -> None:
    """Read what is new, note new ideas and judge the earlier ones."""
    async with _look_lock:
        started, look = time.monotonic(), time.time()
        with changes.open_db() as conn:  # in one step, or someone could turn it off in between
            conn.execute("INSERT OR REPLACE INTO facts SELECT 'look', ? WHERE NOT EXISTS "
                         "(SELECT 1 FROM facts WHERE name = 'off' AND value = 1)", (look,))
        if changes.get_fact("look") != look:
            return
        entities, registry_available = await bridge.get_entities()
        if not registry_available:
            raise RuntimeError("the bridge doesn't know rooms and devices yet")
        new = await changes.read_new(entities, look)
        if changes.get_fact("look") != look:
            return
        where = await bridge.get_home()
        place = habits.Home(where["time_zone"], where["latitude"], where["longitude"])
        # In a thread, because this can take seconds on a Raspberry Pi
        await asyncio.to_thread(_think, entities, place, await _automated(), time.time(), look)
        log.info("ideas: %d new changes, looked in %.1f s", new, time.monotonic() - started)


def start_look() -> asyncio.Task:
    """The look that is under way, or a new one. The first one reads ten days and can take minutes."""
    global _running
    if _running is None or _running.done():
        _running = asyncio.create_task(look())
    return _running


async def look_forever() -> None:
    while True:
        wait: float = _RETRY
        try:
            if is_watching():
                due = (changes.get_fact("looked_at") or 0) + _EVERY - time.time()
                if due <= 0:
                    await start_look()
                    due = _EVERY
                wait = min(due, 3600)  # it can be turned off and on in between
        except Exception as exc:
            log.warning("ideas: could not look: %s", exc)
        await asyncio.sleep(max(wait, 60))


def _duration(seconds: float) -> str:
    if seconds < 90:
        return f"{max(1, round(seconds))} seconds"
    return f"{round(seconds / 60)} minutes"


def _describe(idea: dict, name) -> tuple[str, str]:
    """An idea as (what to do, why), without a model."""
    if idea["kind"] == "undone":
        return (f"People undo what an automation does to {name(idea['id'])}",
                f"An automation switched it {idea['runs']} times in two weeks. On {idea['undone']} days someone switched it back within 5 minutes.")
    if idea["kind"] == "blind":
        return (f"Don't rely on {name(idea['id'])} alone",
                f"Someone used a switch in {idea['room']} {idea['presses']} times in two weeks. {idea['missed']} times it noticed nobody. "
                "Presses from a phone count too, so some of those can be from elsewhere.")
    if idea["kind"] == "away":
        return ("Check more than phones before treating the home as empty",
                f"Everyone's phone was away {idea['times']} times in two weeks. {idea['active']} of those times a sensor or switch still noticed someone.")
    names = [name(i) for i in idea["ids"]]
    what = " and ".join(names) if len(names) < 3 else f"{names[0]} and {len(names) - 1} more"
    is_scene = idea["ids"][0].startswith("scene.")
    then = f"start {what}" if is_scene else f"turn {idea['state']} {what}" if idea["state"] in ("on", "off") else f"set {what} to {idea['state']}"
    only = f" {idea['only']}" if idea["only"] else ""
    days = f"You did this on {idea['right']} of {idea['ran']} days."
    if idea["kind"] == "after":
        to = {"on": "turns on", "off": "turns off", "home": "comes home", "away": "leaves"}.get(idea["to"], f"changes to {idea['to']}")
        return (f"When {name(idea['trigger'])} {to}{only}, {then}",
                f"You did this {idea['right']} of {idea['ran']} times, usually after {_duration(idea['delay'])}.")
    if idea["kind"] == "clock":
        minutes = round(idea["at"] / 60) + 240
        return f"At about {minutes // 60 % 24:02}:{minutes % 60:02}{only}, {then}", days
    minutes = round(idea["at"] / 60)
    return f"{abs(minutes)} minutes {'before' if minutes < 0 else 'after'} sunset{only}, {then}", days


async def overview() -> dict[str, Any]:
    """Every idea for the page, those not judged yet first."""
    entities, _ = await bridge.get_entities()
    names = {e["entity_id"]: (e.get("attributes") or {}).get("friendly_name") or e["entity_id"] for e in entities}
    with changes.open_db() as conn:
        _create_table(conn)
        rows = conn.execute("SELECT id, idea, noted_at, ran, right, verdict FROM ideas").fetchall()
        kept, first = conn.execute("SELECT COUNT(*), MIN(at) FROM changes").fetchone()
        [left_out] = conn.execute("SELECT COUNT(*) FROM left_out").fetchone()
    ideas = []
    for idea_id, idea, noted_at, ran, right, verdict in rows:
        idea = json.loads(idea)
        name, why = _describe(idea, lambda i: names.get(i, i))
        ideas.append({
            "id": idea_id, "name": name, "why": why, "noted_at": noted_at, "verdict": verdict,
            "since": {"ran": ran, "right": right} if "ids" in idea else None,
        })
    return {
        "ideas": sorted(ideas, key=lambda i: (i["verdict"] is not None, i["since"] is None, -i["noted_at"], i["name"])),
        "is_watching": is_watching(), "is_looking": bool(_running and not _running.done()),
        "has_failed": bool(_running and _running.done() and not _running.cancelled() and _running.exception()),
        "left_out": left_out, "read_at": changes.get_fact("read_at"),
        "looked_at": changes.get_fact("looked_at"),
        "changes": kept, "first_change": first, "keep_days": changes.KEEP_DAYS,
    }
