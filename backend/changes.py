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
import math
import sqlite3
import time
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from . import bridge_client as bridge
from . import home
from .config import settings

log = logging.getLogger(__name__)

KEEP_DAYS = 90
MAX_ROWS = 300_000  # the newest ones
_MAX_PER_DAY = 500  # more is a fault, such as a switch that flaps, and would hide everything else
_FIRST_HOURS = 240  # what Home Assistant keeps, unless someone changed that
_OVERLAP_HOURS = 0.25  # Home Assistant writes changes down in batches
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
            yield conn
    finally:
        conn.close()


def get_fact(name: str) -> float | None:
    with open_db() as conn:
        row = conn.execute("SELECT value FROM facts WHERE name = ?", (name,)).fetchone()
    return row[0] if row else None


def set_fact(name: str, value: float) -> None:
    with open_db() as conn:
        conn.execute("INSERT OR REPLACE INTO facts VALUES (?, ?)", (name, value))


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


async def read_new(entities: list[dict]) -> int:
    """Read what happened since the last time, and forget what is too old. Returns how much was new."""
    async with _lock:
        now = time.time()
        read_at = get_fact("read_at")
        hours = _FIRST_HOURS if read_at is None else min(_FIRST_HOURS, (now - read_at) / 3600 + _OVERLAP_HOURS)
        ids, rows = followed(entities), []
        for i in range(0, len(ids), _IDS_AT_ONCE):  # one after another, to leave Home Assistant room for others
            rows += _rows(await bridge.get_logbook(ids[i:i + _IDS_AT_ONCE], hours))
        often = {i for i, n in Counter(r[1] for r in rows).items() if n > _MAX_PER_DAY * math.ceil(hours / 24)}
        rows = [r for r in rows if r[1] not in often]
        with open_db() as conn:
            before = conn.total_changes
            conn.executemany("INSERT OR IGNORE INTO changes VALUES (?, ?, ?, ?, ?)", rows)
            new = conn.total_changes - before
            conn.execute("DELETE FROM changes WHERE at < ?", (now - KEEP_DAYS * 86400,))
            conn.execute("DELETE FROM changes WHERE at <= (SELECT at FROM changes ORDER BY at DESC LIMIT 1 OFFSET ?)", (MAX_ROWS,))
            conn.execute("INSERT OR REPLACE INTO facts VALUES ('read_at', ?)", (now,))
        return new


def since(days: float = KEEP_DAYS) -> list[dict]:
    """Every change kept from the last `days` days, oldest first: {t, id, state, by, cause}."""
    with open_db() as conn:
        rows = conn.execute("SELECT * FROM changes WHERE at > ? ORDER BY at", (time.time() - days * 86400,)).fetchall()
    return [dict(zip(("t", "id", "state", "by", "cause"), row, strict=True)) for row in rows]
