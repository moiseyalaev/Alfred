"""Organizing the home: which room a device is in, what it is called, rooms and floors.

Nothing here switches a device, and entity ids stay the same, so automations that name a device
keep working. Most changes are easy to take back and happen at once. Held for the user's yes are
removing a room, a new name that would stop the app from recognizing a risky device, and
everything after the model has read a log.
"""
from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import Any, Optional

import httpx

from . import admin_only
from . import bridge_client as bridge

log = logging.getLogger(__name__)

NO_ROOM = "Unassigned"  # as the list of the home calls it
_MAX_NAME = 100
_MAX_ENTITIES = 50

TOOL = {
    "name": "organize_home",
    "description": (
        "Change how the home is organized in Home Assistant: which room a device is in, what it is "
        "called, whether it is hidden, and the rooms and floors themselves. It switches nothing, and "
        "entity ids stay the same, so automations keep working. It doesn't change the maker's own "
        "app, such as Hue. It happens at once, except where the result says that it waits for the "
        "user. The result has what was there before, to undo it.\n"
        "move: put entity_ids in `room`, which must exist. rename: call the one in entity_ids `name`. "
        "hide / show: take entity_ids out of dashboards and your list of the home, or put them back; "
        "automations for a whole room skip hidden ones. create_room: `name`, and `floor` if known. "
        "rename_room / delete_room: `room`. set_floor: put `room` on `floor`, which must exist. "
        "create_floor: `name` and `level`."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["move", "rename", "hide", "show", "create_room", "rename_room", "delete_room",
                         "set_floor", "create_floor"],
            },
            "entity_ids": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Exact entity ids, for move, rename, hide and show. One of a device's is enough to move or rename it",
            },
            "only_this_entity": {
                "type": "boolean",
                "description": (
                    "For move and rename. Default false: the whole device, with all its entities. True: "
                    "only this part of it, such as one outlet of a power strip"
                ),
            },
            "room": {"type": "string", "description": f"Name of an existing room. '{NO_ROOM}' takes a device out of its room"},
            "name": {"type": "string", "description": "The new name, for rename, create_room, rename_room and create_floor"},
            "floor": {"type": "string", "description": "Name of an existing floor"},
            "level": {"type": "integer", "description": "Of a new floor: 0 is the ground floor, -1 a basement"},
            "reply": {
                "type": "string",
                "description": "Your whole answer for when this works, as in control_device",
            },
        },
        "required": ["action"],
    },
}


class CantOrganize(Exception):
    """Why nothing was changed, worded for the model."""


class _Home:
    """The registries as Home Assistant has them right now."""

    def __init__(self, raw: dict):
        self.floors: list[dict] = raw["floors"]
        self.areas: list[dict] = raw["areas"]
        self.devices = {d["id"]: d for d in raw["devices"]}
        self.entities = {e["entity_id"]: e for e in raw["entities"]}

    def area(self, name: Any) -> dict:
        return self._named(self.areas, name, "room", "create_room")

    def floor(self, name: Any) -> dict:
        return self._named(self.floors, name, "floor", "create_floor")

    @staticmethod
    def _named(entries: list[dict], name: Any, what: str, create: str) -> dict:
        wanted = _clean(name, what).casefold()
        # Home Assistant doesn't allow two with the same name
        if found := next((e for e in entries if e["name"].casefold() == wanted), None):
            return found
        there_are = ", ".join(sorted(e["name"] for e in entries)) or "none"
        raise CantOrganize(f"there is no {what} called {name!r}. There are: {there_are}. If the user means a new "
                           f"one, call {create} first")

    def area_name(self, area_id: Optional[str]) -> str:
        return next((a["name"] for a in self.areas if a["area_id"] == area_id), NO_ROOM)

    def device_area(self, device: dict) -> Optional[str]:
        # A part of a bigger device is where that one is, unless it was moved itself
        return device.get("area_id") or self.devices.get(device.get("parent_device_id"), {}).get("area_id")

    def entity_area(self, entity: dict) -> Optional[str]:
        """The entity's own room wins over its device's."""
        return entity.get("area_id") or self.device_area(self.devices.get(entity.get("device_id"), {}))

    def of_device(self, device_id: str) -> list[dict]:
        return [e for e in self.entities.values() if e.get("device_id") == device_id]


def _clean(name: Any, what: str) -> str:
    """A name goes into what the models read about the home, so it is one short line."""
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split()) if isinstance(name, str) else ""
    if not name:
        raise CantOrganize(f"say which {what}")
    if len(name) > _MAX_NAME:
        raise CantOrganize(f"that name is longer than {_MAX_NAME} characters")
    return name


def _device_name(device: dict) -> str:
    return device.get("name_by_user") or device.get("name") or ""


def _friendly(entity_id: str, states: dict[str, dict]) -> str:
    return ((states.get(entity_id) or {}).get("attributes") or {}).get("friendly_name") or entity_id


async def prepare(inp: dict, is_risky: Callable[[dict], bool]) -> tuple[dict, bool]:
    """Turn a tool call into one that `run` takes, and say whether it needs a yes first.

    `is_risky` says whether controlling an entity needs a yes, which can depend on its name.
    """
    raw, (entities, _) = await asyncio.gather(bridge.get_registry(), bridge.get_entities())
    home, states = _Home(raw), {e["entity_id"]: e for e in entities}
    action = inp.get("action")
    if action in ("move", "rename", "hide", "show"):
        chosen = _chosen(inp.get("entity_ids"), home, states)
        if action == "move":
            return _move(chosen, inp, home, states), False
        if action == "rename":
            return _rename(chosen, inp, home, states, is_risky)
        return _hide(chosen, action == "hide", states), False
    if action == "create_room":
        name = _new_name(inp.get("name"), home.areas, "room")
        fields = {"name": name}
        if inp.get("floor"):
            fields["floor_id"] = home.floor(inp["floor"])["floor_id"]
        return _call(f"Create the room {name}", [_change("area_registry/create", **fields)]), False
    if action == "rename_room":
        area = home.area(inp.get("room"))
        name = _new_name(inp.get("name"), [a for a in home.areas if a is not area], "room")
        return _call(f"Rename the room {area['name']} to {name}",
                     [_change("area_registry/update", area_id=area["area_id"], name=name)]), False
    if action == "delete_room":
        return _delete_room(home.area(inp.get("room")), home), True
    if action == "set_floor":
        area, floor = home.area(inp.get("room")), home.floor(inp.get("floor"))
        before = next((f["name"] for f in home.floors if f["floor_id"] == area.get("floor_id")), None)
        return _call(f"Put the room {area['name']} on the floor {floor['name']}",
                     [_change("area_registry/update", area_id=area["area_id"], floor_id=floor["floor_id"])],
                     before={"floor": before}), False
    if action == "create_floor":
        name = _new_name(inp.get("name"), home.floors, "floor")
        level = inp.get("level")
        if level is not None and (not isinstance(level, int) or isinstance(level, bool)):
            raise CantOrganize("level must be a whole number")
        return _call(f"Create the floor {name}", [_change("floor_registry/create", name=name, level=level)]), False
    raise CantOrganize(f"there is no action called {action}")


def _change(command: str, **fields: Any) -> dict:
    return {"command": command, "fields": fields}


def _call(text: str, changes: list[dict], **more: Any) -> dict:
    return {"organize": changes, "text": text, **more}


def _new_name(name: Any, others: list[dict], what: str) -> str:
    name = _clean(name, "name")
    if name.casefold() in {NO_ROOM.casefold(), *(o["name"].casefold() for o in others)}:
        raise CantOrganize(f"there already is a {what} called {name}")
    return name


def _chosen(ids: Any, home: _Home, states: dict[str, dict]) -> list[dict]:
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise CantOrganize("entity_ids must be a non-empty list of entity ids")
    ids = list(dict.fromkeys(ids))
    if len(ids) > _MAX_ENTITIES:
        raise CantOrganize(f"that is more than {_MAX_ENTITIES} at once. Make several calls")
    if unknown := [i for i in ids if i not in home.entities and i not in states]:
        raise CantOrganize(f"{', '.join(unknown)} does not exist. Look it up with find_entities")
    if fixed := [_friendly(i, states) for i in ids if i not in home.entities]:
        raise CantOrganize(
            f"Home Assistant can't organize {', '.join(fixed)}, because it comes from a YAML file and has no "
            "unique_id there. Tell the user so")
    return [home.entities[i] for i in ids]


def _move(chosen: list[dict], inp: dict, home: _Home, states: dict[str, dict]) -> dict:
    room = inp.get("room")
    to_nowhere = isinstance(room, str) and room.strip().casefold() == NO_ROOM.casefold()
    area_id = None if to_nowhere else home.area(room)["area_id"]
    changes, before, stay, devices_done = [], {}, {}, set()
    for entity in chosen:
        device = home.devices.get(entity.get("device_id"))
        before[_friendly(entity["entity_id"], states)] = home.area_name(home.entity_area(entity))
        if device is None or inp.get("only_this_entity"):
            changes.append(_change("entity_registry/update", entity_id=entity["entity_id"], area_id=area_id))
            continue
        if device["id"] not in devices_done:
            devices_done.add(device["id"])
            changes.append(_change("device_registry/update", device_id=device["id"], area_id=area_id))
            stay |= {_friendly(e["entity_id"], states): home.area_name(e["area_id"]) for e in home.of_device(device["id"])
                     if e.get("area_id") not in (None, area_id) and e not in chosen}
        if entity.get("area_id"):  # or it would stay where it is
            changes.append(_change("entity_registry/update", entity_id=entity["entity_id"], area_id=None))
    target = home.area_name(area_id)
    text = f"Move {', '.join(before)} to {target}" if area_id else f"Take {', '.join(before)} out of its room"
    call = _call(text, changes, before=before, expect={e["entity_id"]: {"room": target} for e in chosen})
    if stay:
        call["note"] = ("These parts of the same device have a room of their own and stay there: "
                        + ", ".join(f"{name} ({area})" for name, area in stay.items()))
    return call


def _rename(
    chosen: list[dict], inp: dict, home: _Home, states: dict[str, dict], is_risky: Callable[[dict], bool]
) -> tuple[dict, bool]:
    if len(chosen) > 1:
        raise CantOrganize("rename one at a time")
    entity, name = chosen[0], _clean(inp.get("name"), "name")
    entity_id, device = entity["entity_id"], home.devices.get(entity.get("device_id"))
    before = _friendly(entity_id, states)
    if device is None or inp.get("only_this_entity"):
        affected = [entity]
        # Home Assistant puts the device's name in front by itself
        prefix = f"{_device_name(device)} " if device else ""
        own = name[len(prefix):] if prefix.strip() and name.casefold().startswith(prefix.casefold()) else name
        changes = [_change("entity_registry/update", entity_id=entity_id, name=own)]
    else:
        affected = home.of_device(device["id"])
        changes = [_change("device_registry/update", device_id=device["id"], name_by_user=name)]
        if entity.get("name"):  # or it would be added to the device's new name
            changes.append(_change("entity_registry/update", entity_id=entity_id, name=None))
    text = f"Rename {before} to {name}"
    call = _call(text, changes, before={"name": before}, expect={entity_id: {"name": name}})
    if careful := [_friendly(e["entity_id"], states) for e in affected if _loses_protection(e, name, states, is_risky)]:
        call["text"] = (f"{text}. By its name, Alfred knows to be careful with {', '.join(careful)}. With the new name "
                        "he may stop asking before he uses it, and let people who aren't admins see and use it")
        return call, True
    return call, False


def _loses_protection(
    entity: dict, new_name: str, states: dict[str, dict], is_risky: Callable[[dict], bool]
) -> bool:
    """Whether a rule that goes by the name of this entity would no longer apply."""
    def rules(e: dict) -> tuple[bool, bool, bool]:
        return is_risky(e), admin_only.is_built_in(e), admin_only.is_hidden(e, {}, set())

    state = states.get(entity["entity_id"]) or {"entity_id": entity["entity_id"], "attributes": {}}
    now = rules(state)
    part = entity.get("name") or entity.get("original_name") or ""
    for name in (new_name, f"{new_name} {part}"):  # Home Assistant decides which it will be
        then = rules({**state, "attributes": {**(state.get("attributes") or {}), "friendly_name": name}})
        if any(was and not still for was, still in zip(now, then, strict=True)):
            return True
    return False


def _hide(chosen: list[dict], hide: bool, states: dict[str, dict]) -> dict:
    names = ", ".join(_friendly(e["entity_id"], states) for e in chosen)
    return _call(f"{'Hide' if hide else 'Show'} {names}", [
        _change("entity_registry/update", entity_id=e["entity_id"], hidden_by="user" if hide else None) for e in chosen
    ], expect={e["entity_id"]: {"hidden": hide} for e in chosen})


def _delete_room(area: dict, home: _Home) -> dict:
    area_id = area["area_id"]
    count = (sum(d.get("area_id") == area_id for d in home.devices.values())
             + sum(e.get("area_id") == area_id and not e.get("device_id") for e in home.entities.values()))
    left = f"What is in it ({count}) will have no room, and" if count else "Nothing is in it, but"
    return _call(f"Remove the room {area['name']}. {left} automations for the whole room stop working",
                 [_change("area_registry/delete", area_id=area_id)])


async def run(call: dict) -> tuple[bool, str, list[dict]]:
    """Make the changes. Returns (ok, message, what the entities look like afterwards)."""
    what = call["text"].split(". ")[0]
    try:
        result = await bridge.change_registry(call["organize"])
    except httpx.TimeoutException:
        return False, f"{what}: Home Assistant didn't answer in time, so it may or may not have happened.", []
    except httpx.HTTPStatusError as e:
        return False, f"{what}: failed. {e.response.text.strip()}", []
    except httpx.HTTPError as e:
        return False, f"{what}: could not reach the Home Assistant bridge ({e}).", []
    if result["error"]:
        log.warning("organize: %s", result["error"])
        partly = f" {result['done']} of {len(call['organize'])} changes were made." if result["done"] else ""
        return False, f"{what}: failed.{partly} {result['error']}", []
    return True, f"{what}: done.", await _read_back(call.get("expect") or {})


async def _read_back(expect: dict[str, dict]) -> list[dict]:
    """How the entities are organized now. A new name arrives a moment after the change."""
    for attempt in range(10):
        if attempt:
            await asyncio.sleep(0.1)
        try:
            found = [_organized(await bridge.get_entity(i)) for i in expect]
        except httpx.HTTPError:
            return []
        if all(wanted.items() <= now.items() for wanted, now in zip(expect.values(), found, strict=True)):
            break
    return found if expect else []


def _organized(entity: dict) -> dict:
    return {
        "entity_id": entity["entity_id"],
        "name": (entity.get("attributes") or {}).get("friendly_name") or entity["entity_id"],
        "room": entity.get("area_name") or NO_ROOM,
        "hidden": bool(entity.get("hidden")),
    }


def result_for_model(call: dict, ok: bool, message: str, now: list[dict]) -> str:
    expect = call.get("expect") or {}
    is_confirmed = ok and len(now) == len(expect) and not call.get("note") and all(
        expect[e["entity_id"]].items() <= e.items() for e in now)
    result = {"ok": ok, "confirmed": is_confirmed, "result": message, "now": now}
    result |= {key: call[key] for key in ("before", "note") if key in call}
    return json.dumps(result)
