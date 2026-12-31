"""Every kind of device Alfred controls: does it get the command, and does he say so when it doesn't follow?

One device of each kind, from home/custom_components/virtual_devices, in a home of their own.
"""
from concurrent.futures import ThreadPoolExecutor

import pytest

from evals.conftest import Chat
from evals.fake_claude import FakeClaude
from evals.sandbox import Sandbox

# (entity id, service) -> state in the end
PRESSES = {
    ("light.test_lamp", "turn_on"): "on",
    ("switch.test_pump", "turn_on"): "on",
    ("fan.test_fan", "turn_on"): "on",
    ("humidifier.test_humidifier", "turn_on"): "on",
    ("lock.test_lock", "lock"): "locked",
    ("cover.test_blind", "close_cover"): "closed",
    ("climate.test_radiator", "turn_on"): "heat",
    ("media_player.test_speaker", "media_play"): "playing",
}
BEFORE = {
    "light.test_lamp": "off", "switch.test_pump": "off", "fan.test_fan": "off", "humidifier.test_humidifier": "off",
    "lock.test_lock": "unlocked", "cover.test_blind": "open",
    "climate.test_radiator": "off", "media_player.test_speaker": "off",
}


@pytest.fixture(scope="module")
def place(claude):
    if not isinstance(claude, FakeClaude):
        pytest.skip("nothing here depends on the model")
    with Sandbox(backend_env={"ANTHROPIC_BASE_URL": claude.url, "ANTHROPIC_API_KEY": "fake"}, every_device=True) as running:
        yield running


@pytest.fixture
def listens(place):
    """Say how all of them listen, from here on."""
    place.call("virtual_devices.put_back")
    yield lambda mode, seconds=0: place.call("virtual_devices.set_mode", mode=mode, seconds=seconds)
    place.call("virtual_devices.put_back")


def press(place, entity_id: str, service: str, data: dict | None = None) -> str | None:
    """Use a control on the home screen, with a yes if it asks, and return what it says went wrong."""
    body = {"entity_ids": [entity_id], "service": service, "data": data or {}}
    answer = place.app.post("/api/devices", json=body).raise_for_status().json()
    if "confirm" in answer:
        answer = place.app.post("/api/confirm", json={"id": answer["confirm"]["id"]}).raise_for_status().json()
    return answer["problem"]


def press_all(place) -> dict[str, str | None]:
    # At the same time, because each one may take seconds
    with ThreadPoolExecutor(len(PRESSES)) as pool:
        return dict(zip((i for i, _ in PRESSES), pool.map(lambda p: press(place, *p), PRESSES)))


def shown(place) -> dict[str, str]:
    rooms = place.app.get("/api/home").raise_for_status().json()["rooms"]
    return {d["id"]: d["state"] for r in rooms for d in r["devices"]}


@pytest.mark.parametrize("mode, seconds", [("now", 0), ("late", 2.5)])
def test_every_device_follows_and_shows_it(place, listens, mode, seconds):
    listens(mode, seconds)
    assert press_all(place) == dict.fromkeys(BEFORE)
    end = {i: state for (i, _), state in PRESSES.items()}
    assert {i: place.state(i)["state"] for i in end} == end
    assert shown(place).items() >= end.items()


def test_every_device_that_does_not_follow_is_reported(place, listens):
    listens("never")
    with ThreadPoolExecutor(1) as pool:
        heat = pool.submit(press, place, "climate.test_radiator", "set_temperature", {"temperature": 25})
        problems = press_all(place)
    assert "is still set to 20°" in heat.result()
    assert {i: (p or "").rsplit(" still reports ", 1)[-1] for i, p in problems.items()} == {
        i: f"{state}." for i, state in BEFORE.items()}
    assert shown(place).items() >= BEFORE.items()


def test_a_group_names_its_lamps(place):
    """The page shows them off together, because a room of lamps reports later than its switch is pressed."""
    rooms = place.app.get("/api/home").raise_for_status().json()["rooms"]
    members = {d["id"]: d["members"] for r in rooms for d in r["devices"]}
    assert sorted(members["light.test_room"]) == ["light.test_lamp", "light.test_spotlight"]
    assert members["light.test_lamp"] == []


def test_a_refusal_is_passed_on(place, listens):
    listens("refuses")
    assert all("The device said no" in (p or "") for p in press_all(place).values())


def test_on_its_way_is_no_failure(place, listens):
    listens("moving", 4)
    assert press(place, "cover.test_blind", "close_cover") is None
    assert press(place, "lock.test_lock", "lock") is None
    now = shown(place)
    assert (now["cover.test_blind"], now["lock.test_lock"]) == ("closing", "locking")


def test_the_temperature(place, listens):
    assert press(place, "climate.test_radiator", "set_temperature", {"temperature": 23}) is None
    assert place.state("climate.test_radiator")["attributes"]["temperature"] == 23


def test_a_valve(place, listens):
    """Apart from the others, because one person is asked only one thing at a time."""
    listens("late", 2)
    assert press(place, "valve.test_valve", "close_valve") is None
    assert shown(place)["valve.test_valve"] == "closed"


def test_the_chat_says_what_did_not_follow(place, listens, claude):
    listens("never")
    claude.script, claude.errors = [
        [("control_device", {"entity_ids": ["lock.test_lock"], "service": "lock"})], ["Shall I lock it?"]], []
    chat = Chat(place)
    chat.say("lock up")
    assert "Test Lock still reports unlocked" in chat.say("yes")
    assert not claude.errors and not claude.script
