"""Claude tool definitions and dispatch logic for HA automation."""
from __future__ import annotations

import asyncio
import json
import logging
import uuid

import httpx
import yaml

from . import admin_only
from . import bridge_client as bridge
from . import connections
from . import devices
from . import edits
from . import house_map
from . import logs
from . import organize
from . import repairs
from . import scenes
from . import setup_forms
from . import simulator
from . import versions
from .checks import find_mistakes, in_short, missing, missing_actions, rejections, templates, try_templates, what_would_fail
from .diagnose import build_report, find_references, summarize_action_calls, summarize_activity
from .history import summarize

log = logging.getLogger(__name__)

# Logs of Home Assistant OS, by the name the model uses
_SUPERVISOR_LOGS = {"home_assistant_full": "core", "supervisor": "supervisor", "host": "host"}

_EDITS = {
    "type": "array",
    "minItems": 1,
    "description": (
        "What to change in the entry with this `existing_id`. This app puts it into a copy of the complete YAML, "
        "and all other lines stay as they are."
    ),
    "items": {
        "type": "object",
        "properties": {
            "old": {
                "type": "string",
                "description": (
                    "The complete lines to replace, copied exactly with their indentation from read_existing, "
                    "diagnose or the open draft. Take enough lines that they appear only once."
                ),
            },
            "new": {"type": "string", "description": "The lines to put there, with the same indentation. Empty removes them."},
        },
        "required": ["old", "new"],
    },
}

TOOLS = [
    devices.TOOL,
    organize.TOOL,
    house_map.TOOL,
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
        "name": "find_entities",
        "description": (
            "Search every entity in the home by name, id, area, device, maker or model, with its "
            "current state. The word unassigned finds what is in no room. The "
            "entity list you were given has no sensors or settings of devices: use this to find them (motion, "
            "occupancy, temperature, doors, batteries...) before you use one in YAML or answer "
            "a question about one. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Words that must all match, e.g. 'hallway motion'. Leave out for everything in the domain.",
                },
                "domain": {"type": "string", "description": "e.g. binary_sensor or sensor"},
            },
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
        "name": "propose_scene",
        "description": (
            "Propose a Home Assistant scene to the user. Surfaces a YAML preview with "
            "Confirm/Cancel buttons in the UI. Do NOT call create_scene — wait for the user to "
            "confirm. A scene is a set of device states that are applied together; it has no "
            "triggers, actions, waits or conditions. Saving one changes no device. Required keys: "
            "'name', and 'entities', which maps each entity id to a state in quotes or to a mapping "
            "with 'state' and the attributes to set, e.g. {state: \"on\", brightness: 128, "
            "color_temp_kelvin: 2700}. brightness is 0-255. Optional: 'icon'. It can set lights, "
            "switches, covers, climate, fans, media players, locks and helpers, but it can't run a "
            "script or press a button: use a script for that."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "description": "Short human-readable name for the scene"},
                "description": {"type": "string", "description": "Plain English explanation of what the scene sets"},
                "yaml": {"type": "string", "description": "Complete Home Assistant scene YAML, ready to be written"},
                "existing_id": {
                    "type": "string",
                    "description": (
                        "Set this to edit an existing scene instead of creating a new one. "
                        "Use the id from list_existing, and read_existing it first."
                    ),
                },
            },
            "required": ["name", "description", "yaml"],
        },
    },
    {
        "name": "create_scene",
        "description": (
            "Write a confirmed scene to Home Assistant. Only call this after the user "
            "has explicitly confirmed the proposed scene. The backend enforces this — "
            "the call will fail if the user has not confirmed. It doesn't turn the scene on."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "automation_id": {
                    "type": "string",
                    "description": "The id returned when propose_scene was called (or the existing scene id if editing)",
                }
            },
            "required": ["automation_id"],
        },
    },
    {
        "name": "list_existing",
        "description": (
            "List every automation, script and scene in Home Assistant that can be read and "
            "edited, with the id and name of each. Scenes that belong to a device's own app, such "
            "as Hue, are left out. Read-only."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "read_existing",
        "description": (
            "Read the full current YAML of an existing automation, script or scene. Read-only. "
            "Use it before proposing an edit to an existing entry."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(versions.KINDS)},
                "id": {"type": "string", "description": "The id from list_existing, or its entity id"},
            },
            "required": ["kind", "id"],
        },
    },
    {
        "name": "list_versions",
        "description": (
            "List the saved versions of an existing automation, script or scene, newest first: when "
            "each was saved, where the change came from (this app, a restore, or an edit in "
            "Home Assistant) and how many lines changed. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": list(versions.KINDS)},
                "id": {"type": "string", "description": "The id from list_existing"},
            },
            "required": ["kind", "id"],
        },
    },
    {
        "name": "read_version",
        "description": (
            "Read the full YAML of one saved version. Read-only. To put it back, pass that "
            "YAML to the matching propose_ tool with existing_id set, so the user "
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
        "name": "test_automation",
        "description": (
            "Play made-up scenarios against an automation or script in a simulated home that runs "
            "Home Assistant's real engine. Waits are skipped and no real device is touched. The "
            "home starts with the real devices' current states. Tests the pending draft unless "
            "you pass `yaml` or `existing_id`. The user sees the results as cards."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "What is being tested, e.g. 'Current automation' or 'With fix 1'"},
                "yaml": {"type": "string", "description": "YAML to test instead of the pending draft"},
                "existing_id": {"type": "string", "description": "Test this existing entry as it is now, or with `edits`"},
                "edits": _EDITS,
                "kind": {"type": "string", "enum": ["automation", "script"], "description": "For yaml or existing_id. Default automation."},
                "scenarios": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": simulator.MAX_SCENARIOS,
                    "items": {
                        "type": "object",
                        "properties": {
                            "name": {"type": "string", "description": "Plain words, e.g. 'Leaves the desk for 3 minutes'"},
                            "start": {"type": "string", "description": "Local date and time the scenario starts, e.g. 2026-12-22T21:55:00. Needed for time and sun triggers. Default now."},
                            "states": {
                                "type": "object",
                                "description": "Starting states that matter here, {entity_id: state}. Set every one the triggers and conditions read.",
                                "additionalProperties": {"type": "string"},
                            },
                            "steps": {
                                "type": "array",
                                "description": "Played in order. Each waits first, then sets states. End with a wait long enough for the automation to finish.",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "wait_seconds": {"type": "number"},
                                        "set": {"type": "object", "additionalProperties": {"type": "string"}},
                                    },
                                },
                            },
                            "expect": {
                                "type": "array",
                                "description": "Every action that should happen; [] means none should. Write what the user wants, not what the YAML does.",
                                "items": {
                                    "type": "object",
                                    "properties": {
                                        "action": {"type": "string", "description": "e.g. light.turn_off"},
                                        "entity_id": {"type": "string"},
                                    },
                                    "required": ["action"],
                                },
                            },
                        },
                        "required": ["name", "steps", "expect"],
                    },
                },
            },
            "required": ["title", "scenarios"],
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
    {
        "name": "diagnose",
        "description": (
            "Start here when an automation or script misbehaves. Returns its YAML, whether it is "
            "enabled, the current state of every entity it uses (flagging ones that don't exist), "
            "and its last few runs from Home Assistant's traces: what triggered each, which "
            "conditions passed or failed with the actual values, which actions ran, and any "
            "error. It also names actions that don't exist, with the ones there are, and why Home "
            "Assistant can't load it. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["automation", "script"]},
                "id": {"type": "string", "description": "The id from list_existing, or its entity id"},
            },
            "required": ["kind", "id"],
        },
    },
    {
        "name": "get_activity",
        "description": (
            "List recent state changes of up to 4 entities with what caused each one: which "
            "automation or script, a person, or the device itself. Use it when the user describes "
            "a symptom on a device ('the light turned off by itself') to find the automation "
            "responsible. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_ids": {"type": "array", "items": {"type": "string"}, "maxItems": 4},
                "hours": {"type": "integer", "description": "Look-back window, 1-168. Default 24."},
            },
            "required": ["entity_ids"],
        },
    },
    {
        "name": "get_action_history",
        "description": (
            "List the actions Home Assistant was asked to do, such as light.turn_off, with the data sent "
            "and what asked for it, also when nothing changed. Use it to tell apart an automation that never "
            "asked from a device that didn't listen: a call here without a change in get_activity means the "
            "device ignored it. Also shows which data a call had, or what a notification said. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "entity_id": {
                    "type": "string",
                    "description": "Only calls that may reach this device, also through a group, scene or area",
                },
                "action": {"type": "string", "description": "Only this action or domain, e.g. light.turn_on or notify"},
                "hours": {"type": "number", "description": "Look-back window, up to 72. Default 24."},
            },
        },
    },
    {
        "name": "try_template",
        "description": (
            "See what a template gives on the home's current states, or why it fails. Changes nothing. Do "
            "this for every template before you put it in YAML, also with the values that matter: a "
            "sensor can be 'unavailable'. Pass what exists only during a run, such as `trigger`, as variables."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "template": {"type": "string", "description": "e.g. {{ states('sensor.desk_lux') | float(0) < 50 }}"},
                "variables": {
                    "type": "object",
                    "description": "Made-up values by name, e.g. {\"trigger\": {\"to_state\": {\"state\": \"on\"}}}",
                },
            },
            "required": ["template"],
        },
    },
    {
        "name": "propose_solutions",
        "description": (
            "Show the user the best 2 or 3 ways to fix a problem, as cards they can pick from. "
            "Use it after diagnosing, instead of propose_automation. Put your recommendation "
            "first. The solutions must differ in approach, not just in a number. Nothing is "
            "written: a picked solution opens as a draft the user still has to confirm."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "problem": {
                    "type": "string",
                    "description": "The cause you found and the evidence for it, in one or two plain sentences",
                },
                "solutions": {
                    "type": "array",
                    "minItems": 2,
                    "maxItems": 3,
                    "items": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string", "description": "What it does, in a few words"},
                            "description": {
                                "type": "string",
                                "description": "What changes and why that fixes the problem, in plain English",
                            },
                            "tradeoff": {"type": "string", "description": "The downside or risk, in one sentence"},
                            "kind": {"type": "string", "enum": ["automation", "script"]},
                            "yaml": {
                                "type": "string",
                                "description": (
                                    "The complete YAML of something new, or if most of an existing entry changes. "
                                    "Otherwise give `edits`. Leave out both if the fix is not a YAML change, e.g. "
                                    "moving a sensor."
                                ),
                            },
                            "edits": _EDITS,
                            "existing_id": {
                                "type": "string",
                                "description": "The id of the entry it changes. Leave out to create a new one.",
                            },
                        },
                        "required": ["title", "description", "tradeoff"],
                    },
                },
                "together": {
                    "type": "object",
                    "description": (
                        "Offers doing several of the solutions, as one more option. Give it when they don't get in "
                        "each other's way and the user gains from doing them all, e.g. one repairs a device and one "
                        "tidies the automation. Leave it out when they are alternatives for the same thing."
                    ),
                    "properties": {
                        "numbers": {
                            "type": "array", "items": {"type": "integer"}, "minItems": 2, "maxItems": 3,
                            "description": "Which solutions, 1 for the first",
                        },
                        "description": {"type": "string", "description": "What doing them together gives, in one sentence"},
                    },
                    "required": ["numbers", "description"],
                },
            },
            "required": ["problem", "solutions"],
        },
    },
    {
        "name": "choose_solution",
        "description": (
            "Open one of the solutions you last proposed as a draft, when the user picks it in "
            "words ('the second one'). They still have to confirm the draft."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"number": {"type": "integer", "description": "1 for the first solution"}},
            "required": ["number"],
        },
    },
    {
        "name": "check_connections",
        "description": (
            "Start here when a device, integration or hub is offline, unavailable or won't connect. "
            "Without a query it lists every integration that isn't running, needs a new sign-in or "
            "has offline devices, plus devices Home Assistant discovered but that aren't set up, its "
            "open repairs, and the installed apps (add-ons) with their state. With a query it shows the matching integrations, healthy or not. "
            "Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Words that must all match an integration or one of its devices, e.g. 'hue'",
                },
            },
        },
    },
    {
        "name": "read_logs",
        "description": (
            "Read recent log messages, newest problems first, with secrets removed. Use it to find "
            "out why an integration fails or something reports an error. Read-only."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "source": {
                    "type": "string",
                    "enum": ["home_assistant", "app", *_SUPERVISOR_LOGS, "alfred"],
                    "description": (
                        "home_assistant: its warnings and errors since it last started, from every "
                        "integration; start here. app: an app (add-on) such as Zigbee2MQTT or Mosquitto, "
                        "named by `app`. home_assistant_full: everything Home Assistant logged lately. "
                        "supervisor: installing, updating and starting apps. host: the operating system, "
                        "such as USB sticks, disks and network. alfred: this app's own log."
                    ),
                },
                "app": {"type": "string", "description": "For source app: its slug from check_connections"},
                "query": {
                    "type": "string",
                    "description": "Words that must all be in the message or logger name, e.g. 'zha' or 'timeout'",
                },
            },
            "required": ["source"],
        },
    },
    repairs.TOOL,
    setup_forms.TOOL,
]

HAND_OFF = {
    "name": "hand_off",
    "description": (
        "Bring in the specialist to create, change or test an automation, script or scene, to find "
        "out why something went wrong, or for a device or integration that isn't connected. The specialist sees this conversation and finishes the "
        "reply, so call this last and on its own."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "brief": {
                "type": "string",
                "description": (
                    "What the user wants, the ids of the automations, scripts, scenes and devices "
                    "involved, and anything you already found out"
                ),
            }
        },
        "required": ["brief"],
    },
}

GET_HELP = {
    "name": "get_help",
    "description": (
        "Bring in a stronger model that costs several times as much. It sees this conversation and finishes "
        "the reply, so call this last and on its own. Only for what you tried and couldn't solve: you "
        "diagnosed the problem and the evidence still doesn't show the cause, your fix failed its test "
        "twice, or the user says that a fix from this conversation didn't work. Never for ordinary building, "
        "or for something only the user can answer or do."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "brief": {
                "type": "string",
                "description": "What you checked, what you ruled out, and where you are stuck",
            }
        },
        "required": ["brief"],
    },
}

# The chat model can look things up, control devices and finish what the user confirmed.
# Everything that drafts or diagnoses is left to the expert, and so is any tool added later
# that isn't listed here.
_CHAT_TOOL_NAMES = {
    "control_device", "organize_home", "get_entity_details", "find_entities", "read_home_map", "list_existing",
    "read_existing", "get_history", "choose_solution", "create_automation", "create_script",
    "create_scene",
}
CHAT_TOOLS = [t for t in TOOLS if t["name"] in _CHAT_TOOL_NAMES] + [HAND_OFF]
EXPERT_TOOLS = TOOLS + [GET_HELP]
HARD_TOOLS = TOOLS
# For people who aren't admins. Leave out whatever shows YAML: it can hold alarm codes.
_MEMBER_TOOL_NAMES = {"control_device", "get_entity_details", "find_entities", "get_history", "get_activity"}
MEMBER_TOOLS = [t for t in TOOLS if t["name"] in _MEMBER_TOOL_NAMES]

_REQUIRED = {t["name"]: t["input_schema"].get("required", []) for t in TOOLS}

MAX_ACTION_HOURS = 72  # a busy home does thousands of actions a day
MAX_FOUND = 40  # keeps one lookup cheap in a home with hundreds of sensors

# Tools that change the draft in the side panel, so the frontend needs the new one.
DRAFT_TOOLS = {"propose_automation", "propose_script", "propose_scene", "choose_solution"}
CREATE_TOOLS = {"create_automation", "create_script", "create_scene"}
CHANGES_HOME = CREATE_TOOLS | {"control_device", "organize_home"}  # once begun, Stop waits for these. It cancels all others


# What these return can hold sentences written by a stranger, to make the model do something. Once
# it has read one, every device change waits for the user's yes, and later replies don't get the text.
OUTSIDE_TEXT_TOOLS = {"check_connections", "read_logs", "get_action_history"}
OUTSIDE_TEXT_GONE = ("You read this result when you answered, and what you said about it stands. "
                     "It is no longer shown; call the tool again if you need it.")
# Every new message pays for the last reply again, so a longer result is left out once its reply has ended
MAX_OLD_RESULT = 2000  # characters


async def dispatch(block, session: dict, confirmed: bool, *, is_admin: bool, read_outside_text: bool = False) -> str:
    """Run a tool. `read_outside_text`: the model has read a log in this reply, see OUTSIDE_TEXT_TOOLS."""
    name = block.name
    inp = block.input
    if missing := [field for field in _REQUIRED.get(name, []) if field not in inp]:
        return f"Nothing was done: {', '.join(f'`{m}`' for m in missing)} is missing. Call {name} again with all it needs."

    # Assist opens on a locked phone, so it tells an admin no more than it would tell a member
    sees_all = is_admin and not session.get("spoken")

    if not sees_all and name in ("get_entity_details", "get_history", "get_activity"):
        try:
            known = {e["entity_id"] for e in admin_only.visible(*await bridge.get_entities())}
        except Exception as e:
            return f"Error looking up entities: {e}"
        if not {*(inp.get("entity_ids") or []), inp.get("entity_id")} <= known | {None}:
            return "That doesn't exist, or only an admin of this app may see it. Tell the user so."

    if name == "get_entity_details":
        try:
            entity = await bridge.get_entity(inp["entity_id"])
            return json.dumps(entity)
        except Exception as e:
            return f"Error fetching entity: {e}"

    if name == "find_entities":
        try:
            if sees_all:
                entities, _ = await bridge.get_entities(domains=inp.get("domain"))
            else:
                entities = [e for e in admin_only.visible(*await bridge.get_entities())
                            if not inp.get("domain") or e["entity_id"].startswith(f"{inp['domain']}.")]
        except Exception as e:
            return f"Error searching entities: {e}"
        return json.dumps(_find_entities(entities, inp.get("query") or ""))

    if name == "control_device":
        return await devices.control(inp, session, is_admin=is_admin, always_confirm=read_outside_text)

    if name == "organize_home":
        return await devices.organize_home(inp, session, is_admin=is_admin, always_confirm=read_outside_text)

    if name == "read_home_map":
        plan, _ = house_map.load()
        if plan is None:
            return "There is no map of this home yet. An admin can add one on the Home screen, under Map."
        try:
            entities, _ = await bridge.get_entities()
        except Exception as e:
            return f"Error reading the devices: {e}"
        return house_map.in_words(plan, entities)

    if name in ("propose_automation", "propose_script", "propose_scene"):
        return await _propose(name.removeprefix("propose_"), inp, session)

    if name == "list_existing":
        try:
            automations, scripts, saved_scenes = await asyncio.gather(
                bridge.list_automations(), bridge.list_scripts(), bridge.list_scenes()
            )
        except Exception as e:
            return f"Error listing automations, scripts and scenes: {e}"
        return json.dumps({
            group: [{"id": e["id"], "name": e.get("alias") or e["id"]} for e in entries]
            for group, entries in (("automations", automations), ("scripts", scripts), ("scenes", saved_scenes))
        })

    if name == "read_existing":
        try:
            config = await versions.read_config(inp["kind"], await _config_id(inp["kind"], inp["id"]))
        except Exception as e:
            return f"Could not read {inp['kind']} '{inp['id']}': {e}"
        return versions.to_yaml(config)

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
        return json.dumps({i: await _resolve(i) for i in inp["ids"]})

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

    if name == "diagnose":
        return await _diagnose(inp["kind"], inp["id"])

    if name == "get_activity":
        hours = max(1, min(int(inp.get("hours") or 24), 168))
        try:
            entries = await bridge.get_logbook(inp["entity_ids"][:4], hours)
        except Exception as e:
            return f"Error fetching activity: {e}"
        if not sees_all:  # what set it off could be someone coming home, or a camera
            entries = [{k: v for k, v in e.items() if not k.startswith("context_")} for e in entries]
        return json.dumps({"window_hours": hours, **summarize_activity(entries)})

    if name == "get_action_history":
        hours = max(0.1, min(float(inp.get("hours") or 24), MAX_ACTION_HOURS))
        try:
            calls, (entities, _) = await asyncio.gather(bridge.get_action_calls(hours), bridge.get_entities())
        except httpx.HTTPError as e:
            return f"Error reading the action history: {_reason(e)}"
        found = await asyncio.to_thread(
            summarize_action_calls, calls, entities, inp.get("entity_id") or "", inp.get("action") or "")
        return json.dumps({"note": logs.NOTE, "window_hours": hours, **found})

    if name == "try_template":
        try:
            [answer] = await bridge.render_templates([inp["template"]], inp.get("variables"))
        except httpx.HTTPError as e:
            return f"Error trying the template: {_reason(e)}"
        return json.dumps({k: [in_short(w) for w in v] if k == "warnings" else in_short(v) for k, v in answer.items()})

    if name == "check_connections":
        try:
            raw, (entities, _) = await asyncio.gather(bridge.get_connections(), bridge.get_entities())
        except httpx.HTTPError as e:
            return f"Error reading the integrations: {_reason(e)}"
        try:
            apps = await bridge.get_apps()
        except httpx.HTTPError as e:
            log.warning("check_connections: could not list the apps: %s", _reason(e))
            apps = None
        return json.dumps(await asyncio.to_thread(connections.summarize, raw, entities, inp.get("query") or "", apps))

    if name == "repair_connection":
        return await devices.hold_repair(inp, session)

    if name == "open_setup_form":
        return await setup_forms.open_form(inp, session)

    if name == "read_logs":
        return await _read_logs(inp["source"], inp.get("app") or "", inp.get("query") or "")

    if name == "test_automation":
        return await _test_automation(inp, session)

    if name == "propose_solutions":
        return await _propose_solutions(inp, session)

    if name == "choose_solution":
        if confirmed:  # opening it again would drop the user's edits, and make them confirm twice
            pending = session["pending_automation"]
            return (f"The user already confirmed the open draft (id={pending['id']}). "
                    f"Call create_{pending.get('kind', 'automation')} with that id.")
        try:
            pending = choose_solution(session, inp["number"])
        except ValueError as e:
            return f"{e} The specialist takes it from here: call hand_off if you have it."
        return (
            f"Opened as a draft (id={pending['id']}). The user now sees a preview with "
            "Confirm/Cancel. Nothing has been written yet."
        )

    if name in ("create_automation", "create_script", "create_scene"):
        return await _create(name.removeprefix("create_"), inp, session, confirmed)

    return f"Unknown tool: {name}"


def _reason(e: Exception) -> str:
    return (e.response.text.strip() if isinstance(e, httpx.HTTPStatusError) else "") or str(e) or type(e).__name__


async def _read_logs(source: str, app: str, query: str) -> str:
    try:
        if source == "home_assistant":
            return json.dumps(await asyncio.to_thread(logs.summarize_errors, await bridge.get_errors(), query))
        if source == "alfred":
            lines = logs.own_lines()
        elif source == "app":
            lines = (await bridge.get_log(f"app:{app}")).splitlines()
        elif source in _SUPERVISOR_LOGS:
            lines = (await bridge.get_log(_SUPERVISOR_LOGS[source])).splitlines()
        else:
            return f"There is no log called {source}."
    except httpx.HTTPError as e:
        return f"Error reading the log: {_reason(e)}"
    return json.dumps(await asyncio.to_thread(logs.summarize_lines, lines, query))


async def _create(kind: str, inp: dict, session: dict, confirmed: bool) -> str:
    """Write the pending draft to Home Assistant, if the user confirmed exactly that one."""
    log.info("create_%s: called — confirmed=%s input=%s", kind, confirmed, inp)
    if not confirmed:
        return f"Cannot write {kind}: user has not confirmed yet."
    pending = session.get("pending_automation")
    if not pending:
        return f"No pending {kind} found in this session."
    pending_kind = pending.get("kind", "automation")
    if pending_kind != kind:
        return f"Tool kind mismatch: pending entry is a {pending_kind}; call create_{pending_kind} instead."
    if pending["id"] != inp.get("automation_id"):
        log.warning("create_%s: ID mismatch — pending=%s claude_sent=%s",
                    kind, pending["id"], inp.get("automation_id"))
        return f"{kind.capitalize()} ID mismatch. Expected {pending['id']}."

    warning = None
    try:
        if kind == "scene":
            # The user may have edited the YAML since it was proposed.
            config = yaml.safe_load(pending["yaml"])
            if errors := scenes.find_errors(config):
                return f"Nothing was written, the scene is not valid: {'; '.join(errors)}"
            warning = await scenes.risk_warning(config)
        log.info("create_%s: writing id=%s name=%r", kind, pending["id"], pending["name"])
        await versions.deploy(kind, pending["id"], pending["yaml"])
    except Exception as e:
        reason = e.response.text.strip() if isinstance(e, httpx.HTTPStatusError) else ""
        log.error("create_%s: %s %s", kind, e, reason)
        return f"Error writing {kind} to HA: {reason or e}"
    session["pending_automation"] = None
    done = f"{kind.capitalize()} '{pending['name']}' successfully written to Home Assistant."
    return f"{done} Tell the user: {warning}" if warning else done


def _find_entities(entities: list[dict], query: str) -> dict:
    words = query.lower().replace("_", " ").split()
    found = []
    for e in entities:
        attributes = e.get("attributes") or {}
        name, area = attributes.get("friendly_name") or "", e.get("area_name") or ""
        kind = attributes.get("device_class") or ""
        device = e.get("device_name") or ""
        text = " ".join((
            e["entity_id"], name, area or organize.NO_ROOM, kind, device, e.get("manufacturer") or "", e.get("model") or "",
        )).lower().replace("_", " ")
        if all(w in text for w in words):
            unit = attributes.get("unit_of_measurement")
            entry = {
                "entity_id": e["entity_id"], "name": name, "area": area,
                "state": f"{e['state']} {unit}" if unit else e["state"],
            }
            if device and device.lower() not in name.lower():
                entry["device"] = device
            if e.get("hidden"):
                entry["hidden"] = True
            found.append(entry)
    found.sort(key=lambda e: e["entity_id"])
    return {"entities": found[:MAX_FOUND], "more_not_shown": max(0, len(found) - MAX_FOUND)}


async def _config_id(kind: str, given: str) -> str:
    """The id an entry is saved under. The workshop and the list of the home name it by its entity id."""
    if not given.startswith(f"{kind}."):
        return given
    entities, _ = await bridge.get_entities(domains=kind)
    attributes = next((e.get("attributes") or {} for e in entities if e["entity_id"] == given), {})
    return str(attributes.get("id") or given.removeprefix(f"{kind}."))


async def _diagnose(kind: str, entry_id: str) -> str:
    try:
        entry_id = await _config_id(kind, entry_id)
        config = await versions.read_config(kind, entry_id)
        entities, _ = await bridge.get_entities()
    except Exception as e:
        return f"Could not read {kind} '{entry_id}': {e}. Call list_existing to get valid ids."

    _, opaque = find_references(config, set())
    resolved = {i: await _resolve(i) for i in sorted(opaque)}
    try:
        traces = await bridge.get_traces(kind, entry_id)
    except Exception as e:
        log.warning("diagnose: could not read traces for %s/%s: %s", kind, entry_id, e)
        traces = None
    report = build_report(kind, entry_id, config, entities, resolved, traces)
    mistakes, unknown = await asyncio.gather(find_mistakes(config), missing_actions(config))
    if mistakes:
        report["why_home_assistant_rejects_it"] = mistakes
    if unknown:
        report["actions_that_do_not_exist"] = unknown
    # As text of its own, because `edits` have to match its lines
    return (json.dumps(report, default=str, ensure_ascii=False)
            + f"\n\nIts YAML:\n{versions.to_yaml(config)}")


async def _test_automation(inp: dict, session: dict) -> str:
    """Simulate scenarios. Leaves the results in session["tests"] for the UI."""
    kind = inp.get("kind", "automation")
    try:
        if inp.get("edits"):
            config = yaml.safe_load(await _edited(kind, inp, session))
        elif inp.get("yaml"):
            config = yaml.safe_load(inp["yaml"])
        elif inp.get("existing_id"):
            config = await versions.read_config(kind, inp["existing_id"])
        elif pending := session.get("pending_automation"):
            config, kind = yaml.safe_load(pending["yaml"]), pending.get("kind", "automation")
        else:
            return "There is no draft to test. Pass yaml or existing_id."
        if not isinstance(config, dict):
            return "The YAML must be a mapping."
        if kind == "scene":
            return "A scene only sets states, so there is nothing to simulate."
        results = await simulator.run_with_live_home(config, inp["scenarios"], kind)
    except Exception as e:
        log.warning("test_automation: %s", e)
        return f"The scenarios could not be run: {e}"
    session["tests"] = {"title": inp["title"], "results": results}
    return json.dumps(results)


async def _resolve(opaque_id: str) -> dict | str:
    try:
        return await bridge.resolve_id(opaque_id)
    except Exception:
        return "not found in the entity or device registry"


async def _edited(kind: str, inp: dict, session: dict) -> str:
    """The complete YAML of an existing entry with `edits` made. Raises ValueError if they don't fit."""
    if inp.get("yaml") or not inp.get("existing_id"):
        raise ValueError("`edits` need the `existing_id` of what they change, and no `yaml` next to them.")
    pending = session.get("pending_automation") or {}
    if pending.get("is_existing") and (pending["kind"], pending["id"]) == (kind, inp["existing_id"]):
        current = pending["yaml"]  # with what the user changed in it
    else:
        current = versions.to_yaml(await versions.read_config(kind, inp["existing_id"]))
    try:
        return edits.apply(current, inp["edits"])
    except ValueError as e:
        raise ValueError(f"{e}\nThe YAML it has to fit:\n{current}") from e


async def _propose_solutions(inp: dict, session: dict) -> str:
    """Store the options for the UI. Bad ones are sent back so the user never sees a broken card."""
    # Copies, because the call goes back to Claude as it was written
    solutions = [dict(s) for s in inp["solutions"]]
    if not 2 <= len(solutions) <= 3:
        return "Propose 2 or 3 solutions. Nothing was shown to the user."
    for n, s in enumerate(solutions, 1):
        if not s.get("yaml") and not s.get("edits"):
            continue
        kind = s.get("kind", "automation")
        if s.get("existing_id"):
            try:
                s["existing_id"] = await _config_id(kind, s["existing_id"])
                await versions.read_config(kind, s["existing_id"])
            except Exception as e:
                return (f"Solution {n}: could not find existing {kind} '{s['existing_id']}' ({e}). "
                        "Call list_existing to get valid ids. Nothing was shown to the user.")
        try:
            if s.get("edits"):
                s["yaml"] = await _edited(kind, s, session)
            parsed = yaml.safe_load(s["yaml"])
        except yaml.YAMLError as e:
            return f"Solution {n} has invalid YAML: {e}. Nothing was shown to the user."
        except ValueError as e:
            return f"Nothing was shown to the user. In solution {n}, {e}"
        s.pop("edits", None)  # from here on it is a complete automation, like any other
        if not isinstance(parsed, dict):
            return f"Solution {n}: the YAML must be a mapping. Nothing was shown to the user."
        if problems := await what_would_fail(parsed):
            return (f"Solution {n} would not work: {' '.join(problems)} Correct it, or leave its YAML out if it "
                    "needs something the user has to do first. Nothing was shown to the user.")
    # A new id each time, so a click on an old card can't open a newer card's solution.
    session["solutions"] = {"id": str(uuid.uuid4())[:8], "problem": inp["problem"], "solutions": solutions}
    if together := _together(inp.get("together"), len(solutions)):
        session["solutions"]["together"] = together
    return (
        "The user now sees the problem and the solutions as options to pick from"
        f"{f', and option {len(solutions) + 1} for doing them together' if together else ''}, "
        "with a field for something else. Don't repeat them. "
        "Say in one sentence which you recommend and why, and ask which they want."
    )


def _together(together: dict | None, count: int) -> dict | None:
    """The option to do several solutions. A bad one is left out: that isn't worth writing every YAML again."""
    numbers = sorted({n for n in (together or {}).get("numbers", []) if 1 <= n <= count})
    return {"numbers": numbers, "description": together.get("description", "")} if len(numbers) > 1 else None


def choose_solution(session: dict, number: int) -> dict:
    """Stage one of the last proposed solutions as the pending draft, unconfirmed."""
    proposed = session.get("solutions") or {}
    solutions = proposed.get("solutions") or []
    if proposed.get("together") and number == len(solutions) + 1:
        numbers = " and ".join(map(str, proposed["together"]["numbers"]))
        raise ValueError(f"Option {number} is doing {numbers} together, which has no draft yet.")
    if not 1 <= number <= len(solutions):
        raise ValueError(f"There is no solution {number} to open.")
    chosen = solutions[number - 1]
    if not chosen.get("yaml"):
        raise ValueError("That solution is something to do by hand, so there is no draft to open.")
    return _stage(
        chosen.get("kind", "automation"), chosen.get("existing_id"),
        yaml.safe_load(chosen["yaml"]).get("alias") or chosen["title"],
        chosen["description"], chosen["yaml"], session,
    )


def _stage(kind: str, existing_id: str | None, name: str, description: str, yaml_text: str, session: dict) -> dict:
    session["pending_automation"] = {
        "id": existing_id or str(uuid.uuid4())[:8],
        "name": name,
        "description": description,
        "yaml": yaml_text,
        "kind": kind,
        "is_existing": bool(existing_id),
    }
    return session["pending_automation"]


async def _propose(kind: str, inp: dict, session: dict) -> str:
    """Stage a proposal in the session. Nothing is written until the user confirms."""
    # Only an explicit existing_id targets an existing entry. Never infer it from the
    # session: a request for something new mid-edit would silently overwrite the old one.
    existing_id = inp.get("existing_id")
    current = {}
    if existing_id:
        try:
            current = await versions.read_config(kind, existing_id)
        except Exception as e:
            return (f"Could not find existing {kind} '{existing_id}' ({e}). "
                    f"Call list_existing to get valid ids. Nothing was proposed.")

    try:
        config = yaml.safe_load(inp["yaml"])
    except yaml.YAMLError as e:
        return f"Invalid YAML: {e}. Nothing was proposed."
    warning, checked = None, ""
    if kind != "scene":
        if not isinstance(config, dict):
            return "The YAML must be a mapping. Nothing was proposed."
        # A template that was there before may fail for a reason the user didn't ask about
        rejected, tried, gone = await asyncio.gather(
            rejections(config), try_templates(config, known=templates(current)), missing(config))
        if problems := rejected + tried.problems:
            return (f"This would not work: {' '.join(problems)} Correct it and propose it again. "
                    "Nothing was proposed.")
        if gone:
            checked += f" Correct this, or tell the user what is still needed: {' '.join(gone)}"
        if tried.results:
            checked += f" Its templates on the current states: {json.dumps(tried.results)}. Check that this is what they should give."
        if tried.not_tried:
            checked += (" Not tried, as they need values from a run: "
                        f"{json.dumps(tried.not_tried)}. If you haven't tried them with try_template and variables, do it now.")
    else:
        if errors := scenes.find_errors(config):
            return f"{'; '.join(errors)}. Nothing was proposed."
        warning = await scenes.risk_warning(config)

    pending = _stage(kind, existing_id, inp["name"], inp["description"], inp["yaml"], session)
    pending["warning"] = warning
    entry_id, is_existing = pending["id"], pending["is_existing"]
    log.info("propose_%s: stored id=%s name=%r is_existing=%s", kind, entry_id, inp["name"], is_existing)
    action = f"update the existing {kind}" if is_existing else f"create a new {kind}"
    return (
        f"{kind.capitalize()} proposed (id={entry_id}); confirming will {action}. "
        "The user now sees a preview with Confirm/Cancel. "
        "Nothing has been written yet. Tell them to confirm if it looks correct."
        + (f" The preview also warns them: {warning}" if warning else "")
        + checked
    )
