"""Checks on a scene before it is shown or saved."""
from __future__ import annotations

from typing import Any

from . import devices


def find_errors(config: Any) -> list[str]:
    """Why Home Assistant would refuse this scene. Empty if it wouldn't."""
    if not isinstance(config, dict):
        return ["A scene must be a YAML mapping with 'name' and 'entities'."]
    errors = []
    if not config.get("name"):
        errors.append("Missing required field: 'name'")
    entities = config.get("entities")
    if not isinstance(entities, dict) or not entities:
        return [*errors, "'entities' must map at least one entity id to the state it should get"]
    for entity_id, wanted in entities.items():
        state = wanted.get("state") if isinstance(wanted, dict) else wanted
        if not isinstance(entity_id, str) or "." not in entity_id:
            errors.append(f"'{entity_id}' is not an entity id")
        elif not isinstance(state, (str, bool)):  # unquoted on and off are booleans in YAML
            errors.append(f"{entity_id} needs a state in quotes, such as \"on\" or \"21\"")
    return errors


async def risk_warning(config: Any) -> str | None:
    """What to tell the user when a scene reaches a lock, garage door, alarm or similar.

    control_device asks before it turns such a scene on, but nothing else in the home does.
    """
    if find_errors(config):
        return None  # reported on its own, and it can't be saved
    risky = await devices.risky_names(list(config["entities"]))
    if not risky:
        return None
    return (
        f"This scene also controls {', '.join(risky)}. This app asks before turning it on, but a "
        "dashboard, voice assistant or automation that uses the scene will not."
    )
