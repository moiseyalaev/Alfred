"""Version history for automations, scripts and scenes, kept in SQLite.

Every write to Home Assistant goes through deploy(), which first saves what is there
now. Edits made elsewhere (Home Assistant's own editor) are picked up by sync(), which
compares Home Assistant with the last saved version. An edit that is itself replaced
between two syncs is never seen.
"""
from __future__ import annotations

import asyncio
import difflib
import json
import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import httpx
import yaml

from . import bridge_client as bridge
from .config import settings

log = logging.getLogger(__name__)

KINDS = ("automation", "script", "scene")

# Where a version came from
BASELINE = "baseline"  # what was there when history started for this entry
APP = "app"
RESTORE = "restore"
EXTERNAL = "home_assistant"  # changed outside this app

# Reading Home Assistant, writing to it and recording the result must not interleave,
# or a sync could file the app's own write as an outside change.
_lock = asyncio.Lock()


# What listed entries were when they were last read, by kind and id: their `last_modified` and config.
# Home Assistant parses its whole YAML file for every config it is asked for, so reading all of them
# again each time would keep a small computer busy.
_read: dict[tuple[str, str], tuple[str, Optional[dict]]] = {}
_synced: dict[tuple[str, str], str] = {}  # the `last_modified` at which sync() last saved an entry


class NotSavedError(Exception):
    """The current version could not be saved, so nothing was written."""


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    path = Path(settings.version_db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    try:
        with conn:  # commit on success, roll back on error
            conn.execute(
                "CREATE TABLE IF NOT EXISTS versions ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, entry_id TEXT NOT NULL, "
                "name TEXT NOT NULL, config TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL)"
            )
            conn.execute("CREATE INDEX IF NOT EXISTS versions_entry ON versions (kind, entry_id, id)")
            yield conn
    finally:
        conn.close()


def init() -> None:
    """Create the database, so a bad path fails at startup rather than mid-deploy."""
    with _db():
        pass
    Path(settings.version_db_path).chmod(0o600)  # automations can hold alarm codes


# ── Reading history ──────────────────────────────────────────────────────────


# The bridge returns keys alphabetically; show them in the order people write them.
_KEY_ORDER = ("alias", "name", "description", "triggers", "trigger", "conditions", "condition",
              "actions", "action", "sequence", "entities")


def to_yaml(config: dict) -> str:
    ordered = {k: config[k] for k in _KEY_ORDER if k in config}
    # No line wrapping: changing one word of a long template would move all the breaks after it
    return yaml.safe_dump({**ordered, **config}, sort_keys=False, allow_unicode=True, width=float("inf"))


def diff(old: Optional[dict], new: Optional[dict]) -> list[str]:
    """Line diff between two configs; None stands for an entry that doesn't exist."""
    before, after = (to_yaml(c).splitlines() if c is not None else [] for c in (old, new))
    lines = difflib.unified_diff(before, after, n=3, lineterm="")
    return [line for line in lines if not line.startswith(("---", "+++"))] if before != after else []


def compare(old: dict, new: dict) -> list[dict]:
    """Every line of both configs, each marked as the same, added or removed.

    Only what the configs mean counts: the order of keys, quotes and comments don't.
    Keys are listed in the order `new` first uses them, so it reads like the draft it came from.
    """
    order: dict = {}

    def walk(node) -> None:
        for key in node if isinstance(node, dict) else ():
            order.setdefault(key, len(order))
        for child in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
            walk(child)

    def tidy(node):
        if isinstance(node, dict):
            keys = sorted(node, key=lambda k: (order.get(k, len(order)), str(k)))
            return {k: tidy(node[k]) for k in keys}
        return [tidy(item) for item in node] if isinstance(node, list) else node

    walk(new)
    before, after = (to_yaml(tidy(c)).splitlines() if c else [] for c in (old, new))
    rows = []
    # autojunk would treat lines that repeat a lot in a long automation as unmatchable
    matcher = difflib.SequenceMatcher(None, before, after, autojunk=False)
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == "equal":
            rows += [{"type": "same", "old": i + 1, "new": j + 1, "text": before[i]}
                     for i, j in zip(range(i1, i2), range(j1, j2), strict=True)]
        else:
            rows += [{"type": "removed", "old": i + 1, "new": None, "text": before[i]} for i in range(i1, i2)]
            rows += [{"type": "added", "old": None, "new": j + 1, "text": after[j]} for j in range(j1, j2)]
    return rows


async def compare_draft(kind: str, entry_id: str, yaml_content: str) -> list[dict]:
    """What deploying this draft would change in Home Assistant. Raises ValueError if it can't be read."""
    try:
        draft = yaml.safe_load(yaml_content)
    except yaml.YAMLError as exc:
        raise ValueError(f"The YAML has a syntax error: {exc}") from exc
    if not isinstance(draft, dict):
        raise ValueError("The YAML must be a mapping.")
    return compare(await fetch_current(kind, entry_id) or {}, _without_id(draft))


def last_saved(kind: str, entry_id: str) -> Optional[dict]:
    with _db() as conn:
        row = conn.execute(
            "SELECT * FROM versions WHERE kind = ? AND entry_id = ? ORDER BY id DESC LIMIT 1",
            (kind, entry_id),
        ).fetchone()
    return _to_dict(row) if row else None


def _to_dict(row: sqlite3.Row) -> dict:
    return {**dict(row), "config": json.loads(row["config"])}


def get(version_id: int) -> Optional[dict]:
    with _db() as conn:
        row = conn.execute("SELECT * FROM versions WHERE id = ?", (version_id,)).fetchone()
    return _to_dict(row) if row else None


def list_versions(kind: str, entry_id: str) -> list[dict]:
    """Newest first, each with how many lines it added and removed."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM versions WHERE kind = ? AND entry_id = ? ORDER BY id", (kind, entry_id)
        ).fetchall()
    out, previous = [], None
    for version in map(_to_dict, rows):
        config = version.pop("config")
        changes = diff(previous, config) if previous is not None else []
        version["added"] = sum(line.startswith("+") for line in changes)
        version["removed"] = sum(line.startswith("-") for line in changes)
        out.append(version)
        previous = config
    return out[::-1]


def list_entries() -> list[dict]:
    """Every entry with saved history, most recently changed first."""
    with _db() as conn:
        rows = conn.execute(
            "SELECT v.kind, v.entry_id, v.name, v.created_at AS last_saved, c.count AS versions "
            "FROM versions v JOIN (SELECT MAX(id) AS id, COUNT(*) AS count FROM versions "
            "GROUP BY kind, entry_id) c ON v.id = c.id ORDER BY v.id DESC"
        ).fetchall()
    return [dict(row) for row in rows]


# ── Recording and writing ────────────────────────────────────────────────────


async def read_config(kind: str, entry_id: str) -> dict:
    """An entry's config as Home Assistant has it."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of: {', '.join(KINDS)}")
    return await getattr(bridge, f"get_{kind}_config")(entry_id)


def _stamp(listed: dict) -> Optional[str]:
    """What changes whenever Home Assistant loads another config for this entry, or None if nothing does.

    It takes an entity away and adds it again then. One it couldn't load is unavailable before and after.
    """
    return listed.get("last_modified") if listed.get("state") not in (None, "unavailable") else None


async def read_listed(kind: str, listed: dict) -> Optional[dict]:
    """Like fetch_current(), for an entry from the bridge's list that may have been read before.

    Only for showing it. Don't change the result, which is kept. Whatever saves or writes a version
    needs fetch_current(), because the list can be older than the entry.
    """
    key, stamp = (kind, listed["id"]), _stamp(listed)
    if stamp and key in _read and _read[key][0] == stamp:
        return _read[key][1]
    config = await fetch_current(*key)
    if stamp:
        _read[key] = (stamp, config)
    return config


def name_of(config: dict) -> str | None:
    """What people call the entry. Scenes have a `name`, the others an `alias`."""
    return config.get("alias") or config.get("name")


async def fetch_current(kind: str, entry_id: str) -> Optional[dict]:
    """What Home Assistant has now, or None if the entry doesn't exist there."""
    try:
        config = await read_config(kind, entry_id)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            return None
        raise
    return _without_id(config)


def _without_id(config: dict) -> dict:
    return {k: v for k, v in config.items() if k != "id"}


def _record(kind: str, entry_id: str, config: dict, source: str) -> None:
    """Save a version unless it matches the latest one."""
    latest = last_saved(kind, entry_id)
    if latest and latest["config"] == config:
        return
    if latest is None and source == EXTERNAL:
        source = BASELINE
    with _db() as conn:
        conn.execute(
            "INSERT INTO versions (kind, entry_id, name, config, source, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (kind, entry_id, name_of(config) or entry_id, json.dumps(config), source,
             datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )


async def capture(kind: str, entry_id: str) -> Optional[dict]:
    """Save the entry if it changed outside the app. Returns its current config."""
    async with _lock:
        config = await fetch_current(kind, entry_id)
        if config is not None:
            _record(kind, entry_id, config, EXTERNAL)
        return config


async def deploy(kind: str, entry_id: str, yaml_content: str, source: str = APP) -> None:
    """Write to Home Assistant, keeping the version being replaced and the new one."""
    async with _lock:
        try:
            current = await fetch_current(kind, entry_id)
            if current is not None:
                _record(kind, entry_id, current, EXTERNAL)
        except Exception as exc:
            raise NotSavedError(
                f"Nothing was written: the current version could not be saved first ({exc})"
            ) from exc

        await getattr(bridge, f"write_{kind}")(entry_id, yaml_content)

        # Home Assistant tidies what it stores, so record what it kept, not what was sent.
        # The write has happened, so a failure from here on must not be reported as one.
        try:
            try:
                written = await fetch_current(kind, entry_id)
            except Exception:
                written = None
            _record(kind, entry_id, written or _without_id(yaml.safe_load(yaml_content)), source)
        except Exception:
            log.exception("wrote %s %s but could not save it to version history", kind, entry_id)


async def sync() -> int:
    """Save every entry that changed. Returns how many there are."""
    lists = await asyncio.gather(bridge.list_automations(), bridge.list_scripts(), bridge.list_scenes())
    entries = [(kind, e) for kind, listed in zip(KINDS, lists, strict=True) for e in listed]
    for kind, listed in entries:
        key, stamp = (kind, listed["id"]), _stamp(listed)
        if stamp and _synced.get(key) == stamp:
            continue
        try:
            config = await capture(*key)
        except Exception as exc:
            log.warning("version sync: could not save %s %s: %s", *key, exc)
        else:
            if stamp:
                _synced[key] = stamp
                _read[key] = (stamp, config)
    return len(entries)


async def sync_forever(interval: float) -> None:
    while True:
        try:
            checked = await sync()
        except Exception as exc:
            log.warning("version sync failed: %s", exc)
            checked = 0
        # Nothing found usually means the bridge or Home Assistant is still starting.
        await asyncio.sleep(interval if checked else min(interval, 15))
