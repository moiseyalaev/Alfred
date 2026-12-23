from unittest.mock import AsyncMock

import httpx
import pytest

from backend import devices, simple_commands
from backend.stopping import Stop


def entity(entity_id, name, area="", **more):
    return {"entity_id": entity_id, "state": "on", "area_name": area,
            "attributes": {"friendly_name": name, **more.pop("attributes", {})}, **more}


HOME = [
    entity("light.desk", "Desk Lamp", "Office"),
    entity("light.shelf", "Shelf", "Office"),
    entity("light.status", "Status LED", "Office", category="config"),
    entity("light.bed", "Bed", "Bedroom"),
    entity("sensor.desk", "Desk Lamp", "Office"),
    entity("lock.front", "Front Door", "Hall"),
    entity("cover.blind", "Blind", "Bedroom", attributes={"device_class": "blind"}),
    entity("cover.curtain", "Curtain", "Bedroom", attributes={"device_class": "curtain"}),
    entity("climate.one", "Radiator", "Bedroom"),
    entity("climate.two", "Heat Pump", "Bedroom"),
]


def understood(intent, targets, **slots):
    return {"match": True, "source": "builtin", "intent": {"name": intent}, "slots": slots,
            "targets": {t: {"matched": True} for t in targets}}


def call(*args, home=HOME, **slots):
    found = simple_commands._to_call(understood(*args, **slots), home)
    return found and (found[0]["entity_ids"], found[0]["service"], found[0]["data"])


def test_ignores_a_sensor_with_the_same_name():
    assert call("HassTurnOff", ["light.desk", "sensor.desk"], name="desk lamp") == (["light.desk"], "turn_off", {})


def test_turns_on_means_lock_for_a_lock():
    assert call("HassTurnOn", ["lock.front"], name="front door") == (["lock.front"], "lock", {})
    assert call("HassTurnOff", ["lock.front"], name="front door") == (["lock.front"], "unlock", {})


def test_a_room_needs_all_its_lights_but_not_a_status_led():
    both = ["light.desk", "light.shelf"]
    assert call("HassTurnOff", both, area="office", domain="light") == (both, "turn_off", {})
    assert call("HassTurnOff", ["light.desk"], area="office", domain="light") is None


def test_all_lights_needs_every_light():
    assert call("HassTurnOff", ["light.desk", "light.shelf"], domain="light") is None
    assert call("HassTurnOff", ["light.desk", "light.shelf", "light.bed"], domain="light")


def test_another_kind_of_cover_is_not_left_out():
    assert call("HassTurnOff", ["cover.blind"], area="bedroom", domain="cover", device_class="blind")


def test_two_devices_with_one_name_are_for_claude():
    twin = entity("light.desk_2", "desk lamp", "Bedroom")
    assert call("HassTurnOff", ["light.desk"], name="desk lamp", home=[*HOME, twin]) is None
    assert call("HassTurnOff", ["light.desk", "light.desk_2"], name="desk lamp", home=[*HOME, twin]) is None


def test_two_thermostats_in_a_room_are_for_claude():
    assert call("HassClimateSetTemperature", ["climate.one", "climate.two"], area="bedroom", temperature="21") is None


def test_numbers():
    assert call("HassLightSet", ["light.desk"], name="desk lamp", brightness="50")[2] == {"brightness_pct": 50}
    assert call("HassClimateSetTemperature", ["climate.one"], name="radiator", temperature="20.5")[2] == {"temperature": 20.5}
    assert call("HassLightSet", ["light.desk"], name="desk lamp", brightness="lots") is None


@pytest.mark.parametrize("slots", [{"color": "red"}, {"brightness": "50", "color": "red"}, {"brightness": "50", "floor": "attic"}])
def test_leaves_what_it_does_not_know_to_claude(slots):
    assert call("HassLightSet", ["light.desk"], name="desk lamp", **slots) is None


@pytest.mark.parametrize("change", [{"match": False}, {"source": "custom"}, {"source": "trigger"},
                                    {"intent": {"name": "HassStartTimer"}}, {"targets": {}}])
def test_needs_a_certain_match(change):
    found = {**understood("HassTurnOff", ["light.desk"], name="desk lamp"), **change}
    assert simple_commands._to_call(found, HOME) is None


@pytest.fixture
def assist(monkeypatch):
    fake = AsyncMock(return_value=understood("HassTurnOff", ["light.desk"], name="desk lamp"))
    monkeypatch.setattr(simple_commands.bridge, "understand", fake)
    monkeypatch.setattr(simple_commands.bridge, "get_entities", AsyncMock(return_value=(HOME, True)))
    return fake


def new_session(**more):
    return {"history": [], "pending_automation": None, **more}


async def answer(session, message="turn off the desk lamp", is_admin=True):
    return await simple_commands.answer(session, message, is_admin=is_admin)


@pytest.mark.asyncio
@pytest.mark.parametrize("session", [
    new_session(pending_automation={"id": "1"}),
    {"history": [{"role": "assistant", "content": [{"type": "text", "text": "Which lamp?"}]}]},
])
async def test_does_not_ask_when_the_message_may_be_about_something_else(assist, session):
    assert await answer(session) is None
    assist.assert_not_called()


@pytest.mark.asyncio
async def test_claude_answers_when_home_assistant_can_not_be_asked(assist):
    assist.side_effect = httpx.ReadTimeout("slow")
    session = new_session()
    assert await answer(session) is None
    assert session["history"] == []


@pytest.mark.asyncio
async def test_a_refused_call_leaves_no_trace_and_goes_to_claude(assist, monkeypatch):
    monkeypatch.setattr(devices, "control", AsyncMock(return_value="Nothing was changed: only an admin may."))
    session = new_session()
    assert await answer(session, is_admin=False) is None
    assert session["history"] == []
    assert devices.control.call_args.kwargs == {"is_admin": False}


@pytest.mark.asyncio
async def test_says_so_when_it_failed(assist, monkeypatch):
    monkeypatch.setattr(devices, "control", AsyncMock(
        return_value='{"ok": false, "confirmed": false, "result": "Turn off: Desk Lamp: failed."}'))
    session = new_session()
    assert await answer(session) == "Turn off: Desk Lamp: failed."
    assert [m["role"] for m in session["history"]] == ["user", "assistant", "user", "assistant"]


@pytest.mark.asyncio
async def test_stop_while_home_assistant_reads_the_command_changes_nothing(monkeypatch):
    stop = Stop()

    async def understand(_message):
        stop.press()
        return understood("HassTurnOff", ["light.desk"], name="desk lamp")

    control = AsyncMock()
    monkeypatch.setattr(simple_commands.bridge, "understand", understand)
    monkeypatch.setattr(simple_commands.bridge, "get_entities", AsyncMock(return_value=(HOME, True)))
    monkeypatch.setattr(devices, "control", control)
    session = {"history": [], "pending_automation": None}
    assert await simple_commands.answer(session, "turn off the desk lamp", is_admin=True, stop=stop) is None
    control.assert_not_awaited()
    assert session["history"] == []
