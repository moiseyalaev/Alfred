"""Finds what would stop an automation or script from working, by asking Home Assistant.

For showing Claude why one is broken, and for sending back a draft or fix that would be broken too. If
Home Assistant can't be asked, nothing is reported: a check that didn't run is not a problem.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, NamedTuple

from . import bridge_client as bridge
from .diagnose import MAX_RESULT_CHARS, find_references
from .plain_words import actions, conditions, triggers
from .redact import redact

log = logging.getLogger(__name__)

MAX_OFFERED = 40
MAX_TEMPLATES = 20  # as many as the bridge takes at once
_ACTION = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")
_IN_TEMPLATE = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
# What Home Assistant fills in only while an automation or script runs
_RUN_VALUES = {"trigger", "this", "repeat", "wait", "context"}


def scenes_made_here(config: Any) -> set[str]:
    """Scenes that scene.create makes while the automation runs don't exist before."""
    if isinstance(config, dict):
        found = {f"scene.{config['scene_id']}"} if isinstance(config.get("scene_id"), str) else set()
        return found.union(*map(scenes_made_here, config.values()))
    return set().union(*map(scenes_made_here, config)) if isinstance(config, list) else set()


def _called(node: Any) -> set[str]:
    """The actions a config calls, such as light.turn_on. Not those in templates."""
    if isinstance(node, list):
        return set().union(*map(_called, node))
    if not isinstance(node, dict):
        return set()
    names = {node[k] for k in ("action", "service") if isinstance(node.get(k), str)}
    # What is sent along can have an "action" of its own, such as a button in a notification
    inside = (v for k, v in node.items() if k not in ("data", "event_data"))
    return {n for n in names if _ACTION.fullmatch(n)}.union(*map(_called, inside))


async def missing_actions(config: dict) -> dict[str, dict]:
    """Actions Home Assistant doesn't have, each with those it does have of the same kind."""
    called = _called(config)
    if not called:
        return {}
    try:
        offered = await bridge.get_services()
    except Exception as e:
        log.warning("could not list the actions: %s", e)
        return {}
    missing = {}
    for name in sorted(called):
        domain, service = name.split(".")
        if service not in offered.get(domain, []):
            missing[name] = {"available": [f"{domain}.{s}" for s in offered.get(domain, [])[:MAX_OFFERED]]}
    return missing


async def find_mistakes(config: dict) -> dict[str, str]:
    """Why Home Assistant couldn't load this, by part. Doesn't know about blueprints."""
    if "use_blueprint" in config:
        return {}
    parts = {"triggers": triggers(config), "conditions": conditions(config),
             "actions": actions(config)}
    try:
        answer = await bridge.check_config({k: v for k, v in parts.items() if v})
    except Exception as e:
        log.warning("could not check a config: %s", e)
        return {}
    return {part: str(result.get("error")) for part, result in answer.items() if not result["valid"]}


async def _missing_entities(config: dict) -> set[str]:
    try:
        entities, _ = await bridge.get_entities()
    except Exception as e:
        log.warning("could not list the entities: %s", e)
        return set()
    known = {e["entity_id"] for e in entities}
    return find_references(config, known)[0] - known - scenes_made_here(config)


class Tried(NamedTuple):
    """How the templates of a config did on the current states."""
    problems: list[str]  # in sentences
    results: dict[str, Any]
    not_tried: list[str]  # they use values that exist only during a run


def templates(config: Any) -> list[str]:
    """Every different template in a config, in order."""
    if isinstance(config, str):
        return [config] if "{{" in config or "{%" in config else []
    inside = config.values() if isinstance(config, dict) else config if isinstance(config, list) else ()
    return list(dict.fromkeys(t for v in inside for t in templates(v)))


def _names_set(config: Any) -> set[str]:
    """Names that the config itself gives a value while it runs."""
    if isinstance(config, list):
        return set().union(*map(_names_set, config))
    if not isinstance(config, dict):
        return set()
    names = {str(name) for k in ("variables", "trigger_variables", "fields") if isinstance(config.get(k), dict)
             for name in config[k]}
    if isinstance(config.get("response_variable"), str):
        names.add(config["response_variable"])
    return names.union(*map(_names_set, config.values()))


def _uses(template: str) -> set[str]:
    return set(re.findall(r"\w+", _QUOTED.sub("", " ".join(_IN_TEMPLATE.findall(template)))))


def in_short(value: Any) -> Any:
    """A template's result for Claude: without secrets, and not too long."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    text = redact(str(value))
    return text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + "…"


async def try_templates(config: dict, known: list[str] = ()) -> Tried:
    """Render the config's templates, except those in `known`. Doesn't know about blueprints."""
    if "use_blueprint" in config:
        return Tried([], {}, [])
    given = _RUN_VALUES | _names_set(config)
    found = [t for t in templates(config) if t not in known]
    alone = [t for t in found if not _uses(t) & given][:MAX_TEMPLATES]
    not_tried = [t for t in found if t not in alone]
    if not alone:
        return Tried([], {}, not_tried)
    try:
        answers = await bridge.render_templates(alone)
    except Exception as e:
        log.warning("could not try the templates: %s", e)
        return Tried([], {}, found)
    problems, results = [], {}
    for template, answer in zip(alone, answers):
        # An unknown name is only a warning to Home Assistant, but nothing will ever set it
        if wrong := answer.get("error") or "; ".join(answer.get("warnings") or []):
            problems.append(f"The template {template} fails on the current states: {in_short(wrong)}.")
        else:
            results[template] = in_short(answer.get("result"))
    return Tried(problems, results, not_tried)


async def missing(config: dict) -> list[str]:
    """Entities and actions that Home Assistant doesn't have, in sentences."""
    entities, unknown = await asyncio.gather(_missing_entities(config), missing_actions(config))
    problems = [f"{e} does not exist in Home Assistant." for e in sorted(entities)]
    for name, found in unknown.items():
        problems.append(f"The action {name} does not exist; there is {', '.join(found['available']) or 'nothing like it'}.")
    return problems


async def rejections(config: dict) -> list[str]:
    """Why Home Assistant couldn't load it, in sentences."""
    return [f"Home Assistant rejects the {part}: {error}." for part, error in (await find_mistakes(config)).items()]


async def what_would_fail(config: dict) -> list[str]:
    """What is certainly wrong with a config that is about to be suggested, in sentences."""
    gone, rejected, tried = await asyncio.gather(missing(config), rejections(config), try_templates(config))
    return gone + rejected + tried.problems
