"""Finds what people keep doing by hand that an automation could do. No model, only counting.

`find` looks for two kinds of habits: something that follows something else ("when the front door opens
after dark, the hallway light goes on") and something at a regular time, by the clock or by sunset. It
compares with the same time on other days, or a sensor that fires all day would seem to cause everything.

A change is {t, id, state, by}: seconds since 1970, entity id, new state, and who, as in `changes.py`.
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime, timedelta
from statistics import median, pstdev
from typing import NamedTuple
from zoneinfo import ZoneInfo

# What an idea may switch, unless the caller leaves it out for being risky
ACTIONS = {"light", "switch", "fan", "media_player", "humidifier", "climate", "cover", "scene", "input_boolean"}
TRIGGERS = {"binary_sensor", "person", "media_player", "lock", "cover", "light", "switch", "fan",
            "input_boolean", "climate"}
NOT_BY_HAND = {"automation", "script", "scene", "device"}
NO_STATE = {"unavailable", "unknown", None, ""}
WINDOW = 600         # an action this many seconds after a trigger may belong to it
TOGETHER = 4         # changes this close are one press: a room and its bulbs
COVERS_TOGETHER = 60  # blinds that one button moves report it one after another
MOVES = {"opening": "open", "closing": "closed"}  # a cover counts from the moment it starts to move
SETTLES = 180        # what a cover reports this soon after that is where it came to rest, not another press
TURNS = 15           # some covers report opening and closing in turns; this close together, that is one move
MIN_DAYS = 5
MAX_PER_DAY = 40     # nobody switches one thing more often; that is a fault or a program
MIN_SHARE = 0.6      # of the chances, how often the person really did it
MIN_LIFT = 2.0       # compared with the same time on other days
CLOCK_WIDTH = 45 * 60
NEAR_SUNSET = 2 * 3600  # further away, the clock says it better
MIN_EXPLAINED = 0.4  # of all the times it was done, how much one time of day has to cover
EXACT = 20           # a spread of fewer seconds is a timer, not a person
STEADY = 2           # so is something that follows after the same time, give or take these seconds,
MIN_STEADY = 0.8     # this often
ON_SCHEDULE = {"clock": 80, "sunrise": 180, "sunset": 180}  # seconds in which a schedule fits; `sun_times` is less exact


class Limits(NamedTuple):
    days: int      # on how many days it has to have happened
    share: float   # of the chances, how often the person really did it
    chance: float  # that it is luck, over everything that was tried


SURE = Limits(MIN_DAYS, MIN_SHARE, 0.01)
UNSURE = Limits(4, 0.5, 1)  # on made-up homes, 4 of 10 of what only these find turns out right


def binomial_tail(hits: int, n: int, p: float) -> float:
    """The probability of at least `hits` out of `n` by luck."""
    p = min(max(p, 1e-9), 1 - 1e-9)
    return min(1.0, sum(math.exp(math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1)
                                 + k * math.log(p) + (n - k) * math.log(1 - p)) for k in range(hits, n + 1)))


def sun_times(day: datetime, lat: float, lon: float) -> tuple[float, float]:
    """Sunrise and sunset of that day, within a few minutes."""
    n = day.timetuple().tm_yday
    b = 2 * math.pi * (n - 81) / 364
    equation = 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)
    declination = math.radians(23.45) * math.sin(2 * math.pi * (284 + n) / 365)
    phi = math.radians(lat)
    cosine = (math.sin(math.radians(-0.83)) - math.sin(phi) * math.sin(declination)) / (math.cos(phi) * math.cos(declination))
    half = math.degrees(math.acos(max(-1, min(1, cosine)))) / 15 * 3600
    midnight_utc = datetime(day.year, day.month, day.day, tzinfo=ZoneInfo("UTC")).timestamp()
    noon = midnight_utc + (12 - lon / 15) * 3600 - equation * 60
    return noon - half, noon + half


class Home(NamedTuple):
    time_zone: str = "UTC"
    latitude: float = 0
    longitude: float = 0


def _moves(reports):
    """What a cover reported, with each move as one change at the moment it began."""
    out, k = [], 0
    while k < len(reports):
        began, state, by = reports[k]
        k += 1
        if state in MOVES:
            ways, seen, moving, rest = {state}, began, began, None
            while k < len(reports):
                t, now, _ = reports[k]
                if now not in MOVES:
                    if t - moving >= SETTLES:
                        break
                    rest = now
                elif (rest or now not in ways) and t - seen > TURNS:
                    break           # someone sent it on, or back
                else:
                    ways.add(now)
                    moving, state, rest = t, now, None
                seen, k = t, k + 1
            # Halfway down it comes to rest as "open", but someone closed it. After both directions only the rest tells
            state = rest if rest and (rest == "closed" or len(ways) > 1) else MOVES[state]
        out.append((began, state, by))
    return out


class Log:
    """The changes in order, by entity, with the home's own days and sun."""

    def __init__(self, rows: list[dict], home: Home, span: tuple[float, float] | None = None):
        self._day = {}
        self.tz, self.lat, self.lon = ZoneInfo(home.time_zone), home.latitude, home.longitude
        self.timeline = defaultdict(list)   # id -> [(t, state, by)], real changes only
        for r in sorted(rows, key=lambda r: r["t"]):
            if r["state"] not in NO_STATE:  # coming back after a restart isn't a change unless the state differs
                self.timeline[r["id"]].append((r["t"], r["state"], r["by"]))
        for i, line in self.timeline.items():
            if i.startswith("cover."):
                line = _moves(line)
            if not i.startswith("scene."):
                self.timeline[i] = [new for new, old in zip(line, [(0, None, "")] + line) if new[1] != old[1]]
        times = [t for line in self.timeline.values() for t, _, _ in line] or [0]
        self.start, self.end = span or (min(times), max(times))
        self.days = sorted({self.day(self.start + n * 86400) for n in range(int((self.end - self.start) // 86400) + 1)}
                           | {self.day(self.end)})
        self._sun, self._dark = {}, {}

    def local(self, t):
        return datetime.fromtimestamp(t, self.tz)

    def day(self, t):
        if t not in self._day:
            self._day[t] = (self.local(t) - timedelta(hours=4)).date()  # a day ends at 4 in the morning
        return self._day[t]

    def starts(self, day):
        return datetime(day.year, day.month, day.day, 4, tzinfo=self.tz).timestamp()

    def clock(self, t):
        d = self.local(t)
        return ((d.hour - 4) % 24) * 3600 + d.minute * 60 + d.second

    def sun(self, t):
        d = self.local(t).date()
        if d not in self._sun:
            self._sun[d] = sun_times(datetime(d.year, d.month, d.day), self.lat, self.lon)
        return self._sun[d]

    def dark(self, t):
        if t not in self._dark:
            rise, sets = self.sun(t)
            self._dark[t] = t < rise or t > sets
        return self._dark[t]

    def state_at(self, i, t):
        line = self.timeline[i]
        k = bisect_left(line, (t,)) - 1
        return line[k][1] if k >= 0 else None

    def usually_soon(self, key, times):
        """How often this happens within WINDOW of any moment at which it could."""
        (i, *_), state = key
        if i.startswith("scene."):
            return 0
        line = self.timeline[i]
        could = [(t, after[0]) for (t, s, _), after in zip(line, line[1:] + [(self.end,)]) if s != state]
        length = sum(b - a for a, b in could)
        by_hand = set(times)
        return sum(min(WINDOW, b - a) for a, b in could if b in by_hand) / length if length else 1


def lasting(log, moments, hits):
    """Whether it held in the older half and in the newer half, not only on average."""
    middle = moments[len(moments) // 2]
    halves = [[t in hits for t in moments if (t < middle) == older] for older in (True, False)]
    return all(sum(half) >= 0.5 * len(half) for half in halves)


def together(entity_id):
    return COVERS_TOGETHER if entity_id.startswith("cover.") else TOGETHER


def presses(log, kinds=ACTIONS):
    """What was switched by hand: {(ids switched together, state): [t]}. A room and its bulbs become one."""
    changes = sorted((t, i, s) for i, line in log.timeline.items() if i.split(".")[0] in kinds
                     for t, s, by in line if by not in NOT_BY_HAND)
    count, both = defaultdict(int), defaultdict(int)
    at = 0
    for k, (t, i, s) in enumerate(changes):
        count[i] += 1
        while changes[at][0] < t - COVERS_TOGETHER:
            at += 1
        for other in {o for u, o, state in changes[at:k] if state == s and t - u <= min(together(i), together(o))} - {i}:
            both[tuple(sorted((i, other)))] += 1
    parent = {i: i for i in count}

    def root(i):
        while parent[i] != i:
            i = parent[i]
        return i
    for (a, b), n in both.items():
        if n >= 3 and n >= 0.7 * max(count[a], count[b]):
            parent[root(a)] = root(b)
    groups = defaultdict(list)
    for i in count:
        groups[root(i)].append(i)
    group = {i: tuple(sorted(ids)) for ids in groups.values() for i in ids}
    out = defaultdict(list)
    for t, i, s in changes:
        times = out[group[i], "on" if i.startswith("scene.") else s]
        if not times or t - times[-1] > together(i):
            times.append(t)
    return {key: times for key, times in out.items() if len(times) <= MAX_PER_DAY * len(log.days)}


WHEN = {
    "": lambda log, t: True,
    "when it's dark": lambda log, t: log.dark(t),
    "in daylight": lambda log, t: not log.dark(t),
    "on weekdays": lambda log, t: log.day(t).weekday() < 5,
    "on weekends": lambda log, t: log.day(t).weekday() >= 5,
}


def _followers(log, actions, same_device, automated, limits):
    """Trigger, then the action within WINDOW."""
    events = sorted((t, i, s) for i, line in log.timeline.items() if i.split(".")[0] in TRIGGERS for t, s, _ in line)
    when = [e[0] for e in events]
    by_trigger = defaultdict(list)
    for t, i, s in events:
        by_trigger[i, s].append(t)
    tried, found = 0, []
    soon = {key: log.usually_soon(key, times) for key, times in actions.items()}
    for (ids, state), times in actions.items():
        if len({log.day(t) for t in times}) < limits.days:
            continue
        days = defaultdict(set)
        for t in times:
            for k in range(bisect_left(when, t - WINDOW), bisect_left(when, t - 1)):
                days[events[k][1:]].add(log.day(t))
        for (trigger, to), seen in days.items():
            if len(seen) < limits.days or trigger in ids or same_device(trigger, ids) or automated(trigger, ids):
                continue
            chances = _chances(log, by_trigger[trigger, to], ids[0], state)
            delay = {t: d for t in chances if (d := _delay(times, t)) is not None}
            if len({log.day(t) for t in delay}) < limits.days:
                continue
            if trigger.startswith("cover.") and ids[0].startswith("cover.") and median(delay.values()) <= COVERS_TOGETHER:
                continue  # one press for both, though not often enough to count as one group
            for label, holds in WHEN.items():
                here = [t for t in chances if holds(log, t)]
                if len(here) < limits.days:
                    continue
                tried += 1
                delays = [delay[t] for t in here if t in delay]
                if len(delays) < limits.share * len(here):
                    continue
                hits = delay.keys() & here
                hit_days = {log.day(t) for t in hits}
                share = len(delays) / len(here)
                if len(hit_days) < limits.days or share < limits.share or not lasting(log, here, hits):
                    continue
                # the same time on other days, when this trigger did not just happen
                other = [_delay(times, t + d * 86400) is not None for t in here for d in (-3, -2, -1, 1, 2, 3)
                         if log.start < t + d * 86400 < log.end
                         and (ids[0].startswith("scene.") or log.state_at(ids[0], t + d * 86400) != state)
                         and not any(abs(t + d * 86400 - x) < WINDOW for x in near(by_trigger[trigger, to], t + d * 86400))]
                # A lamp that is on goes off sooner or later, whatever happened just before
                usual = max((sum(other) + 1) / (len(other) + 2), soon[ids, state])
                if share < MIN_LIFT * usual:
                    continue
                explains = sum(any(0 < t - x <= WINDOW for x in near(here, t)) for t in times) / len(times)
                found.append({"kind": "after", "trigger": trigger, "to": to, "only": label, "ids": ids, "state": state,
                              "ran": len(here), "right": len(delays), "days": len(hit_days), "share": share, "usual": usual,
                              "delay": median(delays), "steady": _is_steady(delays), "explains": explains, "luck": binomial_tail(len(delays), len(here), usual)})
    return tried, found


def _chances(log, triggers, entity_id, state):
    """The moments at which the trigger happened and there was something to do."""
    chances = []
    for t in triggers:
        if (not chances or t - chances[-1] >= WINDOW) and (
                entity_id.startswith("scene.") or log.state_at(entity_id, t) != state):
            chances.append(t)
    return chances


def _delay(times, t):
    """How long after `t` it was done, or None if that took longer than WINDOW."""
    k = bisect_right(times, t)
    return times[k] - t if k < len(times) and times[k] - t <= WINDOW else None


def _is_steady(delays):
    """Whether it follows after the same time each time, as a machine does. People vary."""
    middle = median(delays)
    return sum(abs(d - middle) <= STEADY for d in delays) >= MIN_STEADY * len(delays)


def without_machines(log, actions):
    """`presses` without those that a machine made: on a schedule, or the same time after something else, nearly every
    time that happens.

    A change that Home Assistant knows a person made always stays."""
    events = sorted((t, i, s) for i, line in log.timeline.items() for t, s, _ in line)
    when = [e[0] for e in events]
    happened = defaultdict(list)
    for t, i, s in events:
        happened[i, s].append(t)
    by_person = {(t, i) for i, line in log.timeline.items() for t, _, by in line if by == "person"}
    out = {}
    for (ids, state), times in actions.items():
        delays = defaultdict(dict)  # what came before -> {press: how long before}, the last time only
        for t in times:
            for k in range(bisect_left(when, t - WINDOW), bisect_left(when, t)):
                delays[events[k][1:]][t] = t - when[k]
        machine = scheduled(log, times)
        for before, found in delays.items():
            if len({log.day(t) for t in found}) < MIN_DAYS or not _is_steady(found.values()):
                continue
            middle = median(found.values())
            if _always_follows(log, happened[before], ids[0], state, times, middle):
                machine |= {t for t, d in found.items() if abs(d - middle) <= STEADY}
        if left := [t for t in times if t not in machine or any((t, i) in by_person for i in ids)]:
            out[ids, state] = left
    return out


def scheduled(log, times):
    """Those of `times` that a schedule made: at nearly the same moment by the clock or the sun, on at least half of the days."""
    found = set()
    kinds = {d: d.weekday() < 5 for d in log.days}
    for kind, value in (("clock", log.clock), ("sunrise", lambda t: t - log.sun(t)[0]), ("sunset", lambda t: t - log.sun(t)[1])):
        points, first = sorted((value(t), t) for t in times), 0
        for last in range(len(points)):
            while points[last][0] - points[first][0] > ON_SCHEDULE[kind]:
                first += 1
            if last - first + 1 < MIN_DAYS:
                continue
            middle = (points[first][0] + points[last][0]) / 2
            around = bisect_right(points, (middle + 1800, math.inf)) - bisect_left(points, (middle - 1800,))
            if last - first + 1 < MIN_SHARE * around:
                continue  # people with a fixed routine are close to a time, but not all within a minute or three
            here = {t for _, t in points[first:last + 1]}
            days = {log.day(t) for t in here}
            for only in (None, True, False):  # every day, weekdays, weekends
                possible = [d for d, is_weekday in kinds.items() if only in (None, is_weekday)]
                if len(hit := days.intersection(possible)) >= MIN_DAYS and len(hit) >= len(possible) / 2:
                    found |= here
    return found


def _always_follows(log, triggers, entity_id, state, times, delay):
    """Whether it follows after `delay` nearly every time there is something to do, if only in the dark or on some days.

    Someone who presses a switch soon after a motion sensor sees them is steady too, but the sensor also
    sees people who press nothing. When it happens again before the delay is over, a timer starts again."""
    latest = delay + STEADY
    chances = [t for t, after in zip(triggers, triggers[1:] + [math.inf]) if after - t > latest and t + latest < log.end
               and log.state_at(entity_id, t) != state]
    followed = {t for t in chances if bisect_left(times, t + delay - STEADY) < bisect_right(times, t + latest)}
    return any(
        len({log.day(t) for t in here & followed}) >= MIN_DAYS and len(here & followed) >= MIN_STEADY * len(here)
        for here in ({t for t in chances if holds(log, t)} for holds in WHEN.values()))


def near(times, t):
    return times[max(0, bisect_left(times, t - WINDOW)):bisect_right(times, t + WINDOW)]


def _by_clock(log, actions, limits):
    """The same thing at about the same time, by the clock or by the sun."""
    tried, found = 0, []
    for (ids, state), times in actions.items():
        if len({log.day(t) for t in times}) < limits.days:
            continue
        for label in ("", "on weekdays", "on weekends"):
            days = [d for d in log.days if label != "on weekdays" or d.weekday() < 5]
            days = [d for d in days if label != "on weekends" or d.weekday() >= 5]
            here = [t for t in times if WHEN[label](log, t)]
            if len(days) < limits.days or len(here) < limits.days:
                continue
            best = None
            for kind, value in (("clock", log.clock), ("sunset", lambda t: t - log.sun(t)[1])):
                tried += 1
                points = sorted((value(t), log.day(t)) for t in here)
                if kind == "sunset":
                    points = [p for p in points if abs(p[0]) <= NEAR_SUNSET]
                inside_days, b = defaultdict(int), 0
                for a in range(len(points)):  # a window that slides over the day
                    if a:
                        inside_days[points[a - 1][1]] -= 1
                    while b < len(points) and points[b][0] - points[a][0] <= CLOCK_WIDTH:
                        inside_days[points[b][1]] += 1
                        b += 1
                    hit = sum(n > 0 for n in inside_days.values())
                    if best and hit < best[0]:
                        continue
                    inside = points[a:b]
                    spread = pstdev([p[0] for p in inside])
                    if best is None or (hit, -spread) > (best[0], -best[1]):
                        best = (hit, spread, kind, median(p[0] for p in inside), {d for _, d in inside})
            hit, spread, kind, middle, hit_days = best
            share = hit / len(days)
            per_day = len(here) / len(days)
            # a window placed where it fits best covers more than its share, hence the 3
            usual = min(0.9, 1 - math.exp(-3 * per_day * CLOCK_WIDTH / (16 * 3600)))
            if hit < limits.days or hit < MIN_EXPLAINED * len(here) or share < MIN_LIFT * usual or not lasting(log, days, hit_days):
                continue
            # Weekdays or weekends alone are more tries, so more luck
            if share < (0.7 if label else limits.share):
                continue
            found.append({"kind": kind, "at": middle, "spread": spread, "only": label, "ids": ids, "state": state,
                          "ran": len(days), "right": hit, "days": hit, "share": share, "usual": usual,
                          "explains": hit / len(here), "luck": binomial_tail(hit, len(days), usual)})
    return tried, found


def find(rows: list[dict], home: Home, *, never=frozenset(), same_device=lambda a, b: False,
         automated=lambda trigger, ids: False, limits: Limits = SURE) -> list[dict]:
    """The habits that are too regular to be luck, best first, at most one per action.

    `steady` marks what a machine probably does already, `span` is how many days were searched.

    `never`: entity ids that no idea may switch. `automated`: whether an automation does this already."""
    if not rows:
        return []
    log = Log(rows, home)
    actions = {key: times for key, times in presses(log).items() if not never.intersection(key[0])}
    # What a schedule outside Home Assistant did, such as blinds that follow the sun. Home Assistant knows some presses were a person's
    by_person = {(t, i) for i, line in log.timeline.items() for t, _, by in line if by == "person"}
    for key, times in actions.items():
        machine = {t for t in scheduled(log, times) if not any((t, i) in by_person for i in key[0])}
        actions[key] = [t for t in times if t not in machine]
    tried_after, after = _followers(log, actions, same_device, automated, limits)
    tried_clock, clock = _by_clock(log, actions, limits)
    sure = [f for f in after + clock if f["luck"] * (tried_after + tried_clock) < limits.chance]
    # Something outside Home Assistant already does these, such as a schedule in the Hue app
    timers = {(f["ids"], f["state"]) for f in sure if f.get("spread", EXACT) < EXACT}
    best: dict[tuple, dict] = {}
    for f in sure:
        # A plain rule wins over a narrower one that is hardly better
        f["span"] = len(log.days)
        f["score"] = f["share"] * (0.4 + 0.6 * f["explains"]) * (0.93 if f["only"] else 1)
        key = f["ids"], f["state"]
        if key not in timers and (key not in best or f["score"] > best[key]["score"]):
            best[key] = f
    return sorted(best.values(), key=lambda f: -f["score"])


def check(habit: dict, rows: list[dict], home: Home, since: float) -> tuple[int, int]:
    """How often an automation for this would have run after `since`, and how often people did the same themselves."""
    if not rows:
        return 0, 0
    # Only what this habit is about, because this runs for every idea
    about = {habit["ids"][0], habit.get("trigger")}
    log = Log([r for r in rows if r["id"] in about], home, (min(r["t"] for r in rows), max(r["t"] for r in rows)))
    first, state = habit["ids"][0], habit["state"]
    times = [t for t, s, by in log.timeline.get(first, []) if by not in NOT_BY_HAND and (s == state or first.startswith("scene."))]
    holds = WHEN[habit["only"]]
    if habit["kind"] == "after":
        ran = [t for t in _chances(log, [t for t, s, _ in log.timeline.get(habit["trigger"], []) if s == habit["to"]], first, state)
               if since < t < log.end - WINDOW and holds(log, t)]
        return len(ran), sum(_delay(times, t) is not None for t in ran)
    value = log.clock if habit["kind"] == "clock" else lambda t: t - log.sun(t)[1]
    days = [d for d in log.days if log.starts(d) >= since and log.starts(d) + 86400 <= log.end
            and holds(log, log.starts(d) + 43200)]
    right = {log.day(t) for t in times if abs(value(t) - habit["at"]) <= CLOCK_WIDTH / 2}
    return len(days), len(right.intersection(days))


def undone(rows, home, within=300, min_days=4, min_share=0.25):
    """Automations that people keep undoing: they switched something, and someone switched it back soon after."""
    log, out = Log(rows, home), []
    for i, line in log.timeline.items():
        runs, back = 0, set()
        for (t, _, by), after in zip(line, line[1:] + [None]):
            if by == "automation":
                runs += 1
                if after and after[2] not in NOT_BY_HAND and after[0] - t <= within:
                    back.add(log.day(t))
        if len(back) >= min_days and len(back) >= min_share * runs:
            out.append({"id": i, "runs": runs, "undone": len(back)})
    return out


def blind_sensors(rows, home, rooms, around=120, min_presses=8, min_share=0.2):
    """Presence and motion sensors that saw nobody while someone pressed a switch in the same room.

    `rooms`: {room: {"sensors": [...], "devices": [...]}}. A press from a phone counts too, so this is a hint, not proof."""
    log, out = Log(rows, home), []
    for room, inside in rooms.items():
        pressed = sorted(t for i in inside["devices"] for t, _, by in log.timeline.get(i, []) if by not in NOT_BY_HAND)
        pressed = [t for k, t in enumerate(pressed) if not k or t - pressed[k - 1] > around]
        for sensor in inside["sensors"]:
            line = log.timeline.get(sensor, [])
            if not line or len(pressed) < min_presses:
                continue
            on = [t for t, s, _ in line if s == "on"]
            missed = sum(log.state_at(sensor, t) != "on" and
                         bisect_right(on, t + around) == bisect_left(on, t - around) for t in pressed)
            if missed >= min_share * len(pressed):
                out.append({"id": sensor, "room": room, "presses": len(pressed), "missed": missed})
    return sorted(out, key=lambda s: -s["missed"] / s["presses"])


def away_but_active(rows, home, people, sensors, at_least=1800, settle=600, min_times=3):
    """How often every phone was away while a switch or motion sensor still noticed someone at home."""
    log, moments, out = Log(rows, home), [], []
    if not people or not all(log.timeline.get(p) for p in people):
        return None
    for p in people:
        moments += [(t, p, s) for t, s, _ in log.timeline[p]]
    where, since = {}, None
    for t, p, s in sorted(moments) + [(log.end, None, None)]:
        gone = len(where) == len(people) and "home" not in where.values()
        if gone and since is None:
            since = last
        if p:
            where[p] = s
        last = t
        if since is not None and (p is None or s == "home"):
            if t - since >= at_least:
                out.append((since + settle, t - settle))
            since = None
    noticed = sorted(t for i, line in log.timeline.items() for t, s, by in line
                     if (i in sensors and s == "on") or (i.split(".")[0] in ACTIONS and by == "unknown"))
    busy = sum(bisect_left(noticed, b) > bisect_right(noticed, a) for a, b in out)
    return {"times": len(out), "active": busy} if len(out) >= min_times else None
