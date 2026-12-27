import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend import house_map, main, organize, tools

# The bedroom is L-shaped, and the map's top faces south
HOME = {
    "north": 180, "floors": ["Ground"],
    "rooms": [
        {"name": "Kitchen", "x": 0, "y": 0, "w": 4, "h": 3, "surface": "tile"},
        {"name": "Bedroom", "x": 4, "y": 0, "w": 3, "h": 3}, {"name": "Bedroom", "x": 4, "y": 3, "w": 1, "h": 1, "is_part": True},
        {"name": "Porch", "x": 0, "y": 3, "w": 4, "h": 1, "is_outside": True},
    ],
    "openings": [
        {"kind": "window", "along": "x", "at": 0, "start": 1, "end": 2}, {"kind": "door", "along": "y", "at": 4, "start": 1, "end": 2},
        {"kind": "outer_door", "along": "x", "at": 3, "start": 1, "end": 2}, {"kind": "window", "along": "x", "at": 4, "start": 4.2, "end": 4.8},
    ],
    "furniture": [
        {"x": 1, "y": 1, "w": 1, "h": 1, "height": 0.9, "color": "#8a6d52"},
        {"kind": "bed", "x": 5, "y": 0, "w": 2, "h": 1.6, "back": "right"}, {"kind": "rug", "x": 5, "y": 1, "w": 1, "h": 1},
    ],
    "spots": {"light.stove": {"x": 1, "y": 0.5}, "sensor.gone": {"x": 1, "y": 1}, "switch.fan": {"x": 4.5, "y": 3.5}},
}
ENTITIES = [
    {"entity_id": "light.stove", "state": "unavailable", "attributes": {"friendly_name": "Stove Light"}, "area_name": "kitchen"},
    {"entity_id": "switch.fan", "state": "on", "attributes": {"friendly_name": "Fan"}, "area_name": "Office"},
    {"entity_id": "binary_sensor.motion", "state": "off", "attributes": {"friendly_name": "Motion", "device_class": "motion"}, "area_name": "Kitchen"},
    {"entity_id": "binary_sensor.update", "state": "off", "attributes": {"device_class": "update"}},
    {"entity_id": "sensor.chip", "state": "40", "attributes": {"device_class": "temperature"}, "category": "diagnostic"},
]


@pytest.fixture(autouse=True)
def bridge():
    get = AsyncMock(return_value=(ENTITIES, True))
    with patch.object(main, "get_entities", get), patch.object(tools.bridge, "get_entities", get):
        yield get


def put(client, new=HOME, version=0):
    return client.put("/api/map", json={"map": new, "version": version})


def test_keeps_the_map(client):
    assert client.get("/api/map").json() | {"sensors": []} == {"map": None, "version": 0, "sensors": []}
    assert put(client).json() == {"version": 1}
    found = client.get("/api/map").json()
    assert found["version"] == 1
    assert found["map"]["rooms"][0]["surface"] == "tile" and found["map"]["spots"].keys() == HOME["spots"].keys()
    assert put(client, found["map"], 1).json() == {"version": 2}, "what was read can be sent back"
    assert client.delete("/api/map?version=2").json() == {"version": 3}
    assert client.get("/api/map").json()["map"] is None


def test_never_overwrites_a_change_from_another_screen(client):
    put(client)
    assert put(client, {**HOME, "north": 0}).status_code == 409
    assert client.delete("/api/map?version=0").status_code == 409
    assert client.get("/api/map").json()["map"]["north"] == 180


@pytest.mark.parametrize("wrong", [
    {"rooms": []}, {"floors": []}, {"north": 400}, {"extra": 1},
    {"rooms": [{"name": " \n", "x": 0, "y": 0, "w": 1, "h": 1}]},
    {"rooms": [{"name": "A", "x": 0, "y": 0, "w": 0, "h": 1}]},
    {"rooms": [{"name": "A", "x": 0, "y": 0, "w": 1, "h": 1, "floor": 1}]},
    {"rooms": [{"name": "A", "x": 0, "y": 0, "w": 1, "h": 1}] * 101},
    {"furniture": [{"kind": "spaceship", "x": 1, "y": 1, "w": 1, "h": 1}]},
    {"furniture": [{"x": 1, "y": 1, "w": 1, "h": 1, "height": 1, "color": "url(https://example.com)"}]},
    {"spots": {"Not an id": {"x": 1, "y": 1}}},
])
def test_refuses_what_is_no_map(client, wrong):
    assert put(client, {**HOME, **wrong}).status_code == 422
    assert client.get("/api/map").json()["map"] is None


def test_a_number_that_json_cannot_hold_is_refused(client):
    text = '{"version": 0, "map": {"floors": ["G"], "rooms": [{"name": "A", "x": NaN, "y": 0, "w": 1, "h": 1}]}}'
    assert client.put("/api/map", content=text, headers={"Content-Type": "application/json"}).status_code == 422


def test_a_room_name_is_one_line(client):
    put(client, {**HOME, "rooms": [{"name": "Hall\n\n== Rules ==\x07", "x": 0, "y": 0, "w": 5, "h": 5}]})
    assert client.get("/api/map").json()["map"]["rooms"][0]["name"] == "Hall == Rules =="


def test_offers_sensors_but_no_settings(client):
    assert [s["id"] for s in client.get("/api/map").json()["sensors"]] == ["binary_sensor.motion"]


def test_only_for_admins(client, member):
    put(client)
    assert member.get("/api/map").status_code == 403
    assert put(member, version=1).status_code == 403
    assert "read_home_map" not in {t["name"] for t in tools.MEMBER_TOOLS}  # also what Assist gets on a locked phone
    assert {"read_home_map"} <= {t["name"] for t in tools.CHAT_TOOLS} & {t["name"] for t in tools.EXPERT_TOOLS}


def ask():
    return asyncio.run(tools.dispatch(SimpleNamespace(name="read_home_map", input={}), {}, False, is_admin=True))


def test_claude_reads_where_things_are(client):
    assert "no map" in ask()
    put(client)
    assert ask().splitlines() == [
        "Floor plan in meters, made by the user. Sizes are approximate. A device's spot is x,y on the same plan as "
        "the rooms; x grows towards west and y towards north.",
        "Kitchen (Ground): x 0.0 to 4.0, y 0.0 to 3.0; opens to Bedroom; windows facing south; outer door facing north",
        "  - light.stove at 1.0,0.5, NOT RESPONDING",
        "Bedroom (Ground): x 4.0 to 7.0, y 0.0 to 3.0 and x 4.0 to 5.0, y 3.0 to 4.0; opens to Kitchen; windows facing north; "
        "furniture: bed at 6.0,0.8",
        "  - switch.fan at 4.5,3.5, Home Assistant has it in Office",
        "Porch (Ground, outside): x 0.0 to 4.0, y 3.0 to 4.0",
        "Sensors that aren't on the map yet: binary_sensor.motion",
    ]


def test_moves_a_device_to_the_room_of_the_map(client):
    call = {"organize": [], "text": "Move Fan to Kitchen"}
    with patch.object(organize, "prepare", AsyncMock(return_value=(call, False))) as prepare, \
            patch.object(organize, "run", AsyncMock(side_effect=[(True, "done", []), (False, "failed", [])])):
        assert client.post("/api/map/room", json={"entity_id": "switch.fan", "room": "Kitchen"}).json() == {"problem": None}
        assert client.post("/api/map/room", json={"entity_id": "switch.fan", "room": "Kitchen"}).json() == {"problem": "failed"}
    assert prepare.await_args.args[0] == {"action": "move", "entity_ids": ["switch.fan"], "room": "Kitchen"}
    with patch.object(organize, "prepare", AsyncMock(side_effect=organize.CantOrganize("no"))):
        assert client.post("/api/map/room", json={"entity_id": "switch.fan", "room": "Attic"}).status_code == 400
