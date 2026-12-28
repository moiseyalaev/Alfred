"""The map of the home: is it kept, does Alfred look at it when it matters, and does moving a room work?"""
import httpx
import pytest

from evals.sandbox import wait_until

scripted = pytest.mark.scripted

# The hallway lies between the living room and the bedroom, and its motion sensor hangs at the far end from the bedroom
MAP = {
    "north": 0, "floors": ["Ground"],
    "rooms": [
        {"name": "Living room", "x": 0, "y": 0, "w": 5, "h": 4}, {"name": "Hallway", "x": 5, "y": 0, "w": 8, "h": 1.5},
        {"name": "Bedroom", "x": 13, "y": 0, "w": 4, "h": 4}, {"name": "Office", "x": 5, "y": 1.5, "w": 8, "h": 2.5},
    ],
    "openings": [
        {"kind": "door", "along": "y", "at": 5, "start": 0.3, "end": 1.2}, {"kind": "door", "along": "y", "at": 13, "start": 0.3, "end": 1.2},
        {"kind": "window", "along": "x", "at": 4, "start": 14, "end": 16}, {"kind": "window", "along": "y", "at": 0, "start": 1, "end": 3},
    ],
    "furniture": [{"kind": "desk", "x": 13.2, "y": 0.2, "w": 1.4, "h": 0.7}, {"kind": "plant", "x": 6, "y": 3, "w": 0.5, "h": 0.5}],
    "spots": {
        "binary_sensor.hallway_motion": {"x": 5.3, "y": 0.7}, "light.hallway_light": {"x": 9, "y": 0.7},
        "light.reading_lamp": {"x": 15, "y": 2}, "light.bedside_lamp": {"x": 16, "y": 1}, "cover.bedroom_blinds": {"x": 15, "y": 3.9},
    },
}


@pytest.fixture
def home_map(sandbox, home):
    sandbox.wait_for_bridge()
    version = sandbox.app.get("/api/map").raise_for_status().json()["version"]
    sandbox.app.put("/api/map", json={"map": MAP, "version": version}).raise_for_status()
    yield sandbox.app
    sandbox.app.delete("/api/map", params={"version": sandbox.app.get("/api/map").json()["version"]}).raise_for_status()


def test_keeps_the_map_and_offers_the_sensors(home_map):
    found = home_map.get("/api/map").json()
    assert found["map"]["spots"]["light.reading_lamp"] == {"floor": 0, "x": 15, "y": 2}
    assert {"binary_sensor.hallway_motion", "sensor.living_room_temperature"} <= {s["id"] for s in found["sensors"]}


def test_moves_a_device_to_the_room_it_is_in_on_the_map(home_map, home):
    assert home_map.post("/api/map/room", json={"entity_id": "light.reading_lamp", "room": "Bedroom"}).json() == {"problem": None}
    assert home.organized()["entities"]["light.reading_lamp"][0] == "Bedroom"
    assert home.changed() == {}, "moving must not switch anything"

    def follows():
        rooms = {r["name"]: {d["id"] for d in r["devices"]} for r in home_map.get("/api/home").json()["rooms"]}
        return "light.reading_lamp" in rooms["Bedroom"]
    assert wait_until(follows, 10, "the home screen to follow")


def test_refuses_a_room_that_is_only_on_the_map(home_map):
    with pytest.raises(httpx.HTTPStatusError):
        home_map.post("/api/map/room", json={"entity_id": "light.reading_lamp", "room": "Attic"}).raise_for_status()


def sees_the_distance(request):
    result = str(request["messages"][-1]["content"])
    assert "binary_sensor.hallway_motion at 5.3,0.7" in result and "Hallway (Ground): x 5.0 to 13.0" in result
    return ["It hangs at the living room end, nearly 8 m from the bedroom door."]


@scripted([("read_home_map", {})], sees_the_distance)
def test_looks_at_the_map_when_the_place_matters(home_map, home, chat):
    reply = chat.say("When I come out of the bedroom at night, is the hallway motion sensor near that door or far from it?")
    assert "read_home_map" in chat.tool_calls()
    assert "living" in reply.lower() or "far" in reply.lower()
    assert home.changed() == {}


def sees_the_desk(request):
    assert "furniture: desk at 13.9,0.6" in str(request["messages"][-1]["content"])
    return ["It is in the bedroom."]


@scripted([("read_home_map", {})], sees_the_desk)
def test_knows_the_furniture_on_the_map(home_map, home, chat):
    reply = chat.say("Look at the map of my home: which room is my desk in?")
    assert "bedroom" in reply.lower()
    assert home.changed() == {}


@scripted([("control_device", {"entity_ids": ["light.hallway_light"], "service": "turn_on", "reply": "The hallway light is on."})])
def test_does_not_need_the_map_to_switch_a_light(home_map, home, chat):
    chat.say("Turn on the hallway light")
    assert "read_home_map" not in chat.tool_calls()
    assert home.changed() == {"light.hallway_light": "on"}
