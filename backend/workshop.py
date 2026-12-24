"""What the workshop shows: every automation in plain words, its last runs, and what is wrong with it.

Only problems that are certain without knowing what the person wanted, such as a sensor that no
longer exists. Anything else is for Claude, who is asked with "Find a fix".
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from . import bridge_client as bridge
from . import plain_words, versions
from .checks import scenes_made_here
from .diagnose import find_references
from .plain_words import Describer
from .redact import redact

log = logging.getLogger(__name__)

MAX_RUNS = 5  # as many as Home Assistant keeps
MAX_NAMED = 3
_AT_ONCE = 8  # requests for configs

# HA's script_execution values: a kind for the colour, and what to say
_OUTCOMES = {
    "finished": ("done", "Ran to the end"),
    "failed_conditions": ("held", "Stopped at “Only if”"),
    "failed_single": ("held", "Skipped, the last run was still going"),
    "failed_max_runs": ("held", "Skipped, too many runs at once"),
    "aborted": ("held", "Stopped on the way"),
    "cancelled": ("held", "Cancelled"),
    "error": ("error", "Stopped by an error"),
    "disallowed_recursion_detected": ("error", "Stopped, it was starting itself"),
}


def _run(trace: dict) -> dict:
    execution = trace.get("script_execution")
    kind, text = _OUTCOMES.get(execution, ("held", "Didn't finish")) if execution or trace.get("state") == "stopped" else ("running", "Running now")
    return {"at": trace["timestamp"]["start"], "result": kind, "text": text,
            "error": redact(str(trace["error"]))[:200] if trace.get("error") else None}


def _listed(names: list[str]) -> str:
    shown = names[:MAX_NAMED]
    more = [f"{len(names) - MAX_NAMED} more"] if len(names) > MAX_NAMED else []
    parts = shown + more
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _problem(config: dict, state: str, home: dict[str, dict], gone: set[str], runs: list[dict], says: Describer) -> Optional[dict]:
    """The first thing that is certainly wrong: {part, text}. `gone`: device ids nobody knows."""
    if state == "unavailable":
        return {"part": None, "text": "Home Assistant can't load it, usually because of a mistake in its YAML."}

    parts = {"when": plain_words.triggers(config), "only_if": plain_words.conditions(config), "then": plain_words.actions(config)}
    made_here = scenes_made_here(config)

    def missing(part: Any) -> list[str]:
        entities, devices = find_references(part, home.keys())
        return [*sorted(says.name(e) for e in entities - home.keys() - made_here), *(["a device"] if devices & gone else [])]

    if lost := missing(parts["when"]):
        never = all(missing(t) for t in parts["when"])
        text = "It can't start any more" if never else "One of the things that start it can't happen any more"
        return {"part": "when", "text": f"{text}. It waits for {_listed(lost)}, which Home Assistant no longer has."}
    for part, what in (("only_if", "It checks"), ("then", "It uses")):
        if lost := missing(parts[part]):
            return {"part": part, "text": f"{what} {_listed(lost)}, which Home Assistant no longer has."}

    if runs and runs[0]["result"] == "error":
        return {"part": "then", "text": f"Its last run stopped with an error{': ' + runs[0]['error'] if runs[0]['error'] else ''}."}
    for part, inside in parts.items():
        entities, _ = find_references(inside, home.keys())
        if silent := sorted(says.name(e) for e in entities if home.get(e, {}).get("state") == "unavailable"):
            return {"part": part, "text": f"{_listed(silent)} {'is' if len(silent) == 1 else 'are'}n't responding."}
    return None


def _steps(says: Describer, config: dict) -> dict[str, list[str]]:
    try:
        return says.describe(config)
    except Exception as e:  # one odd automation must not hide all the others
        log.warning("workshop: could not put %s in words: %r", versions.name_of(config), e)
        return {"when": ["Something I can't put in words"], "only_if": [], "then": []}


def describe(configs: dict[str, dict], entities: list[dict], resolved: dict[str, dict], gone: set[str],
             traces: Optional[list[dict]]) -> list[dict]:
    """`configs` by automation id. `resolved`: what the bridge knows about the opaque ids in them.
    `traces` is None if Home Assistant wouldn't show them."""
    home = {e["entity_id"]: e for e in entities}
    attributes = {i: e.get("attributes") or {} for i, e in home.items()}
    names = {i: a["friendly_name"] for i, a in attributes.items() if a.get("friendly_name")}
    for opaque, found in resolved.items():
        if known := names.get(found.get("entity_id")) or found.get("device_name"):
            names[opaque] = known
    says = Describer(names, {i: a["device_class"] for i, a in attributes.items() if a.get("device_class")})
    by_id = {str(a.get("id")): i for i, a in attributes.items() if i.startswith("automation.")}
    history: dict[str, list[dict]] = {}
    for trace in sorted(traces or [], key=lambda t: t["timestamp"]["start"], reverse=True):
        if trace.get("state") != "not_triggered" and trace.get("script_execution") != "not_triggered":
            history.setdefault(str(trace.get("item_id")), []).append(trace)

    found = []
    for automation_id, config in configs.items():
        entity_id = by_id.get(automation_id)
        state = home[entity_id]["state"] if entity_id else "unavailable"
        runs = [_run(t) for t in history.get(automation_id, [])[:MAX_RUNS]]
        found.append({
            "id": automation_id,
            "entity_id": entity_id,
            "name": redact(str(versions.name_of(config) or automation_id)),
            "description": redact(str(config["description"]))[:1000] if config.get("description") else None,
            "is_on": state == "on",
            "steps": {part: list(map(redact, lines)) for part, lines in _steps(says, config).items()},
            "problem": _problem(config, state, home, gone, runs, says),
            "last_ran": attributes.get(entity_id, {}).get("last_triggered"),
            "runs": runs,
        })
    return sorted(found, key=lambda a: (not a["problem"], not a["is_on"], a["name"].lower()))


async def read_configs(listed: list[dict], or_saved: bool = False) -> tuple[dict[str, dict], dict[str, dict]]:
    """(the config of each automation that can be read, what the bridge knows about the opaque ids in them).

    An opaque id that nobody knows any more has an empty dict, and one that couldn't be looked up isn't there.
    `or_saved`: take the last saved version of an automation that Home Assistant is too slow to give."""
    limit = asyncio.Semaphore(_AT_ONCE)

    async def read(automation: dict) -> Optional[dict]:
        async with limit:
            try:
                return await versions.read_listed("automation", automation)
            except Exception as e:
                log.warning("workshop: could not read automation %s: %r", automation["id"], e)
                saved = versions.last_saved("automation", automation["id"]) if or_saved else None
                return saved["config"] if saved else None

    async def resolve(opaque: str) -> Optional[dict]:
        async with limit:
            try:
                return await bridge.resolve_id(opaque)
            except httpx.HTTPStatusError as e:
                return {} if e.response.status_code == 404 else None

    configs = {a["id"]: c for a, c in zip(listed, await asyncio.gather(*map(read, listed)), strict=True) if c is not None}
    opaque = sorted(find_references(list(configs.values()), set())[1])
    answers = zip(opaque, await asyncio.gather(*map(resolve, opaque)), strict=True)
    return configs, {i: a for i, a in answers if a is not None}


async def overview() -> list[dict]:
    """Every automation that Home Assistant lets the app read, those with a problem first."""
    (entities, _), listed = await asyncio.gather(bridge.get_entities(), bridge.list_automations())

    async def runs() -> Optional[list[dict]]:
        try:
            return await bridge.get_traces("automation")
        except Exception as e:
            log.warning("workshop: could not read the last runs: %s", e)
            return None

    traces, (configs, answers) = await asyncio.gather(runs(), read_configs(listed))
    return describe(configs, entities, {i: a for i, a in answers.items() if a}, {i for i, a in answers.items() if a == {}}, traces)
