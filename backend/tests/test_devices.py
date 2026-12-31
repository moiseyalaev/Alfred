import json
import re
import time
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend.tests.conftest import OWNER
from backend import devices, expected as expectations, session as session_module

ENTITIES = {
    "light.desk": {"state": "off", "attributes": {"friendly_name": "Desk Lamp"}},
    "light.dead": {"state": "unavailable", "attributes": {"friendly_name": "Dead Lamp"}},
    "light.garage": {"state": "off", "attributes": {"friendly_name": "Garage Light"}},
    "lock.front": {"state": "locked", "attributes": {"friendly_name": "Front Door"}},
    "cover.blind": {"state": "open", "attributes": {"device_class": "blind"}},
    "cover.garage": {"state": "closed", "attributes": {"device_class": "garage"}},
    "switch.relay_1": {"state": "off", "attributes": {"friendly_name": "Garage opener"}},
    "input_button.open_doors": {"state": "unknown", "attributes": {}},
    "switch.fan": {"state": "off", "attributes": {"friendly_name": "Fan"}},
    "switch.all": {"state": "off", "attributes": {"entity_id": ["switch.fan", "switch.relay_1"]}},
    "scene.movie": {"state": "unknown", "attributes": {"entity_id": ["light.desk"]}},
    "scene.arrive": {"state": "unknown", "attributes": {"entity_id": ["light.desk", "lock.front"]}},
    "script.dim": {"state": "off", "attributes": {}},
    "script.arrive": {"state": "off", "attributes": {}},
    "script.unreadable": {"state": "off", "attributes": {}},
    "automation.night": {"state": "on", "attributes": {"id": "1"}},
}
SCRIPTS = {
    "dim": {"alias": "Dim", "sequence": [{"action": "light.turn_on", "target": {"entity_id": "light.desk"}}]},
    "arrive": {"alias": "Arrive", "sequence": [{"action": "lock.unlock", "target": {"area_id": "hall"}}]},
}


def not_found():
    request = httpx.Request("GET", "http://bridge")
    return httpx.HTTPStatusError("404", request=request, response=httpx.Response(404, request=request))


@pytest.fixture
def bridge():
    async def get_entity(entity_id):
        if entity_id not in ENTITIES:
            raise not_found()
        return {"entity_id": entity_id, **ENTITIES[entity_id]}

    async def get_script_config(script_id):
        if script_id not in SCRIPTS:
            raise not_found()
        return SCRIPTS[script_id]

    async def call_service(domain, service, ids, data, expected):
        state = {"turn_on": "on", "turn_off": "off", "unlock": "unlocked"}.get(service, "unknown")
        return [{"entity_id": i, "state": state, "attributes": ENTITIES[i]["attributes"]} for i in ids]

    with patch.multiple(
        devices.bridge,
        get_entity=get_entity,
        get_entities=AsyncMock(side_effect=lambda: ([{"entity_id": i, **e} for i, e in ENTITIES.items()], True)),
        get_script_config=get_script_config,
        get_automation_config=AsyncMock(return_value={"actions": [{"action": "light.turn_off"}]}),
        call_service=AsyncMock(side_effect=call_service),
    ):
        yield devices.bridge


async def control(session, entity_id, service, data=None, is_admin=True):
    return await devices.control({"entity_ids": [entity_id], "service": service, "data": data or {}}, session, is_admin=is_admin)


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_id,service", [
    ("light.desk", "turn_on"),
    ("light.garage", "turn_on"),
    ("cover.blind", "close_cover"),
    ("switch.fan", "turn_on"),
    ("scene.movie", "turn_on"),
    ("script.dim", "turn_on"),
    ("automation.night", "trigger"),
    ("automation.night", "turn_off"),
])
async def test_ordinary_actions_run_at_once(bridge, entity_id, service):
    session = {}
    await control(session, entity_id, service)
    bridge.call_service.assert_awaited_once()
    assert "pending_action" not in session
    assert "device_action" in devices.drain_events(session)[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_id,service", [
    ("lock.front", "unlock"),
    ("cover.garage", "open_cover"),
    ("switch.relay_1", "turn_on"),
    ("input_button.open_doors", "press"),
    ("switch.all", "turn_on"),
    ("scene.arrive", "turn_on"),
    ("script.arrive", "turn_on"),
    ("script.unreadable", "turn_on"),
])
async def test_risky_actions_wait_for_confirmation(bridge, entity_id, service):
    session = {}
    result = await control(session, entity_id, service)
    bridge.call_service.assert_not_awaited()
    assert result.startswith("NOT done yet")
    assert session["pending_action"]["calls"][0]["entity_ids"] == [entity_id]


@pytest.mark.parametrize("step", [
    {"action": "automation.trigger", "target": {"entity_id": "automation.let_me_in"}},
    {"event": "let_me_in"},
    {"if": [], "then": [{"service": "mqtt.publish", "data": {"topic": "x"}}]},
    {"action": "{{ what }}"},
    {"action": "switch.turn_on", "target": {"entity_id": "switch.front_door_relay"}},
    {"action": "switch.turn_on", "target": {"area_id": "hall"}},
])
def test_steps_that_could_open_something(step):
    assert devices._step_is_risky([{"delay": 1}, step])


@pytest.mark.parametrize("step", [
    {"action": "light.turn_off", "target": {"area_id": "hall"}},
    {"action": "switch.turn_on", "target": {"entity_id": ["switch.fan", "switch.door_light"]}},
    {"wait_for_trigger": [{"trigger": "sun", "event": "sunset"}]},
    {"action": "notify.phone", "data": {"message": "The door is open"}},
])
def test_ordinary_steps(step):
    assert not devices._step_is_risky([step])


@pytest.mark.asyncio
async def test_script_variables_need_confirmation(bridge):
    session = {}
    await control(session, "script.dim", "turn_on", {"variables": {"target": "lock.front"}})
    bridge.call_service.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("call", [
    {"entity_ids": ["light.desk"], "service": "turn_on", "data": {"entity_id": "lock.front"}},
    {"entity_ids": ["light.desk"], "service": "turn_on", "data": {"area_id": "hall"}},
    {"entity_ids": ["light.desk", "switch.fan"], "service": "turn_on"},
    {"entity_ids": ["scene.movie"], "service": "apply", "data": {"entities": {"lock.front": "unlocked"}}},
    {"entity_ids": ["light.nope"], "service": "turn_on"},
    {"entity_ids": ["light.dead"], "service": "turn_on"},
    {"entity_ids": ["all"], "service": "turn_on"},
    {"entity_ids": "light.desk", "service": "turn_on"},
    {},
])
async def test_refused_calls_change_nothing(bridge, call):
    session = {}
    result = await devices.control(call, session, is_admin=True)
    assert "Nothing was changed" in result
    bridge.call_service.assert_not_awaited()
    assert "pending_action" not in session


@pytest.mark.asyncio
async def test_reports_device_that_did_not_change(bridge):
    bridge.call_service.side_effect = None
    bridge.call_service.return_value = [{"entity_id": "light.desk", **ENTITIES["light.desk"]}]
    session = {}
    result = json.loads(await control(session, "light.desk", "turn_on"))
    assert result["ok"] is False
    assert "Desk Lamp still reports off" in result["result"]
    assert devices.drain_events(session)[0]["device_action"]["ok"] is False


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["yes", "Yes.", "Yeah, do it!", "ok go ahead", "Yes please"])
async def test_plain_yes_runs_held_action_once(bridge, message):
    session = {}
    await control(session, "lock.front", "unlock")
    reply = await devices.answer_pending(session, message, None)
    assert "Front Door now reports unlocked" in reply
    assert await devices.answer_pending(session, message, None) is None
    bridge.call_service.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["no", "yes but not that one", "what's the weather", "", "don't do it"])
async def test_any_other_message_drops_held_action(bridge, message):
    session = {}
    await control(session, "lock.front", "unlock")
    assert await devices.answer_pending(session, message, None) is None
    assert await devices.answer_pending(session, "yes", None) is None
    bridge.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_button_must_match_the_held_action(bridge):
    session = {}
    await control(session, "lock.front", "unlock")
    old_id = session["pending_action"]["id"]
    await control(session, "cover.garage", "open_cover")
    assert "expired" in await devices.answer_pending(session, "", {"id": old_id, "approve": True})
    bridge.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_expired_action_does_not_run(bridge):
    session = {}
    await control(session, "lock.front", "unlock")
    session["pending_action"]["created_at"] = time.time() - devices.PENDING_TTL_SECONDS - 1
    assert await devices.answer_pending(session, "yes", None) is None
    bridge.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_code_is_never_shown(bridge):
    session = {}
    result = await control(session, "lock.front", "unlock", {"code": "4321"})
    [event] = devices.drain_events(session)
    del event["pending_action"]["id"]  # random, so it can have the same digits
    assert "4321" not in result + json.dumps(event)


def test_confirm_button_runs_action_without_the_model(client, bridge):
    session_id, session = session_module.get_or_create(None, OWNER)
    session["pending_action"] = {"id": "abc", "created_at": time.time(), "calls": [{
        "domain": "lock", "service": "unlock", "entity_ids": ["lock.front"], "data": {}, "text": "Unlock: Front Door",
    }]}
    with patch("backend.main.stream_chat", side_effect=AssertionError("model was called")):
        resp = client.post("/api/chat", json={
            "session_id": session_id, "message": "Yes, do it", "action_decision": {"id": "abc", "approve": True},
        })
    assert re.search(r"Front Door now reports unlocked", resp.text)
    bridge.call_service.assert_awaited_once_with("lock", "unlock", ["lock.front"], {}, expectations.after("lock", "unlock", {}))
    assert [m["role"] for m in session["history"]] == ["user", "assistant"]


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_id,service", [
    ("lock.front", "unlock"), ("cover.garage", "open_cover"), ("automation.any", "turn_off"),
])
async def test_only_admins_reach_risky_devices_and_automations(bridge, entity_id, service):
    session = {}
    assert "only an admin" in await control(session, entity_id, service, is_admin=False)
    assert "pending_action" not in session
    bridge.call_service.assert_not_awaited()


@pytest.mark.asyncio
async def test_members_control_ordinary_devices(bridge):
    assert json.loads(await control({}, "light.desk", "turn_on", is_admin=False))["ok"]


LAMP_ON = {"state": "on", "attributes": {"brightness": 77, "color_temp_kelvin": 2700}}
HEATING = {"state": "heat", "attributes": {"temperature": 21.0}}


@pytest.mark.parametrize("domain,service,data,state,confirmed", [
    ("light", "turn_on", {}, LAMP_ON, True),
    ("light", "turn_on", {"brightness_pct": 30, "color_temp_kelvin": 2700}, LAMP_ON, True),
    ("light", "turn_on", {"brightness_pct": 80}, LAMP_ON, False),
    ("light", "turn_on", {"brightness_step_pct": -20}, LAMP_ON, False),
    ("light", "toggle", {}, LAMP_ON, False),
    ("automation", "turn_off", {}, LAMP_ON, False),
    ("climate", "set_temperature", {"temperature": 21}, HEATING, True),
    ("climate", "set_temperature", {"temperature": 23}, HEATING, False),
    ("climate", "set_hvac_mode", {"hvac_mode": "heat"}, HEATING, True),
    ("cover", "close_cover", {}, {"state": "closing", "attributes": {}}, False),
    ("scene", "turn_on", {}, {"state": "2026-12-22T06:00:00", "attributes": {}}, True),
])
def test_only_what_the_states_show_counts_as_confirmed(domain, service, data, state, confirmed):
    call = {"domain": domain, "service": service, "data": data, "entity_ids": [f"{domain}.a"]}
    assert devices._is_confirmed(call, [state]) is confirmed


def test_an_entity_that_was_not_read_back_is_not_confirmed():
    call = {"domain": "light", "service": "turn_on", "data": {}, "entity_ids": ["light.a", "light.b"]}
    assert not devices._is_confirmed(call, [LAMP_ON])


@pytest.mark.parametrize("domain, service, data, state, wrong", [
    ("lock", "lock", {}, "unlocked", "still reports unlocked"),
    ("lock", "lock", {}, "locking", None),
    ("lock", "unlock", {"code": "1234"}, "jammed", "still reports jammed"),
    ("cover", "close_cover", {}, "open", "still reports open"),
    ("cover", "close_cover", {}, "closing", None),
    ("climate", "turn_on", {}, "off", "still reports off"),
    ("climate", "turn_on", {}, "heat_cool", None),
    ("climate", "set_hvac_mode", {"hvac_mode": "cool"}, "heat", "still reports heat"),
    ("humidifier", "turn_off", {}, "on", "still reports on"),
    ("media_player", "turn_off", {}, "unavailable", None),  # as many TVs are, once they are off
    ("media_player", "media_play", {}, "paused", "still reports paused"),
    ("alarm_control_panel", "alarm_arm_away", {}, "arming", None),
    ("alarm_control_panel", "alarm_arm_away", {}, "armed_home", "still reports armed home"),
    ("light", "turn_on", {"brightness_pct": 40}, "on", None),
    ("scene", "turn_on", {}, "unknown", None),  # there is nothing to read back
    ("cover", "toggle", {}, "open", None),
])
def test_knows_when_a_device_did_not_follow(domain, service, data, state, wrong):
    entity = {"entity_id": f"{domain}.x", "state": state, "attributes": {"brightness": 200}}
    assert expectations.what_is_wrong(expectations.after(domain, service, data), entity) == wrong


@pytest.mark.parametrize("now, wrong", [(20, "is still set to 20°"), (22.8, None), (None, None)])
def test_knows_when_a_thermostat_did_not_follow(now, wrong):
    entity = {"entity_id": "climate.x", "state": "heat", "attributes": {"temperature": now}}
    assert expectations.what_is_wrong(expectations.after("climate", "set_temperature", {"temperature": 23}), entity) == wrong


def test_every_expectation_is_of_a_service_that_exists():
    for domain, services in {**expectations._ON_OFF, **expectations._SLOW}.items():
        assert services.keys() <= devices.ALLOWED_SERVICES[domain], domain
