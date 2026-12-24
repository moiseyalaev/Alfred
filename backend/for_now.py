"""The list on the home screen: what looks off right now, then what people usually do around this time.

Only counting, no model. What people usually do comes from the history in `changes.py`, so this says
when they are home and is for admins only. Turning off "Ideas" turns that part off too.
"""
from __future__ import annotations

import asyncio
import re
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from math import comb
from statistics import median, pstdev
from typing import Any, Optional
from zoneinfo import ZoneInfo

from . import admin_only, changes, devices, habits
from . import bridge_client as bridge

MAX_ROWS = 3
_MAX_TIPS = 2  # so that there is room for what is usual
_DAYS = 28     # habits change, so older ones don't count
_AROUND = 3600  # seconds before and after now that count as this time of day
_MIN_SHARE = 0.5  # of the days
_AWAKE = 16 * 3600  # seconds of a day in which people press things
_MAX_LUCK = 0.05
_NIGHT = (22, 5)  # when a door should be locked
_OPEN_FOR = 15 * 60  # before that, someone is probably still at the door
_LONG = 2 * 3600  # shorter than this is never too long for a light
_TIMES_USUAL = 3
_MIN_EPISODES = 5
_OUTDOORS = re.compile(r"outside|outdoor|garden|yard|lawn|patio|terrace|deck\b|balcony|porch|driveway|exterior", re.IGNORECASE)

# What a press does: the state to reach -> (word for the button, service)
_SWITCHES = {"on": ("Turn on", "turn_on"), "off": ("Turn off", "turn_off")}
_DO = {
    **dict.fromkeys(("light", "switch", "fan", "humidifier"), _SWITCHES),
    "media_player": {"off": _SWITCHES["off"]},
    "cover": {"open": ("Open", "open_cover"), "closed": ("Close", "close_cover")},
    "lock": {"locked": ("Lock", "lock")},
}
_SAFER = {"closed", "locked"}  # the only things to suggest for a door
_NO_STATE = {"unavailable", "unknown"}
_ON_ITS_WAY = {"closed": "closing", "open": "opening", "locked": "locking"}


@dataclass
class _Learned:
    """What the history says, worked out once after each time it was read."""
    from_read: Optional[float] = None
    weekdays: dict[Any, bool] = field(default_factory=dict)  # day -> whether it is a weekday
    presses: dict[tuple, list[tuple[float, float]]] = field(default_factory=dict)  # (ids, state) -> [(when, time of day)]
    usually_on: dict[str, list[float]] = field(default_factory=dict)  # entity id -> how long it was on each time


_learned = _Learned()
_lock = asyncio.Lock()


def _learn(place: habits.Home, read_at: float) -> _Learned:
    rows = changes.since(_DAYS)
    if not rows:
        return _Learned(read_at)
    log = habits.Log(rows, place)
    usually_on = {}
    for i, line in log.timeline.items():
        if i.startswith(("light.", "fan.")):
            spans = [after[0] - t for (t, state, _), after in zip(line, line[1:]) if state == "on"]
            if len(spans) >= _MIN_EPISODES:
                usually_on[i] = sorted(spans)
    pressed = habits.without_machines(log, habits.presses(log, frozenset(_DO)))
    return _Learned(
        read_at, {d: d.weekday() < 5 for d in log.days},
        {key: [(t, log.clock(t)) for t in times] for key, times in pressed.items()
         if key[1] in _DO[key[0][0].split(".", 1)[0]]},
        usually_on)


def _read_at() -> Optional[float]:
    """When the history was read last, or None if it may not be used or is gone."""
    return None if changes.get_fact("off") == 1 else changes.get_fact("read_at")


def forget() -> None:
    """For "Forget everything" and for turning Ideas off: what was learned goes at once, not with the next list."""
    global _learned
    _learned = _Learned()


async def _history(place: habits.Home) -> _Learned:
    global _learned
    async with _lock:
        read_at = _read_at()
        if read_at is None:
            forget()
        elif _learned.from_read != read_at:
            learned = await asyncio.to_thread(_learn, place, read_at)
            # Someone can forget everything while this learns, or there can be newer changes
            _learned = learned if _read_at() == read_at else _Learned()
        return _learned


def _name(entity: dict) -> str:
    return (entity.get("attributes") or {}).get("friendly_name") or entity["entity_id"]


def _is_group(entity: dict) -> bool:
    """A light that stands for others, from Home Assistant or the Hue app."""
    attributes = entity.get("attributes") or {}
    return isinstance(attributes.get("entity_id"), list) or bool(attributes.get("is_hue_group"))


def _what(entities: list[dict]) -> str:
    """A name for one device or for several that are switched together."""
    names = sorted(set(map(_name, entities)))
    if len(names) == 1:  # one device, or the same one twice in Home Assistant
        name, room = names[0], entities[0].get("area_name") or ""
        return name if room.lower() in name.lower() else f"{room} {name}"
    kinds = {e["entity_id"].split(".", 1)[0] for e in entities}
    rooms = {e.get("area_name") for e in entities}
    if len(rooms) == 1 and None not in rooms and "" not in rooms and kinds == {"light"}:
        return f"{rooms.pop()} lights"
    bulbs = [e for e in entities if not _is_group(e)] or entities
    if kinds == {"light"} and len(names) > 2 and len(bulbs) > 1:
        rooms = sorted(r for r in rooms if r)
        where = f" in {rooms[0]} and {rooms[1]}" if len(rooms) == 2 else f" in {len(rooms)} rooms" if len(rooms) > 2 else ""
        return f"{len(bulbs)} lights{where}"
    return " and ".join(names) if len(names) == 2 else f"{names[0]} and {len(names) - 1} more"


def _row(entities: list[dict], state: str, why: str, *, is_tip: bool) -> dict:
    kind = entities[0]["entity_id"].split(".", 1)[0]
    word, service = _DO[kind][state]
    return {
        "ids": sorted(e["entity_id"] for e in entities), "service": service, "state": state, "kind": kind,
        "name": f"{word} {_what(entities)}", "button": word, "why": why, "is_tip": is_tip,
    }


def _hours(seconds: float) -> str:
    if seconds < 5400:
        minutes = max(1, round(seconds / 60))
        return "1 hour" if 55 <= minutes <= 65 else f"{minutes} minute{'s' if minutes > 1 else ''}"
    if seconds < 48 * 3600:
        return f"{round(seconds / 3600)} hours"
    return f"{round(seconds / 86400)} days"


def _since(entity: dict) -> Optional[float]:
    """When it got the state it has, as far as Home Assistant remembers."""
    try:
        at = datetime.fromisoformat(entity["last_changed"]).timestamp()
    except (KeyError, TypeError, ValueError):
        return None
    return at if at > 0 else None  # the bridge's empty time is the year 1


def _is_open_entry(entity: dict) -> bool:
    kind = entity["entity_id"].split(".", 1)[0]
    if kind == "lock":
        return entity["state"] == "unlocked"
    return kind == "cover" and entity["state"] == "open" and (entity.get("attributes") or {}).get("device_class") in ("garage", "door", "gate")


def _tips(entities: list[dict], usually_on: dict[str, list[float]], sunrise: float, zone: ZoneInfo, now: float) -> list[dict]:
    """What looks off, by fixed rules."""
    hour, doors = datetime.fromtimestamp(now, zone).hour, []
    long_on: dict[str, list[tuple[float, str, dict]]] = {}
    # Home Assistant's list comes in any order. Those with a room go first, so that one without can join them below
    for e in sorted(entities, key=lambda e: (not e.get("area_name"), _since(e) or 0, e["entity_id"])):
        since = _since(e)
        if since is None:
            continue
        lasted = now - since
        kind = e["entity_id"].split(".", 1)[0]
        if _is_open_entry(e):
            if (hour >= _NIGHT[0] or hour < _NIGHT[1]) and lasted >= _OPEN_FOR:
                word = "Unlocked" if kind == "lock" else "Open"
                late = "it is after 10 PM" if hour >= _NIGHT[0] else "it is night"
                doors.append((lasted, _row([e], "locked" if kind == "lock" else "closed", f"{word} for {_hours(lasted)}, and {late}", is_tip=True)))
        # A group is on when any of its lamps is, so how long says nothing, and its button would turn off all of them
        elif kind in ("light", "fan") and e["state"] == "on" and not _is_group(e):
            spans = usually_on.get(e["entity_id"])
            if kind == "light" and since < sunrise < now - _OPEN_FOR and _OUTDOORS.search(f"{e.get('area_name') or ''} {_name(e)}"):
                why = "Still on after sunrise"
            elif spans and lasted > max(_LONG, _TIMES_USUAL * median(spans), spans[int(len(spans) * 0.9)]):
                why = f"On for {_hours(lasted)}, usually about {_hours(median(spans))}"
            else:
                continue
            # Everything left on in a room is one row, and so is what went on together: often one lamp that is there twice
            key = f"{kind} {e['area_name']}" if e.get("area_name") else next(
                (k for k, group in long_on.items() if k.startswith(kind) and any(abs(lasted - other) <= habits.TOGETHER for other, *_ in group)),
                f"{kind} {e['entity_id']}")
            long_on.setdefault(key, []).append((lasted, why, e))
    left_on = []
    for group in long_on.values():
        lasted, why, _ = max(group, key=lambda g: g[0])
        left_on.append((lasted, _row([e for *_, e in group], "off", why, is_tip=True)))
    return [row for found in (doors, left_on) for _, row in sorted(found, key=lambda f: -f[0])]


def _clock(seconds: float) -> str:
    minutes = round(seconds / 300) * 5 + 240  # a day starts at 4 in the morning, and people aren't exact
    hour, minute = minutes // 60 % 24, minutes % 60
    return f"{hour % 12 or 12}:{minute:02} {'AM' if hour < 12 else 'PM'}"


def _is_shown(entity: dict) -> bool:
    return not entity.get("hidden") and not entity.get("category")


def _is_robots(entity: dict, robots: set[str]) -> bool:
    """Whether a robot vacuum switches this itself, such as the washing and drying in its dock.

    The dock can be a device of its own, named after the robot: "Rosie" and "Rosie Dock"."""
    name = (entity.get("device_name") or "").casefold()
    return name in robots or entity["entity_id"].startswith("switch.") and any(name.startswith(f"{r} ") for r in robots)


def _by_luck(offs: dict[Any, list[float]], days: int, hits: int) -> float:
    """How likely it is to find presses around now on this many days, if now were like the rest of the day.

    `offs` has how much later than now each press was, per day. Presses in a row count about once."""
    covered = 0.0  # seconds that have a press around them, other than now
    for of_day in offs.values():
        until = float("-inf")
        for off in sorted(of_day):
            start, until = max(until, off - _AROUND), off + _AROUND
            covered += until - start - max(0, min(until, _AROUND) - max(start, -_AROUND))
    chance = min(1.0, covered / (days * (_AWAKE - 2 * _AROUND)))
    return sum(comb(days, n) * chance ** n * (1 - chance) ** (days - n) for n in range(hits, days + 1))


def _usual(known: dict[str, dict], learned: _Learned, log: habits.Log, now: float) -> list[dict]:
    """What people did by hand around this time on most days, unless it is done already.

    `known` is the whole home: a group can reach a garage door that is hidden itself."""
    today, clock = log.day(now), log.clock(now)
    is_weekday = today.weekday() < 5
    past = {d for d in learned.weekdays if d < today}
    days = {d for d in past if learned.weekdays[d] == is_weekday}
    kind_of_day = "weekdays" if is_weekday else "weekend days"
    if len(days) < habits.MIN_DAYS:
        days, kind_of_day = past, "days"
    if len(days) < habits.MIN_DAYS:
        return []
    robots = {name.casefold() for i, e in known.items() if i.startswith("vacuum.") and (name := e.get("device_name"))}
    found = []
    for (ids, state), presses in learned.presses.items():
        here = [known[i] for i in ids if i in known and _is_shown(known[i])]
        to_do = [e for e in here if e["state"] not in {state, _ON_ITS_WAY.get(state), *_NO_STATE}]
        # One call can only be for one kind of device, so a plug that goes with the lamps stays out
        if to_do:
            [(kind, _)] = Counter(e["entity_id"].split(".", 1)[0] for e in to_do).most_common(1)
            to_do = [e for e in to_do if e["entity_id"].startswith(f"{kind}.")]
        if len(here) < len(ids) or not here or any(_is_robots(e, robots) for e in here):
            continue
        if state not in _SAFER and any(map(devices.is_risky_itself, (r for e in here for r in admin_only.reach(e, known)))):
            continue
        offs: dict[Any, list[float]] = {}
        for t, at in presses:
            off = (at - clock + 43200) % 86400 - 43200  # how much later than now, also across the start of a day
            day = log.day(t - off)
            if day in days:
                offs.setdefault(day, []).append(off)
        # Once a day: the press closest to now
        around = {day: off for day, of_day in offs.items() if abs(off := min(of_day, key=abs)) <= _AROUND}
        share = len(around) / len(days)
        # What is switched all day long isn't about this time
        if (len(around) < habits.MIN_DAYS or share < _MIN_SHARE or _by_luck(offs, len(days), len(around)) > _MAX_LUCK
                or pstdev(around.values()) < habits.EXACT):
            continue
        why = f"{len(around)} of {len(days)} {kind_of_day}, about {_clock(clock + median(around.values()))}"
        found.append((-share, ids, to_do and _row(to_do, state, why, is_tip=False)))
    # On and off at the same time of day: then it would offer to undo what was just done
    times = Counter(ids for _, ids, _ in found)
    return [row for _, ids, row in sorted(found, key=lambda f: f[:2]) if row and times[ids] == 1]


def _pick(tips: list[dict], usual: list[dict]) -> list[dict]:
    picked: list[dict] = []
    for row in tips[:_MAX_TIPS] + usual:
        if len(picked) < MAX_ROWS and not any(set(row["ids"]) & set(p["ids"]) for p in picked):
            picked.append(row)
    return picked


async def rows() -> list[dict]:
    """At most `MAX_ROWS` things to do now, each with one button."""
    entities, _ = await bridge.get_entities()
    where = await bridge.get_home()
    place, zone, now = habits.Home(where["time_zone"], where["latitude"], where["longitude"]), ZoneInfo(where["time_zone"]), time.time()
    learned = await _history(place)
    time_now = habits.Log([], place)  # for its days and its sun
    tips = _tips([e for e in entities if _is_shown(e)], learned.usually_on, time_now.sun(now)[0], zone, now)
    return _pick(tips, _usual({e["entity_id"]: e for e in entities}, learned, time_now, now))
