"""What changed at home and who did it, kept longer than Home Assistant keeps it.

Home Assistant forgets after 10 days, too soon to learn someone's habits. This keeps one short row per
change of what a habit can be made of: switches, doors, motion, and whether people are home. That says
a lot about the people who live here, so only what is needed is kept, for `KEEP_DAYS`, in a file that
only the app can read. It says which person was home or away, but not where, and not who switched
something. Nothing here is sent to Claude.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

import httpx

from . import bridge_client as bridge
from . import home
from .config import settings

log = logging.getLogger(__name__)

KEEP_DAYS = 90
MAX_ROWS = 300_000  # the newest ones
_MAX_PER_DAY = 500  # of one entity; more is a fault, such as a switch that flaps
_MAX_ALL_PER_DAY = 4000  # what changes most often is left out until the rest fits
_LEFT_OUT_DAYS = 30  # then it gets another chance
_FIRST_DAYS = 10  # what Home Assistant keeps, unless someone changed that
_OVERLAP = 900  # seconds; Home Assistant writes changes down in batches
_IDS_AT_ONCE = 25  # so that one answer stays small enough for a Raspberry Pi

_KINDS = {
    "light", "switch", "fan", "humidifier", "climate", "cover", "lock", "media_player", "scene",
    "binary_sensor", "input_boolean", "person",
}
# Sensors about devices, not about what happens in the home
_NOT_ABOUT_PEOPLE = {
    "battery", "battery_charging", "connectivity", "cold", "heat", "plug", "power", "problem", "running", "safety",
    "tamper", "update",
}
_ABOUT_PEOPLE = {"motion", "occupancy", "presence", "door", "garage_door", "opening", "window", "lock"}
_SIDE_KINDS = {"media_player", "climate", "input_boolean"}
_lock = asyncio.Lock()


@contextmanager
def open_db() -> Iterator[sqlite3.Connection]:
    path = Path(settings.session_db_path).with_name("changes.db")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(mode=0o600)
    conn = sqlite3.connect(path, timeout=30)
    try:
        with conn:
            conn.execute("PRAGMA secure_delete = ON")  # what is forgotten is gone from the file too
            conn.execute(
                "CREATE TABLE IF NOT EXISTS changes (at REAL, entity_id TEXT, state TEXT NOT NULL, "
                "who TEXT NOT NULL, cause TEXT, PRIMARY KEY (at, entity_id)) WITHOUT ROWID"
            )
            conn.execute("CREATE TABLE IF NOT EXISTS facts (name TEXT PRIMARY KEY, value REAL)")
            conn.execute("CREATE TABLE IF NOT EXISTS left_out (entity_id TEXT PRIMARY KEY, at REAL NOT NULL)")
            yield conn
    finally:
        conn.close()


def get_fact(name: str) -> float | None:
    with open_db() as conn:
        row = conn.execute("SELECT value FROM facts WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def followed(entities: list[dict]) -> list[str]:
    """The entities whose changes are kept."""
    return [
        e["entity_id"] for e in entities
        if e["entity_id"].split(".", 1)[0] in _KINDS and not e.get("category") and not e.get("hidden")
        and (not e["entity_id"].startswith("binary_sensor.")
             or (e.get("attributes") or {}).get("device_class") not in _NOT_ABOUT_PEOPLE)
    ]


def _rows(entries: list[dict]) -> list[tuple]:
    """The logbook as (at, entity id, state, who, cause). `who`: person, automation, script, scene, device or unknown.

    Unknown is a wall switch, a remote or another app such as Hue's: Home Assistant can't tell them apart."""
    found = [(datetime.fromisoformat(e["when"]).timestamp(), e) for e in entries if e.get("entity_id") and e.get("state")]
    scenes = sorted((t, e["entity_id"]) for t, e in found if e["entity_id"].startswith("scene."))
    rows = []
    for t, e in found:
        who, source, domain = home._who(e, {})["by"], e.get("context_entity_id"), e.get("context_domain")
        cause = source if who in ("automation", "script", "scene") else None  # else it could name a person
        if who == "person" and domain == "scene" and not e["entity_id"].startswith("scene."):
            # Home Assistant names the person here, not the scene, which was just before
            near = [s for s in scenes[:bisect_left(scenes, (t + 1,))] if t - s[0] < 5]
            who, cause = "scene", near[-1][1] if near else None
        state = "used" if e["entity_id"].startswith("scene.") else str(e["state"])[:50]
        if e["entity_id"].startswith("person."):
            state = "home" if state == "home" else state if state in ("unknown", "unavailable") else "away"  # not where
        rows.append((t, e["entity_id"], state, who, cause))
    return rows


async def _read(ids: list[str], hours: float, until: float) -> list[tuple]:
    try:
        return _rows(await bridge.get_logbook(ids, hours, until))
    except httpx.HTTPError:
        if len(ids) == 1:
            raise
        # Usually too much for one answer. When Home Assistant is down, the first single one fails too.
        half = len(ids) // 2
        return await _read(ids[:half], hours, until) + await _read(ids[half:], hours, until)


def _too_many(rows: list[tuple], days: float, entities: dict[str, dict]) -> list[str]:
    """What changes so often that it would crowd out the rest, or make the search too slow for a Raspberry Pi."""
    per_day = {i: n / days for i, n in Counter(r[1] for r in rows).items()}
    out = [i for i, n in per_day.items() if n > _MAX_PER_DAY]
    left = sum(n for i, n in per_day.items() if i not in out)

    def matters(i: str) -> bool:  # what people do or are noticed by goes last
        kind = i.split(".", 1)[0]
        return kind not in _SIDE_KINDS and (
            kind != "binary_sensor" or (entities[i].get("attributes") or {}).get("device_class") in _ABOUT_PEOPLE)
    for i in sorted(per_day.keys() - set(out), key=lambda i: (matters(i), -per_day[i])):
        if left <= _MAX_ALL_PER_DAY:
            break
        out.append(i)
        left -= per_day[i]
    return out


def may_write(conn: sqlite3.Connection, look: float) -> bool:
    """Whether this look may still keep something. "Forget everything" deletes the note it left.

    An UPDATE, so that nobody can forget between this check and what the look writes next."""
    return conn.execute("UPDATE facts SET value = value WHERE name = 'look' AND value = ?", (look,)).rowcount == 1


async def read_new(entities: list[dict], look: float) -> int:
    """Read what happened since the last time, and forget what is too old. Returns how much was new.

    A day at a time, oldest first, and each day is kept as soon as it is read. Ten days of a busy home
    are too much for one answer, and after a failure the next try goes on from there. `look`: see may_write."""
    async with _lock:
        known, new, now = {e["entity_id"]: e for e in entities}, 0, time.time()
        with open_db() as conn:
            conn.execute("DELETE FROM left_out WHERE at < ?", (now - _LEFT_OUT_DAYS * 86400,))
        start = max(get_fact("read_at") or 0, now - _FIRST_DAYS * 86400)
        while start < now:
            end = min(start + 86400, now)
            with open_db() as conn:
                skip = {row[0] for row in conn.execute("SELECT entity_id FROM left_out")}
            ids, rows = [i for i in followed(entities) if i not in skip], []
            for i in range(0, len(ids), _IDS_AT_ONCE):  # one after another, to leave Home Assistant room for others
                if get_fact("look") != look:
                    return new
                at = time.time()
                rows += await _read(ids[i:i + _IDS_AT_ONCE], (at - start + _OVERLAP) / 3600, (at - end) / 3600)
            often = _too_many(rows, max(1, (end - start) / 86400), known)
            rows = [r for r in rows if r[1] not in often]
            with open_db() as conn:
                if not may_write(conn, look):
                    return new
                conn.executemany("DELETE FROM changes WHERE entity_id = ?", [(i,) for i in often])
                conn.executemany("INSERT OR REPLACE INTO left_out VALUES (?, ?)", [(i, now) for i in often])
                before = conn.total_changes
                conn.executemany("INSERT OR IGNORE INTO changes VALUES (?, ?, ?, ?, ?)", rows)
                new += conn.total_changes - before
                conn.execute("DELETE FROM changes WHERE at < ?", (now - KEEP_DAYS * 86400,))
                conn.execute("DELETE FROM changes WHERE at <= (SELECT at FROM changes ORDER BY at DESC LIMIT 1 OFFSET ?)", (MAX_ROWS,))
                conn.execute("INSERT OR REPLACE INTO facts VALUES ('read_at', ?)", (end,))
            start = end
        return new


def since(days: float = KEEP_DAYS) -> list[dict]:
    """Every change kept from the last `days` days, oldest first: {t, id, state, by, cause}."""
    with open_db() as conn:
        rows = conn.execute("SELECT * FROM changes WHERE at > ? ORDER BY at", (time.time() - days * 86400,))
        # The same few words come back in up to MAX_ROWS rows, so each is kept in memory once
        words: dict[str | None, str | None] = {}
        return [{"t": at, "id": words.setdefault(i, i), "state": words.setdefault(state, state),
                 "by": words.setdefault(who, who), "cause": words.setdefault(cause, cause)}
                for at, i, state, who, cause in rows]
