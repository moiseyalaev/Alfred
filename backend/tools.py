"""Claude tool definitions and dispatch logic for HA automation."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

import yaml

from . import bridge_client as bridge
from . import versions
from .history import summarize

log = logging.getLogger(__name__)

TOOLS = [
    {
        "name": "get_entity_details",
        "description": (
            "Get the current state and all attributes for a specific Home Assistant entity. "
            "Use this when you need more detail about a device before writing an automation."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_id": {
                    "type": "string",
                    "description": "The entity_id to look up, e.g. light.living_room_ceiling",
                }
            },
            "required": ["entity_id"],
        },
    },
    {
        "name": "propose_automation",
        "description": (
            "Propose an automation to the user. Surfaces a YAML preview with Confirm/Cancel "
            "buttons in the UI. Do NOT call create_automation — wait for the user to confirm."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Short human-readable name for the automation",
                },
                "description": {
                    "type": "string",
                    "description": "Plain English explanation of what this automation does",
                },
                "yaml": {
                    "type": "string",
                    "description": "Complete Home Assistant automation YAML, ready to be written",
                },
                "existing_id": {
                    "type": "string",
                    "description": (
                        "Set this to edit an existing automation instead of creating a new one. "
                        "Use the id from list_existing, and read_existing it first so your YAML "
                        "keeps everything the user didn't ask to change."
                    ),
                },
            },
            "required": ["name", "description", "yaml"],
        },
    },
    {
        "name": "create_automation",
        "description": (
            "Write a confirmed automation to Home Assistant. Only call this after the user "
            "has explicitly confirmed the proposed automation. The backend enforces this — "
            "the call will fail if the user has not confirmed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "automation_id": {
                    "type": "string",
                    "description": "The id returned when propose_automation was called",
                }
            },
            "required": ["automation_id"],
        },
    },
    {
        "name": "propose_script",
        "description": (
            "Propose a Home Assistant script to the user. Surfaces a YAML preview with "
            "Confirm/Cancel buttons in the UI. Do NOT call create_script — wait for the "
            "user to confirm. A script is a reusable sequence of actions; it has NO "
            "triggers and NO conditions at the top level. Required keys: 'alias', "
            "'sequence' (a list of action steps). Optional: 'mode' "
            "(single | restart | queued | parallel), 'variables', 'icon', 'description'."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short human-readable name for the script"},
                "description": {"type": "string", "description": "Plain English explanation of what this script does"},
                "yaml": {"type": "string", "description": "Complete Home Assistant script YAML, ready to be written"},
                "existing_id": {
                    "type": "string",
                    "description": (
                        "Set this to edit an existing script instead of creating a new one. "
                        "Use the id from list_existing, and read_existing it first."
                    ),
                },
            },
            "required": ["name", "description", "yaml"],
        },
    },
    {
        "name": "create_script",
        "description": (
            "Write a confirmed script to Home Assistant. Only call this after the user "
            "has explicitly confirmed the proposed script. The backend enforces this — "
            "the call will fail if the user has not confirmed."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "automation_id": {
                    "type": "string",
                    "description": "The id returned when propose_script was called (or the existing script id if editing)",
                }
            },
            "required": ["automation_id"],
        },
    },
    {
        "name": "list_existing",
        "description": (
            "List every automation and script that already exists in Home Assistant, "
            "with the id and name of each. Read-only."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_existing",
        "description": (
            "Read the full current YAML of an existing automation or script. Read-only. "
            "Use it before proposing an edit to an existing entry."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["automation", "script"]},
                "id": {"type": "string", "description": "The id from list_existing"},
            },
            "required": ["kind", "id"],
        },
    },
    {
        "name": "list_versions",
        "description": (
            "List the saved versions of an existing automation or script, newest first: when "
            "each was saved, where the change came from (this app, a restore, or an edit in "
            "Home Assistant) and how many lines changed. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["automation", "script"]},
                "id": {"type": "string", "description": "The id from list_existing"},
            },
            "required": ["kind", "id"],
        },
    },
    {
        "name": "read_version",
        "description": (
            "Read the full YAML of one saved version. Read-only. To put it back, pass that "
            "YAML to propose_automation or propose_script with existing_id set, so the user "
            "can confirm it."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "version_id": {"type": "integer", "description": "The version_id from list_versions"},
            },
            "required": ["version_id"],
        },
    },
    {
        "name": "resolve_ids",
        "description": (
            "Turn the opaque ids found in automation YAML (the `entity_id` and `device_id` "
            "hex strings in device triggers/conditions/actions) into real entity ids like "
            "binary_sensor.desk_occupancy, with device and area names. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"ids": {"type": "array", "items": {"type": "string"}}},
            "required": ["ids"],
        },
    },
    {
        "name": "get_history",
        "description": (
            "Read recorded state history for up to 4 entities and get a summary: time in "
            "each state, how long stretches of each state last, recent changes, and (for "
            "exactly 2 entities) how long each combination of their states overlapped. For "
            "on/off sensors it lists dropouts: brief off gaps between on periods, i.e. likely "
            "false vacancies, and whether the other sensor was on during each. Use it to judge "
            "whether a sensor is a reliable signal. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
                "hours": {"type": "integer", "description": "Look-back window, 1-168. Default 24."},
                "max_dropout_min": {
                    "type": "number",
                    "description": (
                        "For on/off sensors, the longest off gap between on periods to treat as a "
                        "dropout rather than a real departure. Default 15. Keep it well ABOVE "
                        "trigger_delay_min (2-3x), or you filter out the very gaps that fire the "
                        "automation."
                    ),
                },
                "trigger_delay_min": {
                    "type": "number",
                    "description": (
                        "The automation's `for:` delay in minutes (default 5). Dropouts at least "
                        "this long are counted in `long_enough_to_trigger`."
                    ),
                },
            },
            "required": ["entity_ids"],
        },
    },
]


async def dispatch(block, session: dict, confirmed: bool) -> str:
    name = block.name
    inp = block.input

    if name == "get_entity_details":
        try:
            entity = await bridge.get_entity(inp["entity_id"])
            return json.dumps(entity)
        except Exception as e:
            return f"Error fetching entity: {e}"

    if name in ("propose_automation", "propose_script"):
        return await _propose(name.removeprefix("propose_"), inp, session)

    if name == "list_existing":
        try:
            automations, scripts = await asyncio.gather(bridge.list_automations(), bridge.list_scripts())
        except Exception as e:
            return f"Error listing automations and scripts: {e}"
        return json.dumps({
            "automations": [{"id": a["id"], "name": a.get("alias") or a["id"]} for a in automations],
            "scripts": [{"id": s["id"], "name": s.get("alias") or s["id"]} for s in scripts],
        })

    if name == "read_existing":
        try:
            config = await _fetch_config(inp["kind"], inp["id"])
        except Exception as e:
            return f"Could not read {inp['kind']} '{inp['id']}': {e}"
        return yaml.safe_dump(config, sort_keys=False)

    if name == "list_versions":
        try:
            current = await versions.capture(inp["kind"], inp["id"])
        except Exception as e:
            return f"Could not check {inp['kind']} '{inp['id']}' in Home Assistant: {e}"
        saved = versions.list_versions(inp["kind"], inp["id"])
        return json.dumps({
            "exists_now": current is not None,
            "versions": [
                {"version_id": v["id"], "saved_at": v["created_at"], "source": v["source"],
                 "name": v["name"], "lines_added": v["added"], "lines_removed": v["removed"]}
                for v in saved
            ],
        })

    if name == "read_version":
        version = versions.get(inp["version_id"])
        if version is None:
            return f"There is no version {inp['version_id']}. Call list_versions to get valid ids."
        return versions.to_yaml(version["config"])

    if name == "resolve_ids":
        resolved = {}
        for opaque_id in inp["ids"]:
            try:
                resolved[opaque_id] = await bridge.resolve_id(opaque_id)
            except Exception:
                resolved[opaque_id] = "not found in the entity or device registry"
        return json.dumps(resolved)

    if name == "get_history":
        entity_ids = inp["entity_ids"][:4]
        hours = max(1, min(int(inp.get("hours") or 24), 168))
        try:
            raw = await bridge.get_history(entity_ids, hours)
        except Exception as e:
            return f"Error fetching history: {e}"
        trigger_delay = float(inp.get("trigger_delay_min", 5))
        max_dropout = float(inp.get("max_dropout_min", 15))
        return json.dumps({
            "window_hours": hours,
            **summarize(raw, max_dropout_min=max_dropout, trigger_delay_min=trigger_delay),
        })

    if name == "create_automation":
        log.info("create_automation: called — confirmed=%s input=%s", confirmed, inp)
        if not confirmed:
            log.warning("create_automation: rejected — not confirmed")
            return "Cannot write automation: user has not confirmed yet."
        pending = session.get("pending_automation")
        if not pending:
            log.warning("create_automation: no pending automation in session")
            return "No pending automation found in this session."
        if pending.get("kind", "automation") != "automation":
            return f"Tool kind mismatch: pending entry is a {pending['kind']}; call create_{pending['kind']} instead."
        if pending["id"] != inp.get("automation_id"):
            log.warning(
                "create_automation: ID mismatch — pending=%s claude_sent=%s",
                pending["id"], inp.get("automation_id"),
            )
            return f"Automation ID mismatch. Expected {pending['id']}."
        log.info("create_automation: writing id=%s name=%r", pending["id"], pending["name"])
        try:
            await versions.deploy("automation", pending["id"], pending["yaml"])
            session["pending_automation"] = None
            log.info("create_automation: success")
            return f"Automation '{pending['name']}' successfully written to Home Assistant."
        except Exception as e:
            log.error("create_automation: bridge error: %s", e)
            return f"Error writing automation to HA: {e}"

    if name == "create_script":
        log.info("create_script: called — confirmed=%s input=%s", confirmed, inp)
        if not confirmed:
            return "Cannot write script: user has not confirmed yet."
        pending = session.get("pending_automation")
        if not pending:
            return "No pending script found in this session."
        if pending.get("kind") != "script":
            return f"Tool kind mismatch: pending entry is a {pending.get('kind', 'automation')}; call create_{pending.get('kind', 'automation')} instead."
        if pending["id"] != inp.get("automation_id"):
            return f"Script ID mismatch. Expected {pending['id']}."
        log.info("create_script: writing id=%s name=%r", pending["id"], pending["name"])
        try:
            await versions.deploy("script", pending["id"], pending["yaml"])
            session["pending_automation"] = None
            return f"Script '{pending['name']}' successfully written to Home Assistant."
        except Exception as e:
            log.error("create_script: bridge error: %s", e)
            return f"Error writing script to HA: {e}"

    return f"Unknown tool: {name}"


async def _fetch_config(kind: str, entry_id: str) -> dict:
    if kind == "automation":
        return await bridge.get_automation_config(entry_id)
    if kind == "script":
        return await bridge.get_script_config(entry_id)
    raise ValueError("kind must be 'automation' or 'script'")


async def _propose(kind: str, inp: dict, session: dict) -> str:
    """Stage a proposal in the session. Nothing is written until the user confirms."""
    # Only an explicit existing_id targets an existing entry. Never infer it from the
    # session: a request for something new mid-edit would silently overwrite the old one.
    existing_id = inp.get("existing_id")
    if existing_id:
        try:
            await _fetch_config(kind, existing_id)
        except Exception as e:
            return (f"Could not find existing {kind} '{existing_id}' ({e}). "
                    f"Call list_existing to get valid ids. Nothing was proposed.")
        entry_id, is_existing = existing_id, True
    else:
        entry_id, is_existing = str(uuid.uuid4())[:8], False

    session["pending_automation"] = {
        "id": entry_id,
        "name": inp["name"],
        "description": inp["description"],
        "yaml": inp["yaml"],
        "kind": kind,
        "is_existing": is_existing,
    }
    log.info("propose_%s: stored id=%s name=%r is_existing=%s", kind, entry_id, inp["name"], is_existing)
    action = f"update the existing {kind}" if is_existing else f"create a new {kind}"
    return (
        f"{kind.capitalize()} proposed (id={entry_id}); confirming will {action}. "
        "The user now sees a preview with Confirm/Cancel. "
        "Nothing has been written yet. Tell them to confirm if it looks correct."
    )
