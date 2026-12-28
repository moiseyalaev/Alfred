"""The map of the home: its real rooms, doors and windows, and where each device is.

An admin puts it in and changes it on the home screen. It is data of one home, kept in the sessions
database, and never part of the code. Claude reads it as text, with the read_home_map tool, and only
when it asks: the picture itself costs nothing.
"""
from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from . import session

TOOL = {
    "name": "read_home_map",
    "description": (
        "Read the floor plan of the home: the size of each room, which rooms open into each other, which way "
        "the windows face, and the spot of each device in meters. Use it when it matters where something is: "
        "what is near what, how far a device that drops out is from its hub or a repeater, which windows get "
        "the sun, which way people walk past a motion sensor, or what to improve in this particular home. "
        "It isn't needed to control a device or to know its room. Read-only."
    ),
    "input_schema": {"type": "object", "properties": {}},
}

# What can stand on the map next to what the home screen controls: things that notice something
_SENSORS = {
    "binary_sensor": {"motion", "occupancy", "presence", "door", "window", "opening", "garage_door", "moisture",
                      "smoke", "gas", "carbon_monoxide", "vibration", "sound"},
    "sensor": {"temperature", "humidity", "illuminance", "carbon_dioxide", "pm25"},
}
_ALSO = {"vacuum", "camera", "siren", "alarm_control_panel", "water_heater"}
# Furniture that says where people sit, sleep or make steam. The rest would only make the text longer
_TELLING = ("bed", "sofa", "desk", "tv", "mediawall", "table", "stove", "washer", "bath", "shower")
_MAX_LISTED = 40  # devices without a spot, in what Claude reads

# Which way someone on the map's top, right, bottom and left side looks out, if its top is north
_SIDES = ("top", "right", "bottom", "left")
_COMPASS = ("north", "northeast", "east", "southeast", "south", "southwest", "west", "northwest")


def _one_line(name: str) -> str:
    """A name goes into what the models read about the home, so it is one short line."""
    name = " ".join("".join(c if c.isprintable() else " " for c in name).split())
    if not name:
        raise ValueError("a room needs a name")
    return name


Meters = Annotated[float, Field(ge=-200, le=200, allow_inf_nan=False)]
Length = Annotated[float, Field(ge=0.05, le=100, allow_inf_nan=False)]
Floor = Annotated[int, Field(ge=0, le=9)]
Name = Annotated[str, Field(max_length=60), AfterValidator(_one_line)]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Room(_Part):
    """A rectangle. A room of another shape is several with the same name, and all but one are `is_part`."""
    name: Name
    floor: Floor = 0
    x: Meters
    y: Meters
    w: Length
    h: Length
    is_part: bool = False
    is_outside: bool = False  # such as a porch: no walls
    surface: Literal["carpet", "wood", "tile"] = "wood"


class Opening(_Part):
    """A hole in a wall. The wall runs along x or y, `at` is where on the other axis."""
    kind: Literal["door", "window", "outer_door", "glass_door", "garage_door", "counter"]
    floor: Floor = 0
    along: Literal["x", "y"]
    at: Meters
    start: Meters
    end: Meters


class Furniture(_Part):
    """What stands in a room. The page has a model for each kind but box, and its usual height and color."""
    kind: Literal["box", "bed", "sofa", "chair", "table", "desk", "tv", "mediawall", "cabinet", "shelf", "rack", "cupboard",
                  "display", "clothes", "counter", "sink", "stove", "fridge", "washer", "toilet", "bath", "shower", "plant", "tree", "rug"] = "box"
    back: Literal["top", "right", "bottom", "left"] = "top"  # the side that stands against a wall
    round: bool = False  # tables only
    floor: Floor = 0
    x: Meters
    y: Meters
    w: Length
    h: Length
    bottom: float = Field(0, ge=0, le=5, allow_inf_nan=False)
    height: Optional[float] = Field(None, ge=0.01, le=5, allow_inf_nan=False)
    color: Optional[str] = Field(None, pattern=r"^#[0-9a-f]{6}$")


class Spot(_Part):
    floor: Floor = 0
    x: Meters
    y: Meters


class HouseMap(_Part):
    """In meters: x grows to the right, y down. `north` is the compass direction of the map's top, in degrees."""
    north: float = Field(0, ge=0, lt=360, allow_inf_nan=False)
    floors: list[Name] = Field(min_length=1, max_length=10)
    rooms: list[Room] = Field(min_length=1, max_length=100)
    openings: list[Opening] = Field(default=[], max_length=400)
    furniture: list[Furniture] = Field(default=[], max_length=600)
    spots: dict[Annotated[str, Field(pattern=r"^[a-z0-9_]+\.[a-z0-9_]+$", max_length=255)], Spot] = Field(
        default={}, max_length=2000)

    @model_validator(mode="after")
    def _floors_exist(self) -> HouseMap:
        if any(p.floor >= len(self.floors) for p in [*self.rooms, *self.openings, *self.furniture, *self.spots.values()]):
            raise ValueError("something is on a floor that isn't in floors")
        return self


class ChangedMeanwhile(Exception):
    """Someone else saved the map since this change was started from it."""


@contextmanager
def _open_db() -> Iterator:
    with session.open_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS house_map (id INTEGER PRIMARY KEY CHECK (id = 1), version INTEGER NOT NULL, map TEXT)")
        yield conn


def load() -> tuple[Optional[dict], int]:
    """The map, or None if there is none, and its version."""
    with _open_db() as conn:
        row = conn.execute("SELECT map, version FROM house_map").fetchone()
    return (json.loads(row[0]) if row[0] else None, row[1]) if row else (None, 0)


def save(new: Optional[HouseMap], version: int) -> int:
    """Replace version `version` of the map; None removes it. Returns the new version."""
    text = new.model_dump_json() if new else None
    with _open_db() as conn:
        conn.execute("INSERT OR IGNORE INTO house_map VALUES (1, 0, NULL)")
        if not conn.execute("UPDATE house_map SET map = ?, version = version + 1 WHERE version = ?", (text, version)).rowcount:
            raise ChangedMeanwhile
    return version + 1


def _attributes(entity: dict) -> dict:
    return entity.get("attributes") or {}


def sensors(entities: list[dict]) -> list[dict]:
    """What can go on the map and isn't on the home screen."""
    found = []
    for e in entities:
        kind, device_class = e["entity_id"].split(".", 1)[0], _attributes(e).get("device_class")
        if (kind in _ALSO or device_class in _SENSORS.get(kind, ())) and not e.get("category") and not e.get("hidden"):
            found.append({
                "id": e["entity_id"], "name": _attributes(e).get("friendly_name") or e["entity_id"], "kind": kind,
                "device_class": device_class, "room": e.get("area_name") or "", "state": e["state"],
            })
    return sorted(found, key=lambda d: (d["name"].lower(), d["id"]))


def _is_near(a: float, b: float) -> bool:
    return abs(a - b) < 0.02


def _side(opening: dict, room: dict) -> Optional[str]:
    """The side of the room that this opening is in, if any."""
    if opening["floor"] != room["floor"]:
        return None
    along_x = opening["along"] == "x"
    start, length, low, size = (("x", "w", "y", "h") if along_x else ("y", "h", "x", "w"))
    middle = (opening["start"] + opening["end"]) / 2
    if not room[start] <= middle <= room[start] + room[length]:
        return None
    if _is_near(opening["at"], room[low]):
        return "top" if along_x else "left"
    if _is_near(opening["at"], room[low] + room[size]):
        return "bottom" if along_x else "right"
    return None


def _room_at(house: dict, spot: dict) -> Optional[str]:
    inside = (r["name"] for r in house["rooms"] if r["floor"] == spot["floor"]
              and r["x"] <= spot["x"] <= r["x"] + r["w"] and r["y"] <= spot["y"] <= r["y"] + r["h"])
    return next(inside, None)


def in_words(house: dict, entities: list[dict]) -> str:
    """The map as Claude reads it."""
    def facing(side: str) -> str:
        return _COMPASS[round((house["north"] + 90 * _SIDES.index(side)) % 360 / 45) % 8]

    known = {e["entity_id"]: e for e in entities}
    inside: dict[Optional[str], list[str]] = {}
    for entity_id, spot in house["spots"].items():
        if not (entity := known.get(entity_id)):
            continue  # no longer in Home Assistant
        room, area = _room_at(house, spot), entity.get("area_name") or "no room"
        notes = [f"at {spot['x']:.1f},{spot['y']:.1f}"]
        if entity["state"] == "unavailable":
            notes.append("NOT RESPONDING")
        if (room or "").casefold() != area.casefold():
            notes.append(f"Home Assistant has it in {area}")
        inside.setdefault(room, []).append(f"  - {entity_id} {', '.join(notes)}")

    lines = [
        "Floor plan in meters, made by the user. Sizes are approximate. A device's spot is x,y on the same plan as "
        f"the rooms; x grows towards {facing('right')} and y towards {facing('bottom')}.",
    ]
    for name in dict.fromkeys(r["name"] for r in house["rooms"]):
        parts = [r for r in house["rooms"] if r["name"] == name]
        area = " and ".join(f"x {r['x']:.1f} to {r['x'] + r['w']:.1f}, y {r['y']:.1f} to {r['y'] + r['h']:.1f}" for r in parts)
        head = f"{name} ({house['floors'][parts[0]['floor']]}{', outside' if parts[0]['is_outside'] else ''}): {area}"
        opens_to, windows, outer = [], [], []
        for opening in house["openings"]:
            side = next(filter(None, (_side(opening, r) for r in parts)), None)
            if not side:
                continue
            if opening["kind"] in ("door", "counter"):
                opens_to += [r["name"] for r in house["rooms"] if r["name"] != name and _side(opening, r)]
            elif not parts[0]["is_outside"]:
                if opening["kind"] in ("window", "glass_door"):
                    windows.append(facing(side))
                if opening["kind"] != "window":
                    outer.append(f"{opening['kind'].replace('_', ' ')} facing {facing(side)}")
        stands = [
            f"{f['kind']} at {f['x'] + f['w'] / 2:.1f},{f['y'] + f['h'] / 2:.1f}" for f in house["furniture"]
            if f["kind"] in _TELLING
            and _room_at(house, {"floor": f["floor"], "x": f["x"] + f["w"] / 2, "y": f["y"] + f["h"] / 2}) == name
        ]
        for label, found in (("opens to", opens_to), ("windows facing", windows), ("", outer), ("furniture:", stands)):
            if found:
                head += f"; {label} {', '.join(dict.fromkeys(found))}".replace(";  ", "; ")
        lines += [head, *sorted(inside.pop(name, []))]
    for rest in inside.values():
        lines += ["Not in any room:", *sorted(rest)]

    # The same ones that people can put on the map
    missing = sorted({s["id"] for s in sensors(entities)} - house["spots"].keys())
    if missing:
        more = f" and {len(missing) - _MAX_LISTED} more" if len(missing) > _MAX_LISTED else ""
        lines.append(f"Sensors that aren't on the map yet: {', '.join(missing[:_MAX_LISTED])}{more}")
    return "\n".join(lines)
