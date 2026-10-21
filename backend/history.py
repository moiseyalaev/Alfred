"""Condense Home Assistant state history into something an LLM can reason about.

Raw history is a list of state changes per entity. Claude gets, per entity:
time spent in each state, how long each stretch of a state lasts, and the
most recent changes. For exactly two entities it also gets how long each
combination of states overlapped (e.g. "presence on & vibration off").
"""
from __future__ import annotations

import statistics
from datetime import datetime
from typing import Optional

Segment = tuple[float, float, str]  # (start_ts, end_ts, state)


def _ts(value: str) -> float:
    return datetime.fromisoformat(value).timestamp()


def _segments(changes: list[dict], end: float) -> list[Segment]:
    points = [(_ts(c["last_changed"]), c["state"]) for c in changes]
    return [
        (start, points[i + 1][0] if i + 1 < len(points) else end, state)
        for i, (start, state) in enumerate(points)
    ]


def _minutes(seconds: float) -> float:
    return round(seconds / 60, 1)


def _local(ts: float) -> str:
    return datetime.fromtimestamp(ts).astimezone().strftime("%a %H:%M")


def _entity_summary(segments: list[Segment], max_changes: int) -> dict:
    totals: dict[str, float] = {}
    lengths: dict[str, list[float]] = {}
    for start, stop, state in segments:
        totals[state] = totals.get(state, 0) + (stop - start)
        lengths.setdefault(state, []).append(stop - start)

    changes = [f"{_local(start)} → {state}" for start, _, state in segments]
    omitted = max(0, len(changes) - max_changes)
    return {
        "time_in_state_min": {s: _minutes(t) for s, t in totals.items()},
        "stretches": {
            s: {
                "count": len(ls),
                "median_min": _minutes(statistics.median(ls)),
                "longest_min": _minutes(max(ls)),
                "under_5_min": sum(1 for x in ls if x < 300),
            }
            for s, ls in lengths.items()
        },
        "changes": changes[omitted:],
        "changes_omitted": omitted,
    }


def _overlap(a_id: str, a: list[Segment], b_id: str, b: list[Segment]) -> dict:
    out: dict[str, float] = {}
    for a_start, a_end, a_state in a:
        for b_start, b_end, b_state in b:
            shared = min(a_end, b_end) - max(a_start, b_start)
            if shared > 0:
                key = f"{a_id}={a_state} & {b_id}={b_state}"
                out[key] = out.get(key, 0) + shared
    return {k: _minutes(v) for k, v in out.items()}


def summarize(raw: list[list[dict]], end: Optional[float] = None, max_changes: int = 60) -> dict:
    """`raw` is HA's /api/history/period response (one list per entity)."""
    end = end if end is not None else datetime.now().timestamp()
    segments: dict[str, list[Segment]] = {}
    for changes in raw:
        if changes:
            segments[changes[0]["entity_id"]] = _segments(changes, end)

    result: dict = {
        "entities": {eid: _entity_summary(segs, max_changes) for eid, segs in segments.items()},
    }
    if len(segments) == 2:
        (a_id, a), (b_id, b) = segments.items()
        result["overlap_min"] = _overlap(a_id, a, b_id, b)
    return result
