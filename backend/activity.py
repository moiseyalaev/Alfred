"""Home Assistant's logbook of the devices on the home screen, without reading a whole day each time.

The home screen asks again after every change, and a day of a busy home is slow to read.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import bridge_client as bridge
from . import home

HOURS = 24
_AGAIN_SECONDS = 3600  # then everything is read again, which also picks up new names
# How far to look back before the last time. Home Assistant writes changes down in batches, every
# 5 seconds unless someone made that longer.
_OVERLAP_SECONDS = 300
_IDS_AT_ONCE = 100  # for short URLs


@dataclass
class _Known:
    ids: frozenset[str] = frozenset()
    all_read_at: float = 0
    read_at: float = 0
    entries: list[dict] = field(default_factory=list)


_known = _Known()
_lock = asyncio.Lock()


async def _read(ids: list[str], hours: float) -> list[dict]:
    parts = await asyncio.gather(*(
        bridge.get_logbook(ids[i:i + _IDS_AT_ONCE], hours) for i in range(0, len(ids), _IDS_AT_ONCE)))
    return [entry for part in parts for entry in part]


async def newest(ids: list[str]) -> list[dict]:
    """The logbook's newest entries about these devices, as many as the home screen shows."""
    global _known
    async with _lock:
        now = time.monotonic()
        known = _known
        if known.ids != frozenset(ids) or now - known.all_read_at > _AGAIN_SECONDS:
            known = _Known(frozenset(ids), all_read_at=now)
            fresh = await _read(ids, HOURS)
        else:
            fresh = await _read(ids, (now - known.read_at + _OVERLAP_SECONDS) / 3600)
        # What was read last wins: it can say who did it when that wasn't written down yet before
        merged = {(e.get("entity_id"), e["when"], e.get("state")): e for e in [*known.entries, *fresh]}
        oldest = datetime.now(timezone.utc) - timedelta(hours=HOURS)
        recent = [e for e in merged.values() if datetime.fromisoformat(e["when"]) > oldest]
        _known = _Known(known.ids, known.all_read_at, now, home.newest(recent))
        return _known.entries
