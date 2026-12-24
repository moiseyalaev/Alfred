"""What could be better about the automations someone already has. No model, only counting.

`find` looks at what happened after each automation ran: someone undid it, did the rest by hand, or a
light went off and came straight back. It also names automations that rely on a sensor that misses
people or on phones alone, and those that no longer run. Whether something is broken is for
`workshop.py`. Here it works, but maybe not the way people want.

Counting starts when an automation was last changed, or a fix would be blamed for what came before it.
"""
from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from datetime import datetime
from statistics import median
from typing import Any, NamedTuple, Optional

from . import habits, plain_words

DAYS = 14          # how far back it looks
SOON = 300         # undone within these seconds
MIN_TIMES = 4
MIN_DAYS = 3
MIN_SHARE = 0.25   # of the times it switched something
BY_HAND = 10       # what follows sooner than this is usually another app, or a device that is linked to the first
MAX_PER_DAY = 10   # what is switched more often than this follows anything sooner or later
IDLE_DAYS = 30
# States that Claude may read. An integration can put any text in a state, also one that reads like an order
PLAIN_STATES = frozenset({
    "on", "off", "open", "closed", "home", "away", "playing", "paused", "idle", "standby", "buffering",
    "heat", "cool", "heat_cool", "auto", "dry", "fan_only",
})


class Automation(NamedTuple):
    id: str                   # its entity id
    is_on: bool
    config: dict
    starts: frozenset[str]    # entities in When and Only if
    mentions: frozenset[str]  # entities anywhere in it
    changed_at: float = 0     # when it was last edited, as far as the app knows
    last_ran: Optional[float] = None


def _finding(check: str, automation: Automation, about: str = "", **more: Any) -> dict:
    """`id` says which finding this is, so that tomorrow's look updates it instead of adding another."""
    return {"kind": "better", "id": " ".join(filter(None, (check, automation.id, about))),
            "check": check, "automation": automation.id, **more}


def _switched_back(log: habits.Log, causes: dict, automations: dict[str, Automation]) -> list[dict]:
    """What was undone soon after: by someone, or because the light turned out to be needed."""
    ran: dict[tuple, int] = defaultdict(int)
    undone, returned = defaultdict(list), defaultdict(list)
    for i, line in log.timeline.items():
        if i.split(".", 1)[0] not in habits.ACTIONS or i.startswith("scene."):
            continue
        for k, (t, state, by) in enumerate(line):
            automation = automations.get(causes.get((t, i))) if by == "automation" else None
            if not automation or t <= automation.changed_at:
                continue
            ran[automation.id, i, state] += 1
            if not k or k + 1 == len(line):
                continue
            (before, (after, now, who)) = line[k - 1][1], line[k + 1]
            if after - t > SOON or now != before:
                continue
            if who not in habits.NOT_BY_HAND:
                undone[automation.id, i, state].append((t, after - t))
            elif who == "automation" and state == "off" and (other := causes.get((after, i))):
                # Only this way round: a light that goes on and soon off again is what a timer does
                returned[automation.id, i, state].append((t, other))

    def is_often(key: tuple, times: list) -> bool:
        return (len(times) >= MIN_TIMES and len(times) >= MIN_SHARE * ran[key]
                and len({log.day(t) for t, _ in times}) >= MIN_DAYS)

    def grouped(found: dict[tuple, list]) -> Iterator[tuple]:
        """(automation, thing, state, times, the other things) for each automation, or a room would be a line for every lamp."""
        groups = defaultdict(list)
        for key, times in found.items():
            if is_often(key, times):
                groups[key[0]].append((-len(times), key, times))
        for automation, inside in groups.items():
            inside.sort(key=lambda g: g[:2])
            _, (_, thing, state), times = inside[0]
            yield automation, thing, state, times, sorted({key[1] for _, key, _ in inside} - {thing})

    found = []
    for automation, thing, state, times, others in grouped(undone):
        delays = [d for _, d in times]
        found.append(_finding("undone", automations[automation], thing=thing, others=others, state=state, ran=ran[automation, thing, state],
                              times=len(times), days=len({log.day(t) for t, _ in times}),
                              is_machine=median(delays) < BY_HAND or habits._is_steady(delays)))
    for automation, thing, state, times, others in grouped(returned):
        by = [other for _, other in times]
        found.append(_finding("returned", automations[automation], thing=thing, others=others, ran=ran[automation, thing, state],
                              times=len(times), other=max(sorted(set(by)), key=by.count)))
    return found


def _finished_by_hand(log: habits.Log, rows: list[dict], automations: dict[str, Automation], never: frozenset[str]) -> list[dict]:
    """What someone keeps doing right after an automation ran, and it could do too."""
    runs, does = defaultdict(list), defaultdict(set)
    for r in rows:
        automation = automations.get(r["cause"]) if r["by"] == "automation" else None
        if automation and r["t"] > automation.changed_at:
            does[automation.id].add(r["id"])
            runs[automation.id].append(r["t"])
    presses = {}
    for key, times in habits.presses(log).items():
        if not never.intersection(key[0]) and habits.MIN_DAYS <= len(times) <= MAX_PER_DAY * len(log.days):
            machine = habits.scheduled(log, times)
            presses[key] = [t for t in times if t not in machine]

    found = []
    for automation, ran in runs.items():
        known = does[automation] | automations[automation].mentions
        for (ids, state), times in presses.items():
            if known.intersection(ids):
                continue
            chances = habits._chances(log, ran, ids[0], state)
            delays = {t: d for t in chances if (d := habits._delay(times, t)) is not None}
            if (len({log.day(t) for t in delays}) < habits.MIN_DAYS or len(delays) < habits.MIN_SHARE * len(chances)
                    or median(delays.values()) < BY_HAND or habits._is_steady(list(delays.values()))
                    or not habits.lasting(log, chances, delays)
                    # Someone who switches it all the time also does so after an automation
                    or len(delays) / len(chances) < habits.MIN_LIFT * log.usually_soon((ids, state), times)):
                continue
            found.append(_finding("finished", automations[automation], f"{ids[0]} {state}", things=list(ids), state=state,
                                  ran=len(chances), times=len(delays), delay=median(delays.values())))
    return found


def _expects_empty_home(config: dict, people: set[str]) -> bool:
    """Whether it waits for, or checks, that everyone's phone is away."""
    away: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                walk(item)
        if not isinstance(node, dict):
            return
        ids = {i for i in plain_words.as_list(node.get("entity_id")) if isinstance(i, str)}
        states = [str(s) for s in plain_words.as_list(node.get("to", node.get("state")))]
        if "not_home" in states or node.get("event") == "leave":
            away.update(ids)
        if "zone.home" in ids and ("0" in states or str(node.get("below")) in ("1", "0.5")):
            away.add("zone.home")
        for item in node.values():
            walk(item)
    walk(plain_words.triggers(config) + plain_words.conditions(config))
    return "zone.home" in away or bool(people) and people <= away


def find(rows: list[dict], home: habits.Home, automations: list[Automation], *, never: frozenset[str] = frozenset(),
         sensors: set[str] = frozenset(), people: set[str] = frozenset(), blind: list[dict] = (), away: Optional[dict] = None,
         now: Optional[float] = None) -> list[dict]:
    """`sensors`: every presence sensor. `blind` and `away`: what `habits` found."""
    now = now or time.time()
    automations = [a for a in automations if a.is_on]
    rows = [r for r in rows if r["t"] > now - DAYS * 86400]
    known, found = {a.id: a for a in automations}, []
    if rows:
        log, causes = habits.Log(rows, home), {(r["t"], r["id"]): r["cause"] for r in rows}
        found += _switched_back(log, causes, known) + _finished_by_hand(log, rows, known, never)
        for finding in found:
            finding["span"] = max(1, round((log.end - max(log.start, known[finding["automation"]].changed_at)) / 86400))
    for automation in automations:
        found += [_finding("blind", automation, s["id"], thing=s["id"], **{k: s[k] for k in ("presses", "missed")})
                  for s in blind if s["id"] in automation.starts]
        if away and away["active"] and not sensors & automation.mentions and _expects_empty_home(automation.config, people):
            found.append(_finding("phones", automation, **away))
        if automation.last_ran and now - max(automation.last_ran, automation.changed_at) > IDLE_DAYS * 86400:
            found.append(_finding("idle", automation, last_ran=automation.last_ran))
    return found


def worth(finding: dict) -> float:
    """How often a day it gets in the way."""
    return finding.get("times", 0) / finding.get("span", DAYS)


def describe(finding: dict, name: Callable[[str], str], now: Optional[float] = None) -> tuple[str, str]:
    """A finding as (a few words, a sentence or two), without a model."""
    f, check = finding, finding["check"]
    if check == "undone":
        did = f"set {name(f['thing'])} to {f['state']}" if f["state"] not in ("on", "off") else f"turned {f['state']} {name(f['thing'])}"
        text = f"It {did} {f['ran']} times in {_days(f['span'])}. {f['times']} times that was undone within 5 minutes."
        if f["is_machine"]:
            text += " It came so soon, or so regularly, that another app or a linked device may be doing that."
        return f"Undone {f['times']} of {f['ran']} times", text + _also(f, name)
    if check == "returned":
        other = "it" if f["other"] == f["automation"] else f"“{name(f['other'])}”"
        return (f"Came back on {f['times']} of {f['ran']} times",
                f"It turned off {name(f['thing'])} {f['ran']} times in {_days(f['span'])}. {f['times']} times {other} turned it on again "
                "within 5 minutes, so it may be turning it off too soon." + _also(f, name))
    if check == "finished":
        things = [name(i) for i in f["things"]]
        what = " and ".join(things) if len(things) < 3 else f"{things[0]} and {len(things) - 1} more"
        did = f"started {what}" if f["things"][0].startswith("scene.") else (
            f"turned {f['state']} {what}" if f["state"] in ("on", "off") else f"set {what} to {f['state']}")
        after = f"{round(f['delay'])} seconds" if f["delay"] < 90 else f"{round(f['delay'] / 60)} minutes"
        return ("Someone does the rest by hand",
                f"{f['times']} of the {f['ran']} times it ran, someone then {did}, usually after {after}. It could do that right away.")
    if check == "blind":
        return ("Its sensor misses people",
                f"It relies on {name(f['thing'])}. In two weeks someone used a switch in the same room {f['presses']} times, "
                f"and {f['missed']} times that sensor noticed nobody.")
    if check == "phones":
        return ("Only checks phones",
                f"It takes the home to be empty when the phones are away. That happened {f['times']} times in two weeks, "
                f"and {f['active']} of those times a sensor or switch still noticed someone.")
    days = _days(((now or time.time()) - f["last_ran"]) / 86400)
    return f"Hasn’t run for {days}", f"It hasn’t run for {days}. If you still want it, something may keep it from starting. If not, you can turn it off."


def for_claude(finding: dict, now: Optional[float] = None) -> str:
    """A finding in a sentence or two without any text from outside: ids instead of names, and only known states."""
    state = finding.get("state")
    return describe({**finding, "state": state if state in PLAIN_STATES else "another state"}, str, now)[1]


def _also(finding: dict, name: Callable[[str], str]) -> str:
    others = [name(i) for i in finding["others"]]
    shown = others if len(others) < 4 else [*others[:2], f"{len(others) - 2} more"]
    return f" The same goes for {' and '.join(filter(None, (', '.join(shown[:-1]), shown[-1])))}." if others else ""


def _days(count: float) -> str:
    return "a day" if round(count) <= 1 else f"{round(count)} days"


def timestamp(value: Any) -> Optional[float]:
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError):
        return None
