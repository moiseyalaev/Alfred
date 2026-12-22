"""What people who aren't admins may not use or see, and how to recognize it.

This comes on top of what `devices.py` makes an admin confirm, all of which is refused for others.
Some of it can only be recognized by its name, so an admin can also mark any device. Whatever
can't be judged, such as a script that picks its devices with a template, is refused.
"""
from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, Optional

from . import session

_DOMAINS = {"climate", "water_heater", "camera", "image"}  # image: such as a doorbell's last picture

# Where people are, which an automation's log also tells. Like cameras and marked devices, not even shown.
_HIDDEN_DOMAINS = {
    "camera", "image", "person", "device_tracker", "zone", "geo_location", "proximity", "automation",
}
# Sensors of the Home Assistant phone app and of its proximity integration
_LOCATION_WORDS = {"geocoded", "location", "ssid", "bssid", "wifi", "travel"}

# Plugs, relays and helpers say what they are for only in their name
_NAMED_DOMAINS = {
    "switch", "button", "input_button", "input_boolean", "input_number", "input_select", "fan", "cover",
}
_WORDS = {
    # Thermostats, cameras, water and heat
    "thermostat", "thermostats", "hvac", "camera", "cameras", "cam", "cams", "cctv", "heater", "heaters",
    "heating", "boiler", "boilers", "furnace", "radiator", "radiators", "fireplace", "sauna", "water", "valve",
    "valves", "shutoff", "sprinkler", "sprinklers", "irrigation", "pump", "pumps",
    # What must stay on
    "fridge", "fridges", "refrigerator", "freezer", "freezers", "router", "routers", "modem", "internet", "wifi", "network", "server", "servers",
    "nas",
    "medical", "cpap", "oxygen", "ventilator", "dialysis",
}
_LIGHT_WORDS = {"light", "lights", "lamp", "lamps"}

_ENTITY_ID = re.compile(r"[a-z_]+\.[a-z0-9_]+")
_SHOWS_CAMERA = re.compile(r"\bcamera\.|media-source://(camera|image)|/(camera|image)_proxy", re.IGNORECASE)  # such as on a TV
_CHOSEN_LATER = {"area_id", "floor_id", "label_id", "device_id"}


@contextmanager
def _open_db() -> Iterator:
    with session.open_db() as conn:
        # The registry id finds an entity that was renamed in Home Assistant. Not every entity has one.
        conn.execute("CREATE TABLE IF NOT EXISTS admin_only (entity_id TEXT PRIMARY KEY, registry_id TEXT)")
        yield conn


def marks() -> set[str]:
    """Entity ids and registry ids of what an admin has marked."""
    with _open_db() as conn:
        return {i for row in conn.execute("SELECT entity_id, registry_id FROM admin_only") for i in row if i}


def mark(entity_id: str, registry_id: Optional[str]) -> None:
    with _open_db() as conn:
        conn.execute("INSERT OR REPLACE INTO admin_only VALUES (?, ?)", (entity_id, registry_id))


def unmark(entity_id: str, registry_id: Optional[str]) -> None:
    with _open_db() as conn:
        conn.execute("DELETE FROM admin_only WHERE entity_id = ? OR registry_id = ?", (entity_id, registry_id))


def is_marked(entity: dict, marked: set[str]) -> bool:
    return entity["entity_id"] in marked or entity.get("registry_id") in marked


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]+", re.sub(r"wi[ _-]fi", "wifi", text.lower())))


def _named(entity: dict) -> set[str]:
    return _words(f"{entity['entity_id']} {(entity.get('attributes') or {}).get('friendly_name') or ''}")


def _members(entity: dict) -> list[str]:
    """What a group or scene is made of, or the speakers that play along."""
    attributes = entity.get("attributes") or {}
    return [m for key in ("entity_id", "group_members") if isinstance(attributes.get(key), list) for m in attributes[key]]


def is_built_in(entity: dict) -> bool:
    """Whether only admins may control this, without anybody having marked it."""
    domain = entity["entity_id"].split(".", 1)[0]
    if domain in _DOMAINS or domain in _HIDDEN_DOMAINS:
        return True
    if domain == "cover" and (entity.get("attributes") or {}).get("device_class") == "window":
        return True
    words = _named(entity)
    return domain in _NAMED_DOMAINS and bool(words & _WORDS) and not words & _LIGHT_WORDS


def is_hidden(entity: dict, home: dict[str, dict], marked: set[str]) -> bool:
    """Whether people who aren't admins may not even know about this."""
    def hides(e: dict) -> bool:
        domain, attributes = e["entity_id"].split(".", 1)[0], e.get("attributes") or {}
        return (
            domain in _HIDDEN_DOMAINS or is_marked(e, marked) or "latitude" in attributes
            or domain in ("sensor", "binary_sensor")
            and (bool(_named(e) & _LOCATION_WORDS) or {"public", "ip"} <= _named(e) or attributes.get("device_class") == "distance")
        )

    # A light group stays visible with a marked light in it, but a group of people says who is home
    group = entity["entity_id"].startswith(("group.", "binary_sensor.", "sensor."))
    return hides(entity) or group and any(hides(e) for e in _reach(entity, home))


def visible(entities: list[dict], registry_available: bool) -> list[dict]:
    """The entities that someone who isn't an admin may know about.

    Takes what `bridge.get_entities()` returns for the whole home, because of groups.
    """
    home, marked = {e["entity_id"]: e for e in entities}, marks()
    if marked and not registry_available:
        return []  # a marked device may have been renamed, and that can't be seen yet
    return [e for e in entities if not is_hidden(e, home, marked)]


def _reach(entity: dict, home: dict[str, dict]) -> Iterator[dict]:
    """The entity and everything inside it, however deep. Unknown ones have only their id."""
    seen, left = set(), [entity["entity_id"]]
    while left:
        entity_id = left.pop()
        if entity_id not in seen:
            seen.add(entity_id)
            found = home.get(entity_id) or {"entity_id": entity_id}
            yield found
            left.extend(_members(found))


def is_refused(
    entity_ids: list[str], data: dict, home: dict[str, dict], registry_available: bool, script: Any = None
) -> bool:
    """Whether a call reaches anything admin-only. `script` is what the called script does."""
    if not registry_available and marks():
        return True  # as in `visible`
    named = _find_ids(script)
    if named is None or _SHOWS_CAMERA.search(json.dumps([data, script], default=str)):
        return True
    marked = marks()
    return any(
        is_built_in(e) or is_marked(e, marked) or e["entity_id"].startswith("scene.") and not _members(e)
        for i in [*entity_ids, *named] for e in _reach(home.get(i) or {"entity_id": i}, home)
    )


def _find_ids(node: Any) -> Optional[set[str]]:
    """Every entity id in a script's steps, or None if it can reach devices it doesn't name."""
    if isinstance(node, str):
        return {i for i in map(str.strip, node.split(",")) if _ENTITY_ID.fullmatch(i)}
    if isinstance(node, list):
        parts = [_find_ids(n) for n in node]
    elif isinstance(node, dict):
        parts = []
        for key, value in node.items():
            if key in ("action", "service") and isinstance(value, str):
                parts.append(None if value.split(".", 1)[0] in _DOMAINS else set())
            elif key in _CHOSEN_LATER and value:
                return None
            elif key == "entity_id":
                ids = [i.strip() for v in (value if isinstance(value, list) else [value]) for i in str(v).split(",")]
                parts.append(set(ids) if all(map(_ENTITY_ID.fullmatch, ids)) else None)  # "all", a template
            elif key in ("target", "data", "data_template", "service_data") and isinstance(value, str):
                return None
            else:
                parts.append(_find_ids(value))
    else:
        return set()
    return None if None in parts else set().union(*parts)
