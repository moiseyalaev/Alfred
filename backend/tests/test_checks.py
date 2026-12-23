"""What the checks behind a suggested fix let through and send back."""
import json
from unittest.mock import AsyncMock, patch

import pytest

from backend import checks, tools
from backend.tests.test_diagnose import CONFIG, block, solution

ENTITIES = [
    {"entity_id": "automation.lights", "state": "on", "attributes": {"id": "1001"}},
    {"entity_id": "light.room", "state": "on"},
    {"entity_id": "binary_sensor.desk", "state": "on"},
    {"entity_id": "sensor.lux", "state": "5"},
]
SERVICES = {"light": ["turn_off", "turn_on"], "notify": ["mobile_app_new"], "scene": ["create", "turn_on"]}


@pytest.fixture
def ha():
    """What Home Assistant answers when the checks ask it something."""
    answers = {
        "get_entities": AsyncMock(return_value=(ENTITIES, True)),
        "get_services": AsyncMock(return_value=SERVICES),
        "check_config": AsyncMock(return_value={"actions": {"valid": True, "error": None}}),
        "get_automation_config": AsyncMock(return_value=CONFIG),
        "get_traces": AsyncMock(return_value=[]),
    }
    with patch.multiple(checks.bridge, **answers):
        yield answers


def notify(name):
    return {"action": name, "data": {"message": "Hi", "data": {"actions": [{"action": "not.an_action", "title": "OK"}]}}}


@pytest.mark.parametrize("config, words", [
    ({"actions": [{"action": "light.turn_on", "target": {"entity_id": "light.gone"}}]}, "light.gone does not exist"),
    ({"actions": [{"if": [], "then": [notify("notify.mobile_app_old")]}]}, "there is notify.mobile_app_new"),
    ({"actions": [{"action": "hue.gone"}]}, "nothing like it"),
])
async def test_names_what_would_fail(ha, config, words):
    [problem] = await checks.what_would_fail(config)
    assert words in problem


@pytest.mark.parametrize("config", [
    CONFIG,
    {"actions": [notify("notify.mobile_app_new"), {"action": "{{ which }}"}]},
    {"actions": [{"action": "scene.create", "data": {"scene_id": "before"}},
                 {"action": "scene.turn_on", "target": {"entity_id": "scene.before"}}]},
])
async def test_lets_a_good_one_through(ha, config):
    assert await checks.what_would_fail(config) == []


async def test_says_why_home_assistant_rejects_it(ha):
    ha["check_config"].return_value = {"triggers": {"valid": False, "error": "offset 2 seconds"}}
    assert "rejects the triggers: offset 2 seconds" in (await checks.what_would_fail(CONFIG))[0]
    assert await checks.find_mistakes({"use_blueprint": {"path": "x.yaml"}}) == {}


async def test_a_check_that_can_not_run_is_not_a_problem(ha):
    for name in ("get_entities", "get_services", "check_config"):
        ha[name].side_effect = OSError
    assert await checks.what_would_fail(CONFIG) == []


async def dispatch(name, inp, session):
    return await tools.dispatch(block(name, inp), session, False, is_admin=True)


async def test_diagnose_takes_the_entity_id_that_the_workshop_sends(ha):
    report = json.loads(await dispatch("diagnose", {"kind": "automation", "id": "automation.lights"}, {}))
    ha["get_automation_config"].assert_awaited_with("1001")
    assert report["status"]["state"] == "on"
    assert "actions_that_do_not_exist" not in report and "why_home_assistant_rejects_it" not in report


async def test_a_fix_that_would_not_work_is_not_shown(ha):
    session = {}
    broken = solution(yaml="actions: [{action: light.turn_on, target: {entity_id: light.gone}}]")
    told = await dispatch("propose_solutions", {"problem": "P", "solutions": [solution(), broken]}, session)
    assert "Solution 2 would not work: light.gone" in told and "solutions" not in session


async def test_a_card_keeps_the_id_the_entry_is_saved_under(ha):
    session = {}
    named = solution(existing_id="automation.lights")
    await dispatch("propose_solutions", {"problem": "P", "solutions": [named, solution()]}, session)
    assert session["solutions"]["solutions"][0]["existing_id"] == "1001"
