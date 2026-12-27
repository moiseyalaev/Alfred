import copy
import json
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend import devices, organize, tools

REGISTRY = {
    "floors": [{"floor_id": "ground", "name": "Ground"}],
    "areas": [{"area_id": "office", "name": "Office", "floor_id": None}, {"area_id": "bed", "name": "Bedroom", "floor_id": "ground"}],
    "devices": [
        {"id": "strip", "name": "Power Strip", "name_by_user": None, "area_id": "office"},
        {"id": "part", "name": "Part", "name_by_user": None, "area_id": None, "parent_device_id": "strip"},
        {"id": "bulb", "name": "LCT001", "name_by_user": "Old Lamp", "area_id": "office"},
        {"id": "opener", "name": "Garage opener", "name_by_user": None, "area_id": None},
    ],
    "entities": [
        {"entity_id": "switch.one", "device_id": "strip", "area_id": None, "name": None, "original_name": "One"},
        {"entity_id": "switch.two", "device_id": "strip", "area_id": "bed", "name": None, "original_name": "Two"},
        {"entity_id": "switch.part", "device_id": "part", "area_id": None, "name": None, "original_name": None},
        {"entity_id": "light.bulb", "device_id": "bulb", "area_id": "office", "name": "Desk Lamp", "original_name": None},
        {"entity_id": "switch.relay", "device_id": "opener", "area_id": None, "name": None, "original_name": None},
        {"entity_id": "switch.helper", "device_id": None, "area_id": None, "name": None, "original_name": "Router"},
        {"entity_id": "lock.front", "device_id": None, "area_id": None, "name": None, "original_name": "Front Door"},
    ],
}
NAMES = {
    "switch.one": "Power Strip One", "switch.two": "Power Strip Two", "switch.part": "Part", "light.bulb": "Desk Lamp",
    "switch.relay": "Garage opener", "switch.helper": "Router", "lock.front": "Front Door", "light.yaml": "Yaml Lamp",
}


@pytest.fixture
def bridge():
    states = [{"entity_id": i, "state": "off", "attributes": {"friendly_name": n}} for i, n in NAMES.items()]
    with patch.multiple(
        organize.bridge,
        get_registry=AsyncMock(return_value=copy.deepcopy(REGISTRY)),
        get_entities=AsyncMock(return_value=(states, True)),
        get_entity=AsyncMock(side_effect=lambda i: {"entity_id": i, "attributes": {"friendly_name": NAMES[i]}, "area_name": "Bedroom"}),
        change_registry=AsyncMock(return_value={"done": 1, "error": ""}),
    ), patch.object(organize.asyncio, "sleep", AsyncMock()):
        yield organize.bridge


async def ask(session, action, is_admin=True, read_outside_text=False, **inp):
    block = SimpleNamespace(name="organize_home", input={"action": action, **inp})
    return await tools.dispatch(block, session, False, is_admin=is_admin, read_outside_text=read_outside_text)


def sent(bridge):
    return [(c["command"], c["fields"]) for c in bridge.change_registry.await_args.args[0]]


@pytest.mark.asyncio
async def test_moves_the_whole_device_and_says_what_stays(bridge):
    result = json.loads(await ask({}, "move", entity_ids=["switch.one"], room="bedroom"))
    assert sent(bridge) == [("device_registry/update", {"device_id": "strip", "area_id": "bed"})]
    assert result["before"] == {"Power Strip One": "Office"} and "note" not in result and result["confirmed"]

    result = json.loads(await ask({}, "move", entity_ids=["switch.one"], room="Office"))
    assert "Power Strip Two (Bedroom)" in result["note"]
    assert not result["confirmed"], "the prepared reply would leave out what stayed"


@pytest.mark.asyncio
async def test_a_room_of_its_own_does_not_hold_an_entity_back(bridge):
    await ask({}, "move", entity_ids=["light.bulb"], room="Bedroom")
    assert sent(bridge) == [("device_registry/update", {"device_id": "bulb", "area_id": "bed"}),
                            ("entity_registry/update", {"entity_id": "light.bulb", "area_id": None})]


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_id,only,room,area_id", [
    ("switch.one", True, "Bedroom", "bed"), ("switch.helper", False, "Bedroom", "bed"), ("switch.helper", False, "unassigned", None)])
async def test_moves_only_the_entity(bridge, entity_id, only, room, area_id):
    await ask({}, "move", entity_ids=[entity_id], only_this_entity=only, room=room)
    assert sent(bridge) == [("entity_registry/update", {"entity_id": entity_id, "area_id": area_id})]


@pytest.mark.asyncio
async def test_a_part_was_in_the_room_of_the_whole(bridge):
    assert json.loads(await ask({}, "move", entity_ids=["switch.part"], room="Bedroom"))["before"] == {"Part": "Office"}


@pytest.mark.asyncio
async def test_renames_the_device_without_keeping_the_old_name_behind_it(bridge):
    await ask({}, "rename", entity_ids=["light.bulb"], name="  Reading\n Lamp ")
    assert sent(bridge) == [("device_registry/update", {"device_id": "bulb", "name_by_user": "Reading Lamp"}),
                            ("entity_registry/update", {"entity_id": "light.bulb", "name": None})]


@pytest.mark.asyncio
async def test_renames_one_outlet_without_the_devices_name_twice(bridge):
    await ask({}, "rename", entity_ids=["switch.one"], only_this_entity=True, name="power strip Fan")
    assert sent(bridge) == [("entity_registry/update", {"entity_id": "switch.one", "name": "Fan"})]


@pytest.mark.asyncio
@pytest.mark.parametrize("inp,why", [
    ({"action": "move", "entity_ids": ["light.gone"], "room": "Office"}, "does not exist"),
    ({"action": "move", "entity_ids": ["light.yaml"], "room": "Office"}, "Yaml Lamp"),
    ({"action": "move", "entity_ids": ["light.bulb"], "room": "Sauna"}, "Bedroom, Office"),
    ({"action": "move", "entity_ids": ["light.bulb"]}, "which room"),
    ({"action": "move", "room": "Office"}, "entity_ids"),
    ({"action": "rename", "entity_ids": ["light.bulb"], "name": " "}, "which name"),
    ({"action": "rename", "entity_ids": ["light.bulb"], "name": "x" * 101}, "longer"),
    ({"action": "rename", "entity_ids": ["light.bulb", "switch.one"], "name": "x"}, "one at a time"),
    ({"action": "create_room", "name": "office"}, "already"),
    ({"action": "create_room", "name": "Unassigned"}, "already"),
    ({"action": "create_floor", "name": "Up", "level": "1"}, "whole number"),
    ({"action": "burn"}, "no action"),
])
async def test_says_why_it_cannot(bridge, inp, why):
    result = await ask({}, **inp)
    assert result.startswith("Nothing was changed") and why in result
    bridge.change_registry.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("inp", [
    {"action": "delete_room", "room": "Office"},
    {"action": "rename", "entity_ids": ["switch.relay"], "name": "Relay"},  # would run without a yes
    {"action": "rename", "entity_ids": ["switch.relay"], "name": "Garage Lamp"},  # so would this
    {"action": "rename", "entity_ids": ["switch.helper"], "name": "Plug"},  # members could switch it
    {"action": "move", "entity_ids": ["light.bulb"], "room": "Bedroom", "read_outside_text": True},
])
async def test_waits_for_a_yes(bridge, inp):
    session = {}
    assert "NOT done yet" in await ask(session, **inp)
    bridge.change_registry.assert_not_awaited()
    assert await devices.answer_pending(session, "yes", None)
    bridge.change_registry.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_id,name", [("switch.relay", "Garage Door Relay"), ("lock.front", "Back Entrance")])
async def test_a_name_that_changes_no_rule_needs_no_yes(bridge, entity_id, name):
    await ask({}, "rename", entity_ids=[entity_id], name=name)
    bridge.change_registry.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("session,is_admin", [({}, False), ({"spoken": True}, True)])
async def test_is_for_admins_in_the_app(bridge, session, is_admin):
    assert "Nothing was changed" in await ask(session, "move", is_admin=is_admin, entity_ids=["light.bulb"], room="Bedroom")
    bridge.change_registry.assert_not_awaited()
    assert "organize_home" not in {t["name"] for t in tools.MEMBER_TOOLS}
    assert "organize_home" in {t["name"] for t in tools.CHAT_TOOLS}


@pytest.mark.asyncio
async def test_does_not_confirm_a_name_that_came_out_differently(bridge):
    result = json.loads(await ask({}, "rename", entity_ids=["switch.one"], name="Bench"))
    assert result["ok"] and not result["confirmed"]
    assert result["now"][0]["name"] == "Power Strip One"
    call = {"name": "organize_home", "input": {"reply": "Done."}}
    assert devices.finished_reply([call], [json.dumps(result)]) is None
    assert devices.finished_reply([call], [json.dumps({**result, "confirmed": True})]) == "Done."


@pytest.mark.asyncio
async def test_reports_what_home_assistant_refused(bridge):
    bridge.change_registry.return_value = {"done": 1, "error": "Area not found"}
    session = {}
    result = json.loads(await ask(session, "move", entity_ids=["light.bulb"], room="Bedroom"))
    assert not result["ok"] and "1 of 2" in result["result"] and "Area not found" in result["result"]
    assert devices.drain_events(session)[0]["device_action"]["ok"] is False
    bridge.change_registry.side_effect = httpx.ReadTimeout("")
    assert "may or may not" in await ask(session, "move", entity_ids=["light.bulb"], room="Bedroom")


@pytest.mark.asyncio
async def test_a_yes_from_the_home_screen_works_too(bridge):
    session = {}
    await ask(session, "delete_room", room="Office")
    assert time.time() - session["pending_action"]["created_at"] < 60
    assert await devices.run(session["pending_action"]["calls"][0]) == ""


def test_finds_devices_by_maker_and_without_a_room():
    home = [
        {"entity_id": "light.a", "state": "on", "attributes": {"friendly_name": "A"}, "manufacturer": "Signify", "device_name": "LCT001"},
        {"entity_id": "light.b", "state": "on", "attributes": {"friendly_name": "B"}, "area_name": "Office", "hidden": True},
    ]
    assert tools._find_entities(home, "unassigned signify")["entities"][0] == {
        "entity_id": "light.a", "name": "A", "area": "", "state": "on", "device": "LCT001"}
    assert tools._find_entities(home, "office")["entities"][0]["hidden"]
