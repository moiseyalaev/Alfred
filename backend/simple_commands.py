"""Commands that Home Assistant understands by itself, so that they need no model.

Home Assistant only reads the sentence. What it understood runs through `devices.control`
like a call from Claude, with the same checks and the same question before a lock opens.
Anything unclear goes to the chat model: better pay for a sentence than get it wrong.
"""
from __future__ import annotations

import json
import logging
import uuid
from typing import Optional

import httpx

from . import bridge_client as bridge
from . import devices
from .stopping import Stop

log = logging.getLogger(__name__)

MAX_LENGTH = 100  # longer messages are never a plain command

# What an intent means for each kind of device: the service, and how to say that it was done or ask about it
_ON = {
    **dict.fromkeys(("light", "switch", "fan", "media_player", "input_boolean", "climate"), ("turn_on", "Turned on {}.", "Turn on {}?")),
    "cover": ("open_cover", "Opening {}.", "Open {}?"),
    "valve": ("open_valve", "Opening {}.", "Open {}?"),
    "lock": ("lock", "Locking {}.", "Lock {}?"),
    "scene": ("turn_on", "Set the scene {}.", "Set the scene {}?"),
    "script": ("turn_on", "Started {}.", "Start {}?"),
}
_OFF = {
    **dict.fromkeys(("light", "switch", "fan", "media_player", "input_boolean", "climate"), ("turn_off", "Turned off {}.", "Turn off {}?")),
    "cover": ("close_cover", "Closing {}.", "Close {}?"),
    "valve": ("close_valve", "Closing {}.", "Close {}?"),
    "lock": ("unlock", "Unlocking {}.", "Unlock {}?"),
}
_INTENTS = {"HassTurnOn": _ON, "HassTurnOff": _OFF}

# Intents that set a number: the slot, the kind of device, the service, its option, and the unit to say
_SETTINGS = {
    "HassLightSet": ("brightness", "light", "turn_on", "brightness_pct", "%"),
    "HassSetPosition": ("position", "cover", "set_cover_position", "position", "%"),
    "HassFanSetSpeed": ("percentage", "fan", "set_percentage", "percentage", "%"),
    "HassClimateSetTemperature": ("temperature", "climate", "set_temperature", "temperature", " degrees"),
}
# Slots that only say which devices are meant
_WHICH = {"name", "area", "domain", "device_class"}


async def answer(session: dict, message: str, *, is_admin: bool, stop: Optional[Stop] = None) -> Optional[str]:
    """Carry out a plain command, and return the reply. None means the chat model has to answer.

    The call joins the history as if the model had made it, so "a bit dimmer" works afterwards.
    """
    if len(message) > MAX_LENGTH or _is_about_something_else(session):
        return None
    try:
        understood = await bridge.understand(message)
        if not understood:
            return None
        entities, registry_available = await bridge.get_entities()
    except (httpx.HTTPError, ValueError) as e:
        log.info("simple commands: Home Assistant could not read the message: %s", e)
        return None
    found = _to_call(understood, entities) if registry_available else None
    if not found or stop and stop.pressed:
        return None  # after Stop, the chat's own loop says that nothing was changed, without asking a model
    call, done, question = found

    result = await devices.control(call, session, is_admin=is_admin)
    if session.get("pending_action"):
        reply = devices.CONFIRM_ON_HOME if session.get("spoken") else question
    else:
        try:
            outcome = json.loads(result)
        except ValueError:
            return None  # refused before anything happened; the model can say why, or find another way
        reply = done if outcome["ok"] else outcome["result"]
        if outcome["ok"] and "brightness_pct" in call["data"] and not outcome["confirmed"]:
            reply = f"{outcome['result']} The new brightness doesn't show yet."

    call_id = f"toolu_{uuid.uuid4().hex}"
    session["history"].extend([
        {"role": "user", "content": message},
        {"role": "assistant", "content": [
            {"type": "tool_use", "id": call_id, "name": devices.TOOL["name"], "input": call}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call_id, "content": result}]},
        {"role": "assistant", "content": [{"type": "text", "text": reply}]},
    ])
    log.info("simple commands: answered without a model")
    return reply


def _is_about_something_else(session: dict) -> bool:
    """Whether the message may answer a question or be about a draft, which Home Assistant can't know."""
    if session.get("pending_automation"):
        return True
    last = session["history"][-1] if session["history"] else None
    if not last or last["role"] != "assistant":
        return False
    content = last["content"]
    text = content if isinstance(content, str) else " ".join(b["text"] for b in content if b["type"] == "text")
    return "?" in text


def _to_call(understood: dict, entities: list[dict]) -> Optional[tuple[dict, str, str]]:
    """The call for `devices.control`, how to say it is done, and how to ask first.

    None unless it is certain which devices are meant.
    """
    if not understood.get("match") or understood.get("source") != "builtin":
        return None  # a sentence of the user's own can do anything
    intent, slots = understood["intent"]["name"], understood["slots"]
    home = {e["entity_id"]: e for e in entities}
    targets = [home[i] for i in understood["targets"] if i in home]

    data: dict = {}
    if intent in _INTENTS:
        kinds, needed = _INTENTS[intent], set()
    elif intent in _SETTINGS:
        slot, domain, service, option, unit = _SETTINGS[intent]
        value = _number(slots.get(slot))
        if value is None or option == "brightness_pct" and value == 0:
            return None
        kinds, needed = {domain: (service, f"Set {{}} to {value}{unit}.", f"Set {{}} to {value}{unit}?")}, {slot}
        data = {option: value}
    else:
        return None
    if slots.keys() - _WHICH != needed:
        return None

    # Home Assistant also lists sensors and the like that share a name or a room with the device
    targets = [t for t in targets if _domain(t) in kinds]
    domains = {_domain(t) for t in targets}
    if len(domains) != 1:
        return None
    if intent == "HassClimateSetTemperature" and len(targets) > 1:
        return None
    if len(targets) > 1 and "name" in slots or _leaves_out(targets, slots, entities):
        return None

    service, done, question = kinds[domains.pop()]
    names = _list(sorted(_name(t) for t in targets))
    call = {"entity_ids": sorted(t["entity_id"] for t in targets), "service": service, "data": data}
    return {**call, "reply": done.format(names)}, done.format(names), question.format(names)


def _leaves_out(targets: list[dict], slots: dict, entities: list[dict]) -> bool:
    """Whether the words fit another device too, one that isn't shared with Assist.

    "The bedroom lights" must not switch off only some of them and call it done.
    """
    chosen = {t["entity_id"] for t in targets}
    domain = _domain(targets[0])
    others = [e for e in entities if _domain(e) == domain and e["entity_id"] not in chosen
              and not e.get("hidden") and not e.get("category")]
    if "name" in slots:
        names = {_name(t).casefold() for t in targets} | {str(slots["name"]).strip().casefold()}
        return any(_name(e).casefold() in names for e in others)
    kinds = {_device_class(t) for t in targets}
    if "device_class" in slots:
        others = [e for e in others if _device_class(e) in kinds]
    if "area" in slots:
        areas = {t.get("area_name") for t in targets}
        others = [e for e in others if e.get("area_name") in areas]
    return bool(others)


def _number(value) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else number


def _domain(entity: dict) -> str:
    return entity["entity_id"].split(".", 1)[0]


def _device_class(entity: dict) -> Optional[str]:
    return (entity.get("attributes") or {}).get("device_class")


def _name(entity: dict) -> str:
    return (entity.get("attributes") or {}).get("friendly_name") or entity["entity_id"]


def _list(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
