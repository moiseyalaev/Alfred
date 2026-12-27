"""Direct device control: which calls are allowed, which need a yes first, and running them.

The gate lives here, not in the model. A call that could open up the home is only
stored in the session; it runs when the user presses Confirm or answers a plain "yes",
and then exactly the stored call runs, without the model in between.
"""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Any, Optional

import httpx

from . import admin_only
from . import bridge_client as bridge
from . import organize
from . import repairs
from .stopping import Stop

log = logging.getLogger(__name__)

_ON_OFF = {"turn_on", "turn_off", "toggle"}
_OPEN_CLOSE = {"open", "close", "stop", "toggle"}

# Everything not listed is refused. This matters: scene.apply, for one, can set the
# state of any entity named in its data.
ALLOWED_SERVICES: dict[str, set[str]] = {
    "light": _ON_OFF,
    "switch": _ON_OFF,
    "input_boolean": _ON_OFF,
    "fan": _ON_OFF | {"set_percentage", "increase_speed", "decrease_speed",
                      "set_preset_mode", "oscillate", "set_direction"},
    "climate": _ON_OFF | {"set_temperature", "set_hvac_mode", "set_preset_mode",
                          "set_fan_mode", "set_humidity", "set_swing_mode"},
    "humidifier": _ON_OFF | {"set_humidity", "set_mode"},
    "water_heater": {"turn_on", "turn_off", "set_temperature", "set_operation_mode"},
    "cover": {f"{verb}_cover" for verb in _OPEN_CLOSE - {"toggle"}}
             | {"toggle", "set_cover_position", "set_cover_tilt_position",
                "open_cover_tilt", "close_cover_tilt", "stop_cover_tilt"},
    "valve": {f"{verb}_valve" for verb in _OPEN_CLOSE - {"toggle"}} | {"toggle", "set_valve_position"},
    "media_player": _ON_OFF | {
        "media_play", "media_pause", "media_play_pause", "media_stop", "media_next_track",
        "media_previous_track", "volume_set", "volume_up", "volume_down", "volume_mute",
        "select_source", "select_sound_mode", "shuffle_set", "repeat_set", "play_media"},
    "vacuum": {"start", "pause", "stop", "return_to_base", "locate", "clean_spot", "set_fan_speed"},
    "lawn_mower": {"start_mowing", "pause", "dock"},
    "lock": {"lock", "unlock", "open"},
    "alarm_control_panel": {"alarm_arm_home", "alarm_arm_away", "alarm_arm_night",
                            "alarm_arm_vacation", "alarm_disarm"},
    "siren": _ON_OFF,
    "scene": {"turn_on"},
    "script": _ON_OFF,
    "automation": _ON_OFF | {"trigger"},
    "input_number": {"set_value", "increment", "decrement"},
    "input_select": {"select_option", "select_next", "select_previous"},
    "input_button": {"press"},
    "button": {"press"},
}

# Keys Home Assistant reads as a target. In `data` they would reach entities the gate never saw.
_TARGET_KEYS = {"entity_id", "device_id", "area_id", "floor_id", "label_id"}

_ALWAYS_CONFIRM = {"lock", "alarm_control_panel", "valve", "siren", "lawn_mower"}
_ENTRY_COVERS = {"garage", "door", "gate"}

# A garage opener is often just a relay that shows up as a switch or button, so go by its name.
_NAMED_DOMAINS = {"cover", "switch", "button", "input_button", "input_boolean"}
_RISKY_WORDS = {
    "garage", "garages", "gate", "gates", "door", "doors", "lock", "locks", "unlock", "alarm", "alarms",
    "siren", "sirens", "oven", "ovens", "stove", "stoves",
}
_LIGHT_WORDS = {"light", "lights", "lamp", "lamps"}

# Anything in a script or automation that might reach a risky device, or hide one:
# opaque device ids, templates' variables, nested scripts and scenes, blueprints.
_RISKY_CONFIG = re.compile(
    r"\b(lock|alarm_control_panel|cover|valve|siren|lawn_mower|script|scene|homeassistant|"
    r"shell_command|rest_command|python_script)\.|device_id|use_blueprint|garage|gate",
    re.IGNORECASE,
)

# What a script or automation may call without a yes. Everything else might reach a risky
# device in a way that can't be seen here, such as by starting an automation.
_ORDINARY_ACTIONS = {
    "light", "switch", "input_boolean", "fan", "climate", "humidifier", "water_heater", "media_player",
    "vacuum", "input_number", "input_select", "input_button", "button", "notify", "tts", "persistent_notification",
}

_EXPECTED_STATE = {"turn_on": "on", "turn_off": "off"}
_VERIFIED_DOMAINS = {"light", "switch", "input_boolean", "fan", "siren"}

# Their state says when they last ran, not what they did
_STATELESS_DOMAINS = {"scene", "script", "automation", "button", "input_button"}

PENDING_TTL_SECONDS = 120

_ADMINS_ONLY = "this person may not do that, only an admin of this app. Tell them so."

# An id becomes part of a URL to the bridge, so anything else must never get there
_ENTITY_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")

_YES = re.compile(
    r"(yes|yeah|yep|yup|sure|ok|okay|confirm|confirmed|do it|go ahead)"
    r"( (yes|please|sure|confirm|do it|go ahead|thanks|thank you))*"
)

TOOL = {
    "name": "control_device",
    "description": (
        "Change the state of devices right now by calling a Home Assistant service. Use it "
        "for immediate requests ('turn off the desk lamp', 'make it warmer'), not for anything "
        "scheduled or conditional, which needs an automation. All entity_ids in one call must "
        "share a domain; make several calls in the same turn for different domains. Ordinary "
        "devices change immediately. Locks, alarms, garage doors and similar are held until the "
        "user confirms; the result says which happened. The result includes each entity's state "
        "read back after the call.\nServices by domain: "
        + "; ".join(f"{d}: {', '.join(sorted(s))}" for d, s in ALLOWED_SERVICES.items())
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "entity_ids": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "description": "Exact entity ids from the entity list, all of one domain",
            },
            "service": {
                "type": "string",
                "description": "Service name without the domain, e.g. turn_on",
            },
            "data": {
                "type": "object",
                "description": (
                    "Service options, e.g. {\"brightness_pct\": 40}, {\"brightness_step_pct\": -20} "
                    "for a bit dimmer, {\"color_temp_kelvin\": 2700}, {\"temperature\": 21}, "
                    "{\"hvac_mode\": \"cool\"}, {\"volume_level\": 0.3}. Never a target."
                ),
            },
            "reply": {
                "type": "string",
                "description": (
                    "Your whole answer to the user for when this works, in one short plain "
                    "sentence, e.g. \"The desk lamp is off.\" It is shown only once the devices "
                    "confirm the change; otherwise you get the result and answer yourself. With "
                    "several calls, put it on the last one and cover them all. Leave it out if "
                    "anything else is left to do or say, or the answer depends on the result."
                ),
            },
        },
        "required": ["entity_ids", "service"],
    },
}


class NotAllowed(Exception):
    """Why a call can't run, worded for the person. `for_model` is what Claude hears instead."""

    def __init__(self, reason: str, for_model: str = "", admins_only: bool = False):
        super().__init__(reason)
        self.for_model = for_model or f"Nothing was changed: {reason}"
        self.admins_only = admins_only


async def _check(ids: Any, service: Any, data: Any, *, is_admin: bool) -> tuple[dict, bool]:
    """Turn a request into a call that `_run` takes, and say whether it needs a yes first.

    Every way to control a device goes through here. What an admin has to confirm, turning
    automations on or off, and whatever `admin_only` lists is refused for others.
    """
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and _ENTITY_ID.fullmatch(i) for i in ids):
        reason = "entity_ids must be a non-empty list of entity ids."
        raise NotAllowed(reason, f"Invalid call: {reason} Nothing was changed.")
    if not isinstance(service, str) or not isinstance(data, dict):
        reason = "service must be a string and data an object."
        raise NotAllowed(reason, f"Invalid call: {reason} Nothing was changed.")
    ids = list(dict.fromkeys(ids))

    domains = {i.split(".", 1)[0] for i in ids}
    if len(domains) > 1:
        raise NotAllowed("make one call per domain.")
    domain = domains.pop()
    if service not in ALLOWED_SERVICES.get(domain, set()):
        allowed = ", ".join(sorted(ALLOWED_SERVICES.get(domain, set()))) or "none"
        raise NotAllowed(f"{domain}.{service} is not allowed. Allowed for {domain}: {allowed}.")
    if bad := _TARGET_KEYS & data.keys():
        raise NotAllowed(f"put targets in entity_ids, not in data ({', '.join(sorted(bad))}).")

    if not is_admin:
        await _check_member(domain, ids, data)

    entities = []
    for entity_id in ids:
        try:
            entities.append(await bridge.get_entity(entity_id))
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                raise NotAllowed(f"{entity_id} does not exist.",
                                 f"Nothing was changed: {entity_id} does not exist. Use an id from the entity list.")
            raise NotAllowed(f"could not look up {entity_id}: {e}")
        except httpx.HTTPError as e:
            raise NotAllowed(f"could not reach the Home Assistant bridge: {e}")
    if offline := [_name(e) for e in entities if e.get("state") == "unavailable"]:
        reason = f"{', '.join(offline)} is unavailable in Home Assistant (offline or disconnected)."
        raise NotAllowed(reason, f"Nothing was changed: {reason} Tell the user.")

    call = {
        "domain": domain,
        "service": service,
        "entity_ids": ids,
        "names": [_name(e) for e in entities],
        "data": data,
        "text": _describe(service, entities, data),
    }
    needs_yes = await _needs_confirmation(domain, service, entities, data)
    if needs_yes and not is_admin:
        raise _admins_only()
    return call, needs_yes


def _admins_only() -> NotAllowed:
    return NotAllowed("Only an admin can do that.", f"Nothing was changed: {_ADMINS_ONLY}", admins_only=True)


async def _check_member(domain: str, ids: list[str], data: dict) -> None:
    """Refuse what only admins may do. Comes before any other look at the devices, because
    whether a hidden one exists, what it is called or whether it is offline is hidden too."""
    if domain == "automation":
        raise _admins_only()
    try:
        entities, registry_available = await bridge.get_entities()
    except httpx.HTTPError:
        raise _admins_only()  # can't tell
    if not set(ids) <= {e["entity_id"] for e in admin_only.visible(entities, registry_available)}:
        reason = "That doesn't exist, or only an admin of this app may see it."
        raise NotAllowed(reason, f"Nothing was changed: {reason} Tell the user so.", admins_only=True)
    try:
        steps = [
            (await bridge.get_script_config(i.split(".", 1)[1]))["sequence"] for i in ids
        ] if domain == "script" else None
    except (KeyError, httpx.HTTPError):
        raise _admins_only()  # can't tell
    if admin_only.is_refused(ids, data, {e["entity_id"]: e for e in entities}, registry_available, steps):
        raise _admins_only()


async def _is_refused_to_members(call: dict) -> bool:
    try:
        await _check(call["entity_ids"], call["service"], call["data"], is_admin=False)
    except NotAllowed:
        return True
    return False


async def control(inp: dict, session: dict, *, is_admin: bool, always_confirm: bool = False) -> str:
    """Handle a control_device tool call: run it, or hold it for the user's confirmation."""
    try:
        call, needs_yes = await _check(
            inp.get("entity_ids"), inp.get("service"), inp.get("data") or {}, is_admin=is_admin)
        if always_confirm and not is_admin:
            raise _admins_only()
        # Whoever holds the locked phone may be anyone, so they get what a member may do
        needs_yes = needs_yes or session.get("spoken", False) and await _is_refused_to_members(call)
    except NotAllowed as e:
        return e.for_model
    if always_confirm or needs_yes:
        return _hold(call, session)

    ok, message, states = await _run(call)
    _emit(session, {"device_action": {"text": call["text"] if ok else message, "ok": ok}})
    return json.dumps({"ok": ok, "confirmed": ok and _is_confirmed(call, states),
                       "result": message, "states": states})


async def press(ids: list[str], service: str, data: dict, *, is_admin: bool) -> tuple[Optional[dict], str]:
    """A person used a control on the home screen. The same rules as for Claude's calls.

    Returns the call if they have to confirm it first, else what happened. Raises NotAllowed.
    """
    call, needs_yes = await _check(ids, service, data, is_admin=is_admin)
    return (call, "") if needs_yes else (None, await run(call))


async def run(call: dict) -> str:
    """Do a call of any kind that needs no further yes. Returns what went wrong, or nothing."""
    ok, message = await _run_other(call) or (await _run(call))[:2]
    return "" if ok else message


async def _run_other(call: dict) -> Optional[tuple[bool, str]]:
    """Do a held call that doesn't switch a device. Returns None for one that does."""
    if "repair" in call:
        return await repairs.run(call)
    if "organize" in call:
        return (await organize.run(call))[:2]
    return None


# Assist also opens on a locked phone, so anyone could say yes there; see assist.py
CONFIRM_ON_HOME = "That needs your OK. Open Alfred's home screen and press Confirm within two minutes."


def _hold(call: dict, session: dict) -> str:
    """Keep a call until the user's next message, and ask them about it."""
    # One card covers every held call of this turn. The new id retires the older card.
    pending = session.get("pending_action") or {"calls": []}
    session["pending_action"] = {
        "id": uuid.uuid4().hex,
        "created_at": time.time(),
        "calls": pending["calls"] + [call],
    }
    _emit(session, {"pending_action": {
        "id": session["pending_action"]["id"],
        "actions": [c["text"] for c in session["pending_action"]["calls"]],
    }})
    if session.get("spoken"):
        return (f"NOT done yet, waiting for the user: {call['text']}. A spoken yes doesn't count here. "
                f"Tell them: {CONFIRM_ON_HOME}")
    return (f"NOT done yet, waiting for the user: {call['text']}. They see a Confirm button and "
            "can also just say yes. Ask them in one short sentence whether to go ahead.")


async def hold_repair(inp: dict, session: dict) -> str:
    """Handle a repair_connection tool call. The user always has to say yes first."""
    try:
        return _hold(await repairs.prepare(inp), session)
    except ValueError as e:
        return f"Nothing was changed: {e}."
    except httpx.HTTPError as e:
        return f"Nothing was changed: could not look it up in Home Assistant ({e})."


async def organize_home(inp: dict, session: dict, *, is_admin: bool, always_confirm: bool = False) -> str:
    """Handle an organize_home tool call: do it, or hold it for the user's confirmation."""
    if not is_admin or session.get("spoken"):  # neither has the tool
        return f"Nothing was changed: {_ADMINS_ONLY}"
    try:
        call, needs_yes = await organize.prepare(inp, is_risky_itself)
    except organize.CantOrganize as e:
        return f"Nothing was changed: {e}."
    except httpx.HTTPError as e:
        return f"Nothing was changed: could not read the rooms and devices from Home Assistant ({e})."
    if always_confirm or needs_yes:
        return _hold(call, session)
    ok, message, now = await organize.run(call)
    _emit(session, {"device_action": {"text": call["text"] if ok else message, "ok": ok}})
    return organize.result_for_model(call, ok, message, now)


def finished_reply(calls: list[dict], results: list[str]) -> Optional[str]:
    """The reply the model wrote in advance, if every call of its turn is confirmed.

    It saves asking the model again just to hear that the lamp is off. None means the
    model has to see the results: something failed, waits for a yes or can't be checked.
    """
    for call, result in zip(calls, results, strict=True):
        if call["name"] not in (TOOL["name"], organize.TOOL["name"]):
            return None
        try:
            if not json.loads(result)["confirmed"]:
                return None
        except ValueError:
            return None  # refused or held, which is explained in plain text
    reply = calls[-1]["input"].get("reply")
    return reply.strip() or None if isinstance(reply, str) else None


def _is_confirmed(call: dict, states: list[dict]) -> bool:
    """Whether the states read back show everything that was asked for."""
    if call["domain"] in _STATELESS_DOMAINS - {"automation"} or call["service"] == "trigger":
        return True  # there is nothing to read back
    expected = _EXPECTED_STATE.get(call["service"])
    if not expected and not call["data"] or len(states) != len(call["entity_ids"]):
        return False
    return all(
        expected in (None, s["state"]) and all(_shows(s, k, v) for k, v in call["data"].items())
        for s in states
    )


def _shows(state: dict, option: str, value: Any) -> bool:
    attributes = state["attributes"]
    if option == "hvac_mode":
        return state["state"] == value
    if option == "brightness_pct":
        brightness = attributes.get("brightness")
        return isinstance(value, (int, float)) and brightness is not None and abs(brightness - value * 2.55) <= 3
    return option in attributes and attributes[option] == value


def drain_events(session: dict) -> list[dict]:
    """Return and clear what the UI should be told about the last tool call."""
    return session.pop("device_events", [])


def _emit(session: dict, event: dict) -> None:
    session.setdefault("device_events", []).append(event)


async def answer_pending(session: dict, message: str, decision: Optional[dict], stop: Optional[Stop] = None) -> Optional[str]:
    """Settle a held action from the user's next message, and return the reply to show.

    Returns None when the message is not an answer to a held action, so the model should
    handle it. Whatever the message is, the held action is gone afterwards: a "yes" can only
    ever confirm what was asked immediately before it. Stop leaves out the calls that haven't begun.
    """
    pending = session.pop("pending_action", None)
    expired = not pending or time.time() - pending["created_at"] > PENDING_TTL_SECONDS

    if decision:
        if not decision["approve"]:
            return "Okay, I left it alone."
        if expired or pending["id"] != decision["id"]:
            return "That request has expired, so I didn't change anything. Ask me again if you still want it."
    else:
        said = re.sub(r"[^a-z ]", "", message.lower()).strip()
        if expired or not _YES.fullmatch(" ".join(said.split())):
            return None

    lines = []
    for call in pending["calls"]:
        if stop and stop.pressed:
            lines.append(f"{call['text']}: stopped before it began.")
            continue
        if other := await _run_other(call):
            lines.append(other[1])
            continue
        ok, text, states = await _run(call)
        if ok and states and call["domain"] not in _STATELESS_DOMAINS:
            text = " ".join(f"{s['name']} now reports {s['state']}." for s in states)
        lines.append(text)
    return "\n\n".join(lines)


async def _run(call: dict) -> tuple[bool, str, list[dict]]:
    """Call the service. Returns (ok, message, states read back)."""
    try:
        raw = await bridge.call_service(call["domain"], call["service"], call["entity_ids"], call["data"])
    except httpx.TimeoutException:
        return False, f"{call['text']}: Home Assistant didn't answer in time, so it may or may not have happened.", []
    except httpx.HTTPStatusError as e:
        log.warning("control: %s.%s failed: %s", call["domain"], call["service"], e.response.text)
        return False, f"{call['text']}: failed. {e.response.text.strip()}", []
    except httpx.HTTPError as e:
        return False, f"{call['text']}: could not reach the Home Assistant bridge ({e}).", []

    states = [{"entity_id": e["entity_id"], "name": _name(e), "state": e["state"],
               "attributes": e.get("attributes") or {}} for e in raw]
    expected = _EXPECTED_STATE.get(call["service"]) if call["domain"] in _VERIFIED_DOMAINS else None
    if expected and (wrong := [s for s in states if s["state"] != expected]):
        late = ", ".join(f"{s['name']} still reports {s['state']}" for s in wrong)
        return False, f"{call['text']}: sent, but {late}.", states
    return True, f"{call['text']}: done.", states


def _name(entity: dict) -> str:
    return (entity.get("attributes") or {}).get("friendly_name") or entity["entity_id"]


def _describe(service: str, entities: list[dict], data: dict) -> str:
    verb = service.removesuffix("_cover").removesuffix("_valve").replace("_", " ").capitalize()
    text = f"{verb}: {', '.join(_name(e) for e in entities)}"
    # An alarm or lock code must not end up on screen or be read aloud.
    options = [
        f"{k.removesuffix('_pct').replace('_', ' ')} {v}{'%' if k.endswith('_pct') else ''}"
        for k, v in data.items() if k != "code"
    ]
    return f"{text} ({', '.join(options)})" if options else text


async def _needs_confirmation(domain: str, service: str, entities: list[dict], data: dict) -> bool:
    if domain in ("script", "automation"):
        if service in ("turn_off",) or (domain == "automation" and service != "trigger"):
            return False  # stops or enables it, runs nothing now
        # Variables can steer a script at any device.
        return bool(data) or any([await _config_is_risky(domain, e) for e in entities])
    return any([await _entity_is_risky(e, set()) for e in entities])


async def risky_names(entity_ids: list[str]) -> list[str]:
    """Names of the entities that need the user's yes, including any that can't be looked up."""
    risky = []
    for entity_id in entity_ids:
        try:
            entity = await bridge.get_entity(entity_id)
        except httpx.HTTPStatusError as e:
            if e.response.status_code != 404:
                risky.append(entity_id)
                continue
            entity = {"entity_id": entity_id}  # not in the home, so go by its id
        except httpx.HTTPError:
            risky.append(entity_id)
            continue
        if await _entity_is_risky(entity, set()):
            risky.append(_name(entity))
    return risky


def is_risky_itself(entity: dict) -> bool:
    """Whether changing this needs a yes, leaving aside what it may be a group of."""
    entity_id = entity["entity_id"]
    domain = entity_id.split(".", 1)[0]
    if domain in _ALWAYS_CONFIRM:
        return True
    if domain == "cover" and (entity.get("attributes") or {}).get("device_class") in _ENTRY_COVERS:
        return True
    return domain in _NAMED_DOMAINS and _sounds_risky(f"{entity_id} {_name(entity)}")


async def _entity_is_risky(entity: dict, seen: set[str]) -> bool:
    seen.add(entity["entity_id"])
    if is_risky_itself(entity):
        return True

    # Groups and scenes list the entities they change.
    members = (entity.get("attributes") or {}).get("entity_id")
    for member in members if isinstance(members, list) else []:
        if member in seen:
            continue
        if member.split(".", 1)[0] in _ALWAYS_CONFIRM:
            return True
        try:
            if await _entity_is_risky(await bridge.get_entity(member), seen):
                return True
        except httpx.HTTPError:
            return True  # can't tell what it is
    return False


def _sounds_risky(text: str) -> bool:
    words = set(re.findall(r"[a-z]+", text.lower()))
    return bool(words & _RISKY_WORDS and not words & _LIGHT_WORDS)


def _step_is_risky(node: Any) -> bool:
    """Whether a step, or one inside it, does more than ordinary actions on devices it names."""
    if isinstance(node, list):
        return any(map(_step_is_risky, node))
    if not isinstance(node, dict):
        return False
    if "event" in node and not node.keys() & {"trigger", "platform"}:
        return True  # any automation may be waiting for it
    if (action := node.get("action") or node.get("service")) is not None:
        domain = str(action).split(".", 1)[0]
        if domain not in _ORDINARY_ACTIONS:
            return True
        if domain in _NAMED_DOMAINS:
            # Relays are told apart by name, so they have to be named here
            text = json.dumps(node)
            if re.search(r"\{\{|area_id|floor_id|label_id", text) or any(
                map(_sounds_risky, re.findall(r"\b[a-z_]+\.\w+", text))
            ):
                return True
    return any(map(_step_is_risky, node.values()))


async def _config_is_risky(domain: str, entity: dict) -> bool:
    try:
        if domain == "automation":
            config = await bridge.get_automation_config((entity.get("attributes") or {})["id"])
        else:
            config = await bridge.get_script_config(entity["entity_id"].split(".", 1)[1])
    except (KeyError, httpx.HTTPError):
        return True  # can't read it, so can't tell what it does
    # Only what it does counts, not its name or triggers.
    steps = config.get("sequence") or config.get("actions") or config.get("action")
    return not steps or bool(_RISKY_CONFIG.search(json.dumps(steps))) or _step_is_risky(steps)
