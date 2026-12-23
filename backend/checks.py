"""Finds what would stop an automation or script from working, by asking Home Assistant.

For showing Claude why one is broken, and for sending back a fix that would be broken too. If
Home Assistant can't be asked, nothing is reported: a check that didn't run is not a problem.
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any

from . import bridge_client as bridge
from .diagnose import find_references
from .plain_words import actions, conditions, triggers

log = logging.getLogger(__name__)

MAX_OFFERED = 40
_ACTION = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")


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


async def what_would_fail(config: dict) -> list[str]:
    """What is certainly wrong with a config that is about to be suggested, in sentences."""
    entities, unknown, mistakes = await asyncio.gather(
        _missing_entities(config), missing_actions(config), find_mistakes(config))
    problems = [f"{e} does not exist in Home Assistant." for e in sorted(entities)]
    for name, found in unknown.items():
        problems.append(f"The action {name} does not exist; there is {', '.join(found['available']) or 'nothing like it'}.")
    return problems + [f"Home Assistant rejects the {part}: {error}." for part, error in mistakes.items()]
