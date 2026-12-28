"""Ideas for automations, found in what people do at home. For now in shadow mode: they are only noted.

Once a day this reads the new changes, looks for habits, and counts for every idea noted earlier how
often it would have run since then and how often people did the same thing themselves. So each idea is
judged on days it wasn't made from. The same look notes what could be better about the automations that
are there already, see `improvements.py`. Nothing here writes to Home Assistant or asks Claude anything.

The counting takes minutes and hundreds of MB on a small device once there are months of changes. So it runs
in a process of its own, which gives the memory back, leaves the processor to Alfred, and is the one that
Linux ends when memory runs out.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import pickle
import signal
import sys
import time
from pathlib import Path
from typing import Any, Optional

from extras import FIRST_TO_GO

from . import bridge_client as bridge
from . import admin_only, changes, devices, for_now, habits, improvements, plain_words, versions, workshop
from .config import settings
from .diagnose import find_references

log = logging.getLogger(__name__)

_EVERY = 24 * 3600
_RETRY = 600
_MAX_SECONDS = 3600  # for the counting
# The first time, the last days are left out of the search, so that there is something to judge ideas by at once
_JUDGED_DAYS = 3
_PRESENCE = {"motion", "occupancy", "presence"}
_RULES = 3  # raise it when `habits` finds other things, so that ideas from the old rules go
_BEST = 5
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
        for_now.forget()


def forget() -> None:
    """Delete everything that was kept, and stop. A look that is under way can't write any more, see may_write."""
    global _running
    with changes.open_db() as conn:
        _create_table(conn)
        for table in ("changes", "ideas", "facts", "left_out"):
            conn.execute(f"DELETE FROM {table}")
        conn.execute("INSERT INTO facts VALUES ('off', 1)")
    _running = None  # so that the next look doesn't join it
    for_now.forget()


def _group(idea_id: str, idea: dict, verdict: Optional[str]) -> tuple:
    """Ideas with the same group are one row on the page, with one verdict: one automation could do them all."""
    if idea["kind"] == "after":
        return verdict, "after", idea["trigger"], idea["to"], idea["only"], bool(idea.get("steady")), bool(idea.get("is_unsure"))
    if idea["kind"] == "better":
        return verdict, "better", idea["automation"]
    return verdict, "blind" if idea["kind"] == "blind" else idea_id


def judge(idea_id: str, verdict: Optional[str]) -> bool:
    with changes.open_db() as conn:
        _create_table(conn)
        groups = {i: _group(i, json.loads(idea), was) for i, idea, was in conn.execute("SELECT id, idea, verdict FROM ideas")}
        same = [(verdict, i) for i, group in groups.items() if group == groups.get(idea_id)]
        conn.executemany("UPDATE ideas SET verdict = ? WHERE id = ?", same)
        return bool(same)


def _id(idea: dict) -> str:
    # One idea per action, so that a slightly different one tomorrow doesn't start over
    what = [idea["kind"], idea["id"]] if "id" in idea else [idea.get("ids", idea["kind"]), idea.get("state")]
    return hashlib.sha256(json.dumps(what).encode()).hexdigest()[:16]


async def _automations(entities: list[dict]) -> list[improvements.Automation]:
    """Every automation that can be read, now or from its last saved version, with the entities it mentions."""
    configs, resolved = await workshop.read_configs(await bridge.list_automations(), or_saved=True)
    changed = _changed()

    def mentioned(part: Any) -> frozenset[str]:
        found, opaque = find_references(part, set())
        return frozenset(found | {i for o in opaque if (i := (resolved.get(o) or {}).get("entity_id"))})

    found = []
    for e in entities:
        attributes = e.get("attributes") or {}
        key = str(attributes.get("id"))
        if e["entity_id"].startswith("automation.") and (config := configs.get(key)):
            found.append(improvements.Automation(
                e["entity_id"], e["state"] == "on", config, mentioned(plain_words.triggers(config) + plain_words.conditions(config)), mentioned(config),
                changed.get(key, 0), improvements.timestamp(attributes.get("last_triggered"))))
    return found


def _changed() -> dict[str, float]:
    """When each automation was last edited, by its id. The first version is only when the app first saw it."""
    return {v["entry_id"]: improvements.timestamp(v["last_saved"]) or 0 for v in versions.list_entries()
            if v["kind"] == "automation" and v["versions"] > 1}


def _think(entities: list[dict], place: habits.Home, automations: list[improvements.Automation], now: float, look: float) -> None:
    rows = changes.since()
    known = {e["entity_id"]: e for e in entities}
    device = {i: e.get("device_name") for i, e in known.items()}
    options = {
        "never": frozenset(i for i, e in known.items() if any(map(devices.is_risky_itself, admin_only.reach(e, known)))) | ({r["id"] for r in rows} - known.keys()),
        "same_device": lambda a, ids: bool(device.get(a)) and any(device.get(i) == device[a] for i in ids),
        "automated": lambda trigger, ids: any(trigger in a.mentions and a.mentions.intersection(ids) for a in automations),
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

    def find(rows: list[dict]) -> list[dict]:
        sure = habits.find(rows, place, **options)
        known_ids = {_id(i) for i in sure}
        return sure + [{**i, "is_unsure": True} for i in habits.find(rows, place, **options, limits=habits.UNSURE) if _id(i) not in known_ids]

    noted: list[tuple[dict, float]] = []
    with changes.open_db() as conn:
        _create_table(conn)
        has_new_rules = changes.get_fact("rules") != _RULES
        earlier = {i: (json.loads(idea), at) for i, idea, at in conn.execute(
            "SELECT id, idea, noted_at FROM ideas WHERE verdict IS NOT NULL OR NOT ?", (has_new_rules,))}
    if not earlier or has_new_rules:
        until = now - _JUDGED_DAYS * 86400
        noted += [(i, until) for i in find([r for r in rows if r["t"] < until])]
    noted += [(i, now) for i in find([r for r in rows if r["t"] > now - _SEARCHED_DAYS * 86400])]

    recent = [r for r in rows if r["t"] > now - 14 * 86400]
    blind = habits.blind_sensors(recent, place, rooms)
    facts = [{"kind": "blind", **f} for f in blind]
    people = [i for i in known if i.startswith("person.")]
    if away := habits.away_but_active(recent, place, people, sensors):
        facts.append({"kind": "away", **away})
    facts += improvements.find(rows, place, automations, never=options["never"], sensors=sensors, people=set(people), blind=blind, away=away, now=now)

    # All the counting comes before the writing, which others have to wait for
    for idea, at in noted:
        was, _ = earlier.setdefault(_id(idea), (idea, at))
        if was.get("trigger") == idea.get("trigger") and "steady" in idea:
            was["steady"] = idea["steady"]  # clearer with every day
        if not idea.get("is_unsure"):
            was.pop("is_unsure", None)
    judged = [(*habits.check(idea, rows, place, at), i) for i, (idea, at) in earlier.items() if "ids" in idea]
    # What isn't seen any more goes, unless it once was a clear habit
    seen = {_id(i) for i in facts + [i for i, _ in noted]}
    # An automation that is there but couldn't be read says nothing about what was found earlier
    unread = {i for i, e in known.items() if i.startswith("automation.") and e["state"] == "on"} - {a.id for a in automations}
    stopped = [(i,) for i, (idea, _) in earlier.items() if ("ids" not in idea or idea.get("is_unsure"))
               and i not in seen and idea.get("automation") not in unread]
    with changes.open_db() as conn:
        if not changes.may_write(conn, look):
            return
        if has_new_rules:
            conn.execute("DELETE FROM ideas WHERE verdict IS NULL")
        conn.executemany("INSERT OR IGNORE INTO ideas (id, idea, noted_at) VALUES (?, ?, ?)",
                         [(_id(i), json.dumps(i), at) for i, at in noted])
        conn.executemany("UPDATE ideas SET idea = ? WHERE id = ?",
                         [(json.dumps(idea), i) for i, (idea, _) in earlier.items() if "ids" in idea])
        conn.executemany("INSERT INTO ideas (id, idea, noted_at) VALUES (?, ?, ?) ON CONFLICT(id) DO UPDATE SET idea = excluded.idea",
                         [(_id(f), json.dumps(f), now) for f in facts])
        conn.executemany("UPDATE ideas SET ran = ?, right = ? WHERE id = ?", judged)
        conn.executemany("DELETE FROM ideas WHERE id = ? AND verdict IS NULL", stopped)
        conn.execute("INSERT OR REPLACE INTO facts VALUES ('looked_at', ?), ('rules', ?)", (now, _RULES))


class NotEnoughMemory(Exception):
    """Linux ended the counting to free memory."""


async def _think_apart(*inputs: Any) -> None:
    """`_think` in a process of its own. It gets no keys, and `may_write` still stops it from writing."""
    process = await asyncio.create_subprocess_exec(
        *FIRST_TO_GO, sys.executable, "-m", "backend.ideas",
        cwd=Path(__file__).resolve().parent.parent,
        env={"PATH": os.environ.get("PATH", ""), "SESSION_DB_PATH": str(Path(settings.session_db_path).resolve())},
        stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, errors = await asyncio.wait_for(process.communicate(pickle.dumps(inputs)), _MAX_SECONDS)
    finally:
        if process.returncode is None:
            process.kill()
            await process.wait()
    if process.returncode == -signal.SIGKILL:
        raise NotEnoughMemory("there wasn't enough free memory on this device to look for ideas")
    if process.returncode:
        raise RuntimeError(f"the counting failed: {errors.decode(errors='replace')[-2000:]}")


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
        await _think_apart(entities, place, await _automations(entities), time.time(), look)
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
                if changes.get_fact("rules") != _RULES:
                    due = 0  # after an update, or the page would show ideas from the old rules for a day
                if due <= 0:
                    await start_look()
                    due = _EVERY
                wait = min(due, 3600)  # it can be turned off and on in between
        except NotEnoughMemory as exc:
            log.warning("ideas: %s; the next try is tomorrow", exc)
            wait = _EVERY  # trying every few minutes would keep the device short of memory
        except Exception as exc:
            log.warning("ideas: could not look: %r", exc)
        await asyncio.sleep(max(wait, 60))


def _duration(seconds: float) -> str:
    if seconds < 90:
        return f"{max(1, round(seconds))} seconds"
    return f"{round(seconds / 60)} minutes"


def _action(idea: dict, name) -> str:
    names = [name(i) for i in idea["ids"]]
    what = " and ".join(names) if len(names) < 3 else f"{names[0]} and {len(names) - 1} more"
    kind, state = idea["ids"][0].split(".", 1)[0], idea["state"]
    if kind == "scene":
        return f"start {what}"
    if kind == "cover" and state in ("open", "closed"):
        return f"{'open' if state == 'open' else 'close'} {what}"
    return f"turn {state} {what}" if state in ("on", "off") else f"set {what} to {state}"


def _describe(idea: dict, name) -> tuple[str, str]:
    """An idea as (what to do, why), without a model."""
    if idea["kind"] == "undone":  # only if someone judged it before there was `improvements`
        return (f"People undo what an automation does to {name(idea['id'])}",
                f"An automation switched it {idea['runs']} times in two weeks. On {idea['undone']} days someone switched it back within 5 minutes.")
    if idea["kind"] == "blind":
        return (f"Don't rely on {name(idea['id'])} alone",
                f"Someone used a switch in {idea['room']} {idea['presses']} times in two weeks. {idea['missed']} times it noticed nobody. "
                "Presses from a phone count too, so some of those can be from elsewhere.")
    if idea["kind"] == "away":
        return ("Check more than phones before treating the home as empty",
                f"Everyone's phone was away {idea['times']} times in two weeks. {idea['active']} of those times a sensor or switch still noticed someone.")
    then = _action(idea, name)
    only = f" {idea['only']}" if idea["only"] else ""
    days = f"You did this on {idea['right']} of {idea['ran']} days."
    if idea["kind"] == "after":
        often = f"{idea['right']} of {idea['ran']} times, usually after {_duration(idea['delay'])}."
        to = {"on": "turns on", "off": "turns off", "home": "comes home", "away": "leaves", "open": "opens", "closed": "closes"}.get(idea["to"], f"changes to {idea['to']}")
        return (f"When {name(idea['trigger'])} {to}{only}, {then}",
                f"This happened {often} The time in between hardly varies, so something else probably does it already, "
                "such as the lamps' own app, or one switch works both." if idea.get("steady") else f"You did this {often}")
    if idea["kind"] == "clock":
        minutes = round(idea["at"] / 60) + 240
        return f"At about {minutes // 60 % 24:02}:{minutes % 60:02}{only}, {then}", days
    minutes = round(idea["at"] / 60)
    return f"{abs(minutes)} minutes {'before' if minutes < 0 else 'after'} sunset{only}, {then}", days


def _describe_all(ideas: list[dict], name) -> tuple[str, str, list[str]]:
    """Ideas of one group as (what to do, why, one line for each)."""
    if len(ideas) == 1:
        return *_describe(ideas[0], name), []
    if ideas[0]["kind"] == "blind":
        return (f"Don't rely on these {len(ideas)} sensors alone",
                "Someone used a switch in the same room and they noticed nobody. Presses from a phone count too, "
                "so some of those can be from elsewhere.",
                [f"{name(i['id'])} in {i['room']}: missed {i['missed']} of {i['presses']}" for i in ideas])
    first, why = _describe(ideas[0], name)
    others = [_action(i, name) for i in ideas[1:]]
    title = f"{first} and {others[0]}" if len(others) == 1 else f"{first} and {len(others)} more things"
    why = "One automation could do all of this." if not ideas[0].get("steady") else (
        "The time in between hardly varies, so something else probably does this already, such as the lamps' own app.")
    lines = [_action(i, name) + f": {i['right']} of {i['ran']} times, usually after {_duration(i['delay'])}" for i in ideas]
    return title, why, [line[0].upper() + line[1:] for line in lines]


def _worth(row: dict, now: float) -> float:
    """How many presses it would save a day, less the times it would be wrong."""
    idea = row["idea"]
    days = idea.get("span", _JUDGED_DAYS) + max(0, now - row["noted_at"]) / 86400
    return (2 * (idea["right"] + (row["right"] or 0)) - idea["ran"] - (row["ran"] or 0)) / days


def _improvements(groups: dict[tuple, list], names: dict[str, str], changed: dict[str, float], looked_at: float, now: float) -> list[dict]:
    """One row for each automation that could be better, what gets in the way most often first."""
    sections: dict[str, list] = {"best": [], "judged": []}
    for (verdict, _, automation), found in groups.items():
        # What was seen before someone changed it says nothing about how it is now. The next look counts again
        if automation not in names or not verdict and changed.get(automation, 0) + 1 > looked_at:  # versions are saved to the second
            continue
        found.sort(key=lambda f: (-improvements.worth(f[1]), f[0]))
        said = [improvements.describe(f, lambda i: names.get(i, i), now) for _, f in found]
        seen = " ".join(improvements.for_claude(f, now) for _, f in found)
        sections["judged" if verdict else "best"].append((-sum(improvements.worth(f) for _, f in found), names[automation], {
            "id": min(i for i, _ in found), "entity_id": automation, "name": names[automation], "verdict": verdict,
            "why": said[0][0] + (f", and {len(said) - 1} more" if len(said) > 1 else ""), "lines": [text for _, text in said],
            "ask": f"Suggest how to improve my automation {automation}. This is what Alfred counted: {seen}",
        }))
    for found in sections.values():
        found.sort(key=lambda i: i[:2])
    sections["more"] = sections["best"][_BEST:]
    del sections["best"][_BEST:]
    return [{**item, "section": section} for section, found in sections.items() for *_, item in found]


async def overview() -> dict[str, Any]:
    """Every idea for the page, the best first. `section` says under which heading."""
    entities, _ = await bridge.get_entities()
    names = {e["entity_id"]: (e.get("attributes") or {}).get("friendly_name") or e["entity_id"] for e in entities}
    with changes.open_db() as conn:
        _create_table(conn)
        rows = conn.execute("SELECT id, idea, noted_at, ran, right, verdict FROM ideas").fetchall()
        kept, first = conn.execute("SELECT COUNT(*), MIN(at) FROM changes").fetchone()
        [left_out] = conn.execute("SELECT COUNT(*) FROM left_out").fetchone()
    now, groups, better = time.time(), {}, {}
    for idea_id, idea, noted_at, ran, right, verdict in rows:
        idea = json.loads(idea)
        if idea["kind"] == "better":
            better.setdefault(_group(idea_id, idea, verdict), []).append((idea_id, idea))
            continue
        groups.setdefault(_group(idea_id, idea, verdict), []).append(
            {"id": idea_id, "idea": idea, "noted_at": noted_at, "ran": ran, "right": right})
    sections: dict[str, list] = {"best": [], "noticed": [], "more": [], "automated": [], "judged": []}
    for (verdict, *_), group in groups.items():
        can_do = "ids" in group[0]["idea"]
        if can_do:
            group.sort(key=lambda r: (-_worth(r, now), r["id"]))
        name, why, lines = _describe_all([r["idea"] for r in group], lambda i: names.get(i, i))
        is_unsure = bool(group[0]["idea"].get("is_unsure"))
        section = "judged" if verdict else "noticed" if not can_do else "automated" if group[0]["idea"].get("steady") else "more" if is_unsure else "best"
        sections[section].append((-sum(_worth(r, now) for r in group) if can_do else 0, name, {
            "id": min(r["id"] for r in group), "name": name, "why": why, "lines": lines, "verdict": verdict, "is_unsure": is_unsure,
            "noted_at": max(r["noted_at"] for r in group),
            "since": {k: sum(r[k] or 0 for r in group) for k in ("ran", "right")} if can_do else None,
        }))
    for found in sections.values():
        found.sort(key=lambda i: i[:2])
    looked_at, edits = changes.get_fact("looked_at"), _changed()
    changed = {e["entity_id"]: edits.get(str((e.get("attributes") or {}).get("id")), 0) for e in entities if e["entity_id"].startswith("automation.")}
    sections["more"][:0] = sections["best"][_BEST:]  # the less certain ones come last
    del sections["best"][_BEST:]
    return {
        "improvements": _improvements(better, names, changed, looked_at or 0, now),
        "ideas": [{**idea, "section": section} for section, found in sections.items() for *_, idea in found],
        "is_watching": is_watching(), "is_looking": bool(_running and not _running.done()),
        "has_failed": bool(_running and _running.done() and not _running.cancelled() and _running.exception()),
        "left_out": left_out, "read_at": changes.get_fact("read_at"),
        "looked_at": looked_at,
        "changes": kept, "first_change": first, "keep_days": changes.KEEP_DAYS,
    }


if __name__ == "__main__":  # started by _think_apart
    os.nice(10)
    _think(*pickle.load(sys.stdin.buffer))
