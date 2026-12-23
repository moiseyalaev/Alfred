"""Simulated test runs. The engine tests need `just install-simulator` and skip without it."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend import simulator, tools

needs_engine = pytest.mark.skipif(not simulator.is_installed(), reason="simulator not installed")

DESK = {
    "alias": "Desk lamp off",
    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.desk", "to": "off", "for": {"minutes": 5}}],
    "conditions": [{"condition": "state", "entity_id": "light.desk", "state": "on"}],
    "actions": [{"action": "light.turn_off", "target": {"entity_id": "light.desk"}}],
}
HOME = {"binary_sensor.desk": {"state": "on"}, "light.desk": {"state": "on"}}
LAMP_OFF = [{"action": "light.turn_off", "entity_id": "light.desk"}]
LEAVE = {"set": {"binary_sensor.desk": "off"}}


def summary(result):
    return [(e["at"], e["kind"]) for e in result["events"]]


@needs_engine
@pytest.mark.asyncio
async def test_waits_conditions_and_expectations():
    brief, left, already_off, wrong = await simulator.run(DESK, states=HOME, scenarios=[
        {"name": "brief", "steps": [LEAVE, {"wait_seconds": 180, "set": {"binary_sensor.desk": "on"}},
                                    {"wait_seconds": 900}], "expect": []},
        {"name": "left", "steps": [LEAVE, {"wait_seconds": 900}], "expect": LAMP_OFF},
        {"name": "already off", "states": {"light.desk": "off"},
         "steps": [LEAVE, {"wait_seconds": 900}], "expect": []},
        {"name": "wrong", "steps": [LEAVE, {"wait_seconds": 900}], "expect": []},
    ])
    assert brief["passed"] and summary(brief) == [(0, "change"), (180, "change")]
    assert left["passed"] and summary(left) == [(0, "change"), (300, "triggered"), (300, "action")]
    assert already_off["passed"] and summary(already_off) == [(0, "change"), (300, "stopped")]
    assert not wrong["passed"]
    assert wrong["problems"] == ["Didn't expect light.turn_off light.desk, but it happened"]


@needs_engine
@pytest.mark.asyncio
@pytest.mark.parametrize("together", [True, False])
async def test_each_device_counts_for_itself(together):
    both = ["light.a", "light.b"]
    off = [{"action": "light.turn_off", "target": {"entity_id": e}} for e in ([both] if together else both)]
    script = {"alias": "Off", "sequence": off}

    def expect(*entities):
        return {"name": "off", "steps": [], "expect": [{"action": "light.turn_off", "entity_id": e} for e in entities]}
    good, listed, twice, other = await simulator.run(script, kind="script", states={}, scenarios=[
        expect(*both), expect(both), expect("light.a", "light.a", "light.b"), expect(*both, "light.c")])
    assert good["passed"] and listed["passed"], (good, listed)
    assert twice["problems"] == ["Expected light.turn_off light.a, but it didn't happen"]
    assert other["problems"] == ["Expected light.turn_off light.c, but it didn't happen"]


@needs_engine
@pytest.mark.asyncio
async def test_device_triggers_become_the_entity_they_stand_for():
    device = {"device_id": "d1", "entity_id": "abc123", "domain": "binary_sensor"}
    config = {**DESK, "triggers": [{"trigger": "device", "type": "not_occupied", "for": "00:05:00", **device}]}
    scenario = {"name": "left", "steps": [LEAVE, {"wait_seconds": 600}], "expect": LAMP_OFF}
    [result] = await simulator.run(config, [scenario], states=HOME, entity_ids={"abc123": "binary_sensor.desk"})
    assert result["passed"], result

    config["triggers"][0]["type"] = "shaken"
    [result] = await simulator.run(config, [scenario], states=HOME, entity_ids={"abc123": "binary_sensor.desk"})
    assert "can't be simulated" in result["error"] and not result["passed"]


@needs_engine
@pytest.mark.asyncio
async def test_delays_and_time_triggers_follow_the_home_clock():
    config = {
        "alias": "Night",
        "triggers": [{"trigger": "time", "at": "22:00:00"}, {"trigger": "sun", "event": "sunset"}],
        "actions": [{"delay": "00:02:00"}, {"action": "light.turn_on", "target": {"entity_id": "light.desk"}}],
    }
    [result] = await simulator.run(
        config, states=HOME,
        home={"latitude": 40.71, "longitude": -74.0, "elevation": 10, "time_zone": "America/New_York"},
        scenarios=[{"name": "evening", "start": "2026-12-22T15:00:00", "steps": [{"wait_seconds": 8 * 3600}],
                    "expect": [{"action": "light.turn_on"}] * 2}],
    )
    assert result["passed"], result
    (sunset, _), sunset_on, night, night_on = summary(result)
    assert 5400 < sunset < 5700  # about 16:32 in New York in late December
    assert sunset_on[1] == "action" and abs(sunset_on[0] - sunset - 120) <= 1  # rounding
    assert night == (7 * 3600, "triggered") and night_on == (7 * 3600 + 120, "action")


@needs_engine
@pytest.mark.asyncio
async def test_script_and_invalid_config():
    [script] = await simulator.run(
        {"alias": "Movie", "sequence": [*DESK["actions"], {"delay": 5}, {"action": "script.other"}]},
        [{"name": "run", "steps": [{"wait_seconds": 10}], "expect": [*LAMP_OFF, {"action": "script.other"}]}],
        kind="script", states=HOME,
    )
    assert script["passed"], script

    [invalid] = await simulator.run(
        {"alias": "Bad", "triggers": [{"trigger": "nonsense"}], "actions": []},
        [{"name": "run", "steps": [], "expect": []}],
    )
    assert invalid["error"] and not invalid["passed"]


@pytest.mark.asyncio
async def test_missing_simulator_is_reported_not_passed(monkeypatch):
    monkeypatch.setattr(simulator.settings, "simulator_python", "/nowhere/python")
    with pytest.raises(simulator.SimulatorError, match="install-simulator"):
        await simulator.run(DESK, [{"name": "x", "steps": [], "expect": []}])


@pytest.mark.asyncio
async def test_tool_tests_the_draft_with_live_states_and_resolved_ids(monkeypatch):
    opaque = "0123456789abcdef0123456789abcdef"
    bridge = simulator.bridge
    monkeypatch.setattr(bridge, "get_entities", AsyncMock(return_value=([
        {"entity_id": "light.desk", "state": "on", "attributes": {"brightness": 9}},
        {"entity_id": "automation.x", "state": "on", "attributes": {}},
    ], True)))
    monkeypatch.setattr(bridge, "resolve_id", AsyncMock(return_value={"entity_id": "binary_sensor.desk"}))
    monkeypatch.setattr(bridge, "get_home", AsyncMock(return_value={"time_zone": "UTC"}))
    run = AsyncMock(return_value=[{"name": "s", "passed": True}])
    monkeypatch.setattr(simulator, "run", run)

    draft = {"alias": "Draft", "triggers": [{"trigger": "device", "entity_id": opaque}], "actions": []}
    session = {"pending_automation": {"yaml": json.dumps(draft), "kind": "automation"}}
    scenarios = [{"name": "s", "steps": [], "expect": []}]
    block = SimpleNamespace(name="test_automation", input={"title": "Draft", "scenarios": scenarios})
    await tools.dispatch(block, session, confirmed=False, is_admin=True)

    config, sent, kind, states, entity_ids, home = run.await_args.args
    assert (config, sent, kind) == (draft, scenarios, "automation")
    assert states == {"light.desk": {"state": "on", "attributes": {"brightness": 9}}}
    assert entity_ids == {opaque: "binary_sensor.desk"}
    assert home == {"time_zone": "UTC"}
    assert session["tests"]["title"] == "Draft"
