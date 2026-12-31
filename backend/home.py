"""What the home screen shows: rooms, the devices in them, scenes, and what changed lately.

Only what a person would look for in a room. Settings and technical readings of a device, and
whatever Home Assistant hides, are left out; Claude still knows about them.
"""
from __future__ import annotations

import re
from statistics import median
from typing import Any, Optional

from . import admin_only, devices

MAX_CHANGES = 30

_ON_OFF = {"turn_on", "turn_off"}
# What the controls in DeviceRow.jsx, the scene buttons and the switch in the workshop do. Everything else is for the chat.
CONTROLS = {
    **dict.fromkeys(("light", "switch", "fan", "humidifier"), _ON_OFF),
    "lock": {"lock", "unlock"},
    "cover": {"open_cover", "close_cover"},
    "valve": {"open_valve", "close_valve"},
    "climate": {"turn_on", "set_temperature"},
    "media_player": _ON_OFF | {"media_play", "media_pause"},
    "scene": {"turn_on"},
    "automation": _ON_OFF,
}
_NOT_IN_ROOMS = {"scene", "automation"}
# Temperatures that say nothing about the room
_NOT_THE_ROOM = {"fridge", "refrigerator", "freezer", "oven", "water", "boiler", "cpu", "processor", "battery", "device", "chip",
                 "chamber", "bed", "target", "setpoint"}
# Only a 3D printer has these. Nothing it measures is the room's, whatever the reading is called
_PRINTER = {"printer", "nozzle", "extruder", "hotend", "bambu", "bambulab", "prusa", "creality"}
_NO_STATE = {"unavailable", "unknown", None}


def _attributes(entity: dict) -> dict:
    return entity.get("attributes") or {}


def _name(entity: dict) -> str:
    return _attributes(entity).get("friendly_name") or entity["entity_id"]


def _is_shown(entity: dict) -> bool:
    kind = entity["entity_id"].split(".", 1)[0]
    return kind in CONTROLS.keys() - _NOT_IN_ROOMS and not entity.get("category") and not entity.get("hidden")


def shown_ids(entities: list[dict]) -> list[str]:
    return [e["entity_id"] for e in entities if _is_shown(e)]


def _number(value: Any) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _percent(value: Any, full: float = 100) -> Optional[int]:
    number = _number(value)
    return None if number is None else max(0, min(100, round(number * 100 / full)))


def _color(value: Any) -> Optional[list[int]]:
    try:
        red, green, blue = (max(0, min(255, int(part))) for part in value)
    except (TypeError, ValueError):
        return None
    return [red, green, blue]


def _weather(entities: list[dict]) -> Optional[dict]:
    """What it is like outside. With several forecasts, the one Home Assistant sets up itself."""
    known = [e for e in entities if e["entity_id"].startswith("weather.")
             and e["state"] not in _NO_STATE and not e.get("hidden")]
    if not known:
        return None
    entity = min(known, key=lambda e: (e["entity_id"] not in ("weather.forecast_home", "weather.home"), e["entity_id"]))
    return {
        "condition": entity["state"],
        "temperature": _number(_attributes(entity).get("temperature")),
        "wind_speed": _number(_attributes(entity).get("wind_speed")),
        "wind_unit": _attributes(entity).get("wind_speed_unit"),
    }


def _device(entity: dict, *, may_use: bool) -> dict:
    kind, attributes = entity["entity_id"].split(".", 1)[0], _attributes(entity)
    out = {
        "id": entity["entity_id"],
        "name": _name(entity),
        "kind": kind,
        "state": entity["state"],
        "may_use": may_use,
        "device_class": attributes.get("device_class"),
    }
    if kind == "light":
        modes = attributes.get("supported_color_modes") or []
        out["dimmable"] = any(m not in ("onoff", "unknown") for m in modes) or "brightness" in attributes
        out["level"] = _percent(attributes.get("brightness"), 255)
        out["color"] = _color(attributes.get("rgb_color"))
    elif kind == "fan":
        out["level"] = _percent(attributes.get("percentage"))
    elif kind in ("cover", "valve"):
        out["level"] = _percent(attributes.get("current_position"))
    elif kind == "climate":
        out |= {
            "temperature": _number(attributes.get("current_temperature")),
            "target": _number(attributes.get("temperature")),
            "step": _number(attributes.get("target_temp_step")) or 0.5,
            "min": _number(attributes.get("min_temp")),
            "max": _number(attributes.get("max_temp")),
        }
    elif kind == "media_player":
        out["title"] = attributes.get("media_title") or attributes.get("source")
    return out


def _words(*texts: Optional[str]) -> set[str]:
    return set(re.findall(r"[a-z]+", " ".join(t or "" for t in texts).lower()))


def _temperature(entities: list[dict]) -> Optional[float]:
    """How warm a room is, from its sensors or else its thermostat."""
    def is_printers(entity: dict) -> bool:
        return bool(_PRINTER & _words(entity["entity_id"], _name(entity), entity.get("device_name"),
                                      entity.get("manufacturer"), entity.get("model")))

    # One telling name gives away the whole device
    printers = {e["device_name"] for e in entities if e.get("device_name") and is_printers(e)}
    sensors = [
        _number(e["state"]) for e in entities
        if e["entity_id"].startswith("sensor.") and _attributes(e).get("device_class") == "temperature"
        and not e.get("category") and not e.get("hidden") and not _words(e["entity_id"], _name(e)) & _NOT_THE_ROOM
        and not is_printers(e) and e.get("device_name") not in printers
    ]
    thermostats = [_number(_attributes(e).get("current_temperature")) for e in entities
                   if e["entity_id"].startswith("climate.")]
    for found in (sensors, thermostats):
        if known := [t for t in found if t is not None]:
            return round(median(known), 1)
    return None


def describe(entities: list[dict], registry_available: bool, *, is_admin: bool) -> dict:
    """The whole home as `GET /api/home` returns it.

    Takes what `bridge.get_entities()` returns for the whole home. People who aren't admins get
    only what they may know about, and `may_use` says what they may control.
    """
    home = {e["entity_id"]: e for e in entities}
    seen = entities if is_admin else admin_only.visible(entities, registry_available)

    def may_use(entity: dict) -> bool:
        # Only to leave out a control that would be refused. devices.press decides.
        return is_admin or not (
            any(map(devices.is_risky_itself, admin_only.reach(entity, home)))
            or admin_only.is_refused([entity["entity_id"]], {}, home, registry_available))

    shown = {e["entity_id"] for e in seen if _is_shown(e)}

    def members(entity: dict) -> list[str]:
        # A press on a group, such as a room of Hue lights, changes these too
        return [i for e in admin_only.reach(entity, home) if (i := e["entity_id"]) in shown and i != entity["entity_id"]]

    areas: dict[str, list[dict]] = {}
    for entity in seen:
        areas.setdefault(entity.get("area_name") or "", []).append(entity)

    rooms = []
    for name, inside in areas.items():
        found = sorted((_device(e, may_use=may_use(e)) | {"members": members(e)} for e in inside if _is_shown(e)),
                       key=lambda d: (d["name"].lower(), d["id"]))
        temperature = _temperature(inside) if name else None
        if found or temperature is not None:
            floor = next((e["floor_level"] for e in inside if e.get("floor_level") is not None), None)
            rooms.append({"name": name, "floor": floor, "temperature": temperature, "devices": found})

    sun = home.get("sun.sun")
    return {
        "rooms": sorted(rooms, key=lambda r: (not r["name"], r["name"].lower())),  # devices without a room last
        "scenes": sorted((
            {"id": e["entity_id"], "name": _name(e), "room": e.get("area_name") or ""} for e in seen
            # Only those made in Home Assistant or here. Lamp apps such as Hue's add dozens that nobody asked for
            if e["entity_id"].startswith("scene.") and _attributes(e).get("id") and e["state"] != "unavailable" and not e.get("hidden") and may_use(e)
        ), key=lambda s: s["name"].lower()),
        "weather": _weather(seen),
        "is_night": bool(sun) and sun["state"] == "below_horizon",
    }


def _who(entry: dict, people: dict[str, str]) -> dict:
    """Who or what made a change."""
    source = entry.get("context_entity_id")
    if source and source != entry.get("entity_id"):
        kind = source.split(".", 1)[0]
        name = entry.get("context_name") or entry.get("context_entity_id_name") or source
        return {"by": kind if kind in ("automation", "script", "scene") else "device", "who": name}
    if user_id := entry.get("context_user_id"):
        return {"by": "person", "who": people.get(user_id)}
    return {"by": "unknown", "who": None}


def newest(entries: list[dict]) -> list[dict]:
    """The logbook entries to show, out of `entries` in any order."""
    changes = [e for e in entries if e.get("entity_id") and e.get("state") not in _NO_STATE]
    return sorted(changes, key=lambda e: e["when"], reverse=True)[:MAX_CHANGES]


def recent_changes(entries: list[dict], people: dict[str, str]) -> list[dict]:
    """`entries` is Home Assistant's logbook, in any order. `people`: names by Home Assistant user id."""
    return [
        {"at": e["when"], "id": e["entity_id"], "name": e.get("name") or e["entity_id"], "state": e["state"], **_who(e, people)}
        for e in newest(entries)
    ]
