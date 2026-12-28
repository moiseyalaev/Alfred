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
        "render_templates": AsyncMock(side_effect=lambda ts, variables=None: [{"result": True}] * len(ts)),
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
    for name in ("get_entities", "get_services", "check_config", "render_templates"):
        ha[name].side_effect = OSError
    assert await checks.what_would_fail({**CONFIG, "variables": {"x": "{{ now() }}"}}) == []


async def dispatch(name, inp, session):
    return await tools.dispatch(block(name, inp), session, False, is_admin=True)


async def test_diagnose_takes_the_entity_id_that_the_workshop_sends(ha):
    told = await dispatch("diagnose", {"kind": "automation", "id": "automation.lights"}, {})
    report = json.loads(told.split("\n\n")[0])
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


def lamp(**data):
    return {"alias": "A", "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.room"}, "data": data}]}


def draft(config, **more):
    return {"name": "A", "description": "D", "yaml": json.dumps(config), **more}


async def test_a_draft_that_would_not_work_is_not_shown(ha):
    session = {}
    ha["render_templates"].side_effect = [[{"error": "no such filter"}]]
    told = await dispatch("propose_automation", draft(lamp(brightness="{{ 1 | nope }}")), session)
    assert "no such filter" in told and "Nothing was proposed" in told and session == {}

    ha["check_config"].return_value = {"actions": {"valid": False, "error": "extra keys"}}
    told = await dispatch("propose_script", draft(lamp()), session)
    assert "rejects the actions: extra keys" in told and session == {}


async def test_a_draft_may_need_what_is_not_there_yet(ha):
    session = {}
    told = await dispatch("propose_automation", draft({"actions": [{"action": "notify.mobile_app_later"}]}), session)
    assert session["pending_automation"] and "notify.mobile_app_later does not exist" in told


async def test_a_draft_shows_the_model_what_its_templates_give(ha):
    told = await dispatch("propose_automation", draft(lamp(brightness="{{ 5 }}", effect="{{ trigger.id }}")), {})
    ha["render_templates"].assert_awaited_once_with(["{{ 5 }}"])
    assert '{"{{ 5 }}": true}' in told and '["{{ trigger.id }}"]' in told


async def test_an_edit_is_not_held_up_by_a_template_that_was_there(ha):
    ha["get_automation_config"].return_value = lamp(brightness="{{ old }}")
    ha["render_templates"].side_effect = AssertionError
    session = {}
    await dispatch("propose_automation", draft(lamp(brightness="{{ old }}", transition=2), existing_id="1001"), session)
    assert session["pending_automation"]["is_existing"]


@pytest.mark.parametrize("config, tried", [
    ({"variables": {"lux": "{{ 5 }}"}, "actions": ["{{ lux }}"]}, ["{{ 5 }}"]),
    ({"actions": [{"action": "weather.get_forecasts", "response_variable": "rain"}, "{% if rain %}1{% endif %}"]}, []),
    ({"variables": {"lux": 1}, "actions": ["{{ states('sensor.lux') }}", "the trigger {{ 1 }}"]},
     ["{{ states('sensor.lux') }}", "the trigger {{ 1 }}"]),
    ({"use_blueprint": {"input": {"x": "{{ y }}"}}}, []),
])
async def test_tries_only_templates_that_need_nothing_from_a_run(ha, config, tried):
    assert list((await checks.try_templates(config)).results) == tried


async def test_a_name_that_nothing_sets_is_a_problem(ha):
    ha["render_templates"].side_effect = [[{"result": "", "warnings": ["'lxu' is undefined"]}]]
    [problem] = (await checks.try_templates({"actions": ["{{ lxu }}"]})).problems
    assert "'lxu' is undefined" in problem


async def test_try_template_leaves_out_secrets(ha):
    ha["render_templates"].side_effect = [[{"result": "password: hunter2"}]]
    told = await dispatch("try_template", {"template": "{{ x }}", "variables": {"x": 1}}, {})
    ha["render_templates"].assert_awaited_with(["{{ x }}"], {"x": 1})
    assert "hunter2" not in told
