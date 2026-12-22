"""What people who aren't admins may not use or see."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend import admin_only, devices, tools


def entity(entity_id, state="off", /, **attributes):
    return {"entity_id": entity_id, "state": state, "attributes": attributes}


HOME = {e["entity_id"]: e for e in [
    entity("light.desk"),
    entity("light.all", entity_id=["light.desk", "light.server_rack"]),
    entity("light.server_rack"),
    {**entity("switch.switch_3"), "registry_id": "abc"},
    entity("switch.fan"),
    entity("switch.kitchen", friendly_name="Fridge"),
    entity("switch.camera_light"),
    entity("fan.bathroom_heater"),
    entity("climate.hall"),
    entity("cover.skylight", device_class="window"),
    entity("cover.blind", device_class="blind"),
    entity("scene.warm", entity_id=["light.desk", "climate.hall"]),
    entity("scene.read", entity_id=["light.desk"]),
    entity("group.plugs", entity_id=["group.inner"]),
    entity("group.inner", entity_id=["switch.switch_3", "group.plugs"]),
    entity("group.family", "home", entity_id=["person.mia"]),
    entity("person.mia", "home"),
    entity("camera.porch"),
    entity("sensor.mias_phone_geocoded_location", "Main Street 1"),
    entity("sensor.temperature", "21"),
    entity("media_player.tv"),
    entity("media_player.office", group_members=["media_player.office", "media_player.nursery"]),
    entity("media_player.nursery"),
    entity("switch.wi_fi_plug"),
    entity("switch.corner", friendly_name="Wi-Fi extender"),
    entity("scene.made_by_a_hub"),
    entity("image.doorbell"),
    entity("automation.arrival", "on"),
    entity("sensor.pixel_wi_fi_connection", "Work"),
    entity("sensor.pixel_public_ip_address", "203.0.113.7"),
    entity("sensor.home_pixel_distance", "1200", device_class="distance"),
    entity("sensor.home_pixel_direction_of_travel", "towards"),
    entity("script.any"),
]}


def refused(entity_id, script=None, /, **data):
    return admin_only.is_refused([entity_id], data, HOME, True, script)


@pytest.mark.parametrize("entity_id", [
    "switch.kitchen", "fan.bathroom_heater", "climate.hall", "cover.skylight", "scene.warm", "water_heater.new",
    "switch.wi_fi_plug", "switch.corner", "scene.made_by_a_hub",
])
def test_recognized_by_kind_or_name(entity_id):
    assert refused(entity_id)


@pytest.mark.parametrize("entity_id", [
    "light.desk", "light.all", "switch.switch_3", "switch.fan", "switch.camera_light", "cover.blind", "scene.read",
])
def test_ordinary_devices(entity_id):
    assert not refused(entity_id)


def test_a_marked_device_is_refused_also_inside_groups():
    admin_only.mark("switch.switch_3", "abc")
    admin_only.mark("light.server_rack", None)
    assert refused("switch.switch_3") and refused("group.plugs") and refused("light.all")
    assert not refused("switch.fan")
    admin_only.unmark("switch.switch_3", "abc")
    assert not refused("switch.switch_3")


def test_a_marked_speaker_does_not_play_along():
    assert not refused("media_player.office")
    admin_only.mark("media_player.nursery", None)
    assert refused("media_player.office")


def test_marks_hold_while_new_names_are_unknown():
    everything = list(HOME.values())
    assert admin_only.visible(everything, False) and not admin_only.is_refused(["light.desk"], {}, HOME, False)
    admin_only.mark("switch.old_name", "abc")
    assert admin_only.visible(everything, False) == []
    assert admin_only.is_refused(["light.desk"], {}, HOME, False)


def test_a_mark_survives_a_new_name():
    admin_only.mark("switch.old_name", "abc")
    assert refused("switch.switch_3")
    admin_only.unmark("switch.switch_3", "abc")
    assert admin_only.marks() == set()


def test_a_camera_on_the_tv():
    assert refused("media_player.tv", media_content_id="media-source://camera/camera.porch")
    assert refused("media_player.tv", media_content_id="media-source://image/image.doorbell")
    assert not refused("media_player.tv", media_content_id="https://example.com/image.png")


@pytest.mark.parametrize("step", [
    {"action": "climate.set_temperature", "data": {"temperature": 30}},
    {"action": "switch.turn_off", "target": {"entity_id": "switch.switch_3"}},
    {"action": "switch.turn_off", "entity_id": "switch.fan, switch.switch_3"},
    {"service": "switch.turn_off", "data": {"entity_id": ["group.plugs"]}},
    {"if": [], "then": [{"action": "switch.turn_off", "target": {"entity_id": "switch.kitchen"}}]},
    {"action": "media_player.join", "target": {"entity_id": "media_player.tv"}, "data": {"group_members": ["switch.switch_3"]}},
    # Can't tell what these reach
    {"action": "light.turn_off", "target": {"area_id": "kitchen"}},
    {"action": "light.turn_off", "target": {"label_id": ["x"]}},
    {"action": "light.turn_off", "target": {"entity_id": "all"}},
    {"action": "light.turn_off", "target": {"entity_id": "{{ x }}"}},
    {"action": "light.turn_off", "target": {"entity_id": ["light.desk", "{{ x }}"]}},
    {"action": "light.turn_off", "target": {"entity_id": "0123456789abcdef"}},
    {"action": "light.turn_off", "target": "{{ x }}"},
    {"action": "light.turn_off", "data": "{{ x }}"},
])
def test_scripts_that_may_reach_one(step):
    admin_only.mark("switch.switch_3", None)
    assert refused("script.any", [[step]])


def test_an_ordinary_script():
    admin_only.mark("switch.switch_3", None)
    assert not refused("script.any", [[
        {"action": "light.turn_on", "target": {"entity_id": ["light.desk"]}, "data": {"brightness_pct": 30}},
        {"delay": "00:00:05"},
        {"action": "notify.notify", "data": {"message": "It is {{ states('sensor.temperature') }}"}},
    ]])


def test_what_is_not_shown():
    admin_only.mark("switch.switch_3", None)
    shown = {e["entity_id"] for e in admin_only.visible(list(HOME.values()), True)}
    assert HOME.keys() - shown == {
        "switch.switch_3", "group.plugs", "group.inner", "group.family", "person.mia", "camera.porch",
        "sensor.mias_phone_geocoded_location", "image.doorbell", "automation.arrival",
        "sensor.pixel_wi_fi_connection", "sensor.pixel_public_ip_address", "sensor.home_pixel_distance", "sensor.home_pixel_direction_of_travel",
    }


async def use(name, *, is_admin=False, **inp):
    block = SimpleNamespace(name=name, input=inp, id="t")
    return await tools.dispatch(block, {}, False, is_admin=is_admin)


@pytest.fixture
def bridge():
    changes = [{"when": "2026-12-22T10:00:00+00:00", "entity_id": "light.desk", "state": "on",
                "context_entity_id": "automation.x", "context_source": "state of Mia"}]
    with patch.multiple(
        tools.bridge,
        get_entities=AsyncMock(return_value=(list(HOME.values()), True)),
        get_entity=AsyncMock(side_effect=HOME.get),
        get_history=AsyncMock(return_value=[]),
        get_logbook=AsyncMock(return_value=changes),
        call_service=AsyncMock(return_value=[]),
    ):
        yield tools.bridge


@pytest.mark.asyncio
async def test_tools_tell_members_nothing_hidden(bridge):
    for tool in ("get_history", "get_activity"):
        assert "only an admin" in await use(tool, entity_ids=["light.desk", "person.mia"])
        assert "only an admin" in await use(tool, entity_ids=["automation.arrival"])
    assert "only an admin" in await use("get_entity_details", entity_id="camera.porch")
    bridge.get_history.assert_not_awaited()
    assert json.loads(await use("find_entities", query="", domain="person"))["entities"] == []
    assert "Mia" not in await use("get_activity", entity_ids=["light.desk"])
    assert "Mia" in await use("get_activity", is_admin=True, entity_ids=["light.desk"])
    assert "home" in await use("get_entity_details", is_admin=True, entity_id="person.mia")


@pytest.mark.asyncio
async def test_thermostats_are_for_admins_and_need_no_yes(bridge):
    call = {"entity_ids": ["climate.hall"], "service": "set_temperature", "data": {"temperature": 21}}
    assert "only an admin" in await use("control_device", **call)
    bridge.call_service.assert_not_awaited()
    assert json.loads(await use("control_device", is_admin=True, **call))["ok"]


@pytest.mark.asyncio
async def test_refused_when_the_home_cannot_be_read(bridge):
    bridge.get_entities.side_effect = devices.httpx.ConnectError("down")
    assert "only an admin" in await use("control_device", entity_ids=["light.desk"], service="turn_on")


def test_marking_over_the_api(client, member):
    with patch("backend.main.get_entities", AsyncMock(return_value=(list(HOME.values()), True))), \
         patch("backend.main.get_entity", AsyncMock(side_effect=HOME.get)):
        assert member.put("/api/admin-only/switch.switch_3", json={"admin_only": False}).status_code == 403
        assert client.put("/api/admin-only/switch.switch_3", json={"admin_only": True}).status_code == 200
        listed = {d["entity_id"]: d for d in client.get("/api/admin-only").json()["devices"]}
    assert listed["switch.switch_3"]["marked"] and not listed["switch.switch_3"]["always"]
    assert listed["climate.hall"]["always"] and not listed["light.desk"]["always"]
    assert admin_only.marks() == {"switch.switch_3", "abc"}
