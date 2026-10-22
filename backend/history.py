"""Condense Home Assistant state history into something an LLM can reason about.

Raw history is a list of state changes per entity. Claude gets, per entity:
time spent in each state, how long each stretch of a state lasts, and the
most recent changes. For on/off sensors it also gets "dropouts": brief off
gaps between on periods, the typical false-vacancy pattern of presence
sensors. For exactly two entities it gets how long each combination of
states overlapped, and whether the other sensor was on during each dropout.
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


def _dropouts(
    segments: list[Segment], max_min: float, trigger_min: float, other: Optional[list[Segment]]
) -> dict:
    """Off stretches bounded by on on both sides and no longer than `max_min`."""
    gaps = []
    for i in range(1, len(segments) - 1):
        start, stop, state = segments[i]
        if state != "off" or segments[i - 1][2] != "on" or segments[i + 1][2] != "on":
            continue
        if stop - start > max_min * 60:
            continue
        gap = {"at": _local(start), "length_min": _minutes(stop - start)}
        if other is not None:
            gap["other_sensor_active"] = any(
                o_state == "on" and min(stop, o_end) > max(start, o_start)
                for o_start, o_end, o_state in other
            )
        gaps.append(gap)

    triggering = [g for g in gaps if g["length_min"] >= trigger_min]
    out = {
        "definition": f"off for at most {max_min:g} min with on before and after",
        "count": len(gaps),
        "trigger_delay_min": trigger_min,
        "long_enough_to_trigger": len(triggering),
        "gaps": gaps[-30:],
    }
    if other is not None:
        out["covered_by_other_sensor"] = sum(1 for g in gaps if g["other_sensor_active"])
        out["long_enough_to_trigger_and_other_sensor_quiet"] = sum(
            1 for g in triggering if not g["other_sensor_active"]
        )
    return out


def _overlap(a_id: str, a: list[Segment], b_id: str, b: list[Segment]) -> dict:
    out: dict[str, float] = {}
    for a_start, a_end, a_state in a:
        for b_start, b_end, b_state in b:
            shared = min(a_end, b_end) - max(a_start, b_start)
            if shared > 0:
                key = f"{a_id}={a_state} & {b_id}={b_state}"
                out[key] = out.get(key, 0) + shared
    return {k: _minutes(v) for k, v in out.items()}


def summarize(
    raw: list[list[dict]],
    end: Optional[float] = None,
    max_changes: int = 60,
    max_dropout_min: float = 15,
    trigger_delay_min: float = 5,
) -> dict:
    """`raw` is HA's /api/history/period response (one list per entity)."""
    end = end if end is not None else datetime.now().timestamp()
    segments: dict[str, list[Segment]] = {}
    for changes in raw:
        if changes:
            segments[changes[0]["entity_id"]] = _segments(changes, end)

    result: dict = {
        "entities": {eid: _entity_summary(segs, max_changes) for eid, segs in segments.items()},
    }
    for eid, segs in segments.items():
        if {state for _, _, state in segs} <= {"on", "off", "unavailable", "unknown"} and any(
            state == "on" for _, _, state in segs
        ):
            others = [o for oid, o in segments.items() if oid != eid]
            other = others[0] if len(segments) == 2 else None
            result["entities"][eid]["dropouts"] = _dropouts(segs, max_dropout_min, trigger_delay_min, other)
    if len(segments) == 2:
        (a_id, a), (b_id, b) = segments.items()
        result["overlap_min"] = _overlap(a_id, a, b_id, b)
    return result
