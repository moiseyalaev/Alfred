import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend.tests.conftest import OWNER
from backend import session as session_store
from backend import tools
from backend.diagnose import build_report, find_references, summarize_action_calls, summarize_activity, summarize_trace

CONFIG = {
    "id": "1001",
    "alias": "Lights off",
    "triggers": [{"trigger": "state", "entity_id": "binary_sensor.desk"}],
    "conditions": [{"condition": "numeric_state", "entity_id": "sensor.lux", "below": 50}],
    "actions": [{"action": "light.turn_off", "target": {"entity_id": "light.room"}}],
}


def trace(**overrides):
    """A failed-condition trace, trimmed from one recorded by Home Assistant 2026.12."""
    return {
        "run_id": "r1",
        "state": "stopped",
        "script_execution": "failed_conditions",
        "timestamp": {"start": "2026-12-22T04:12:04.174074+00:00", "finish": "2026-12-22T04:12:05.674318+00:00"},
        "trace": {
            "condition/0": [{"path": "condition/0", "timestamp": "2026-12-22T04:12:04.174232+00:00",
                             "result": {"result": False, "state": 90.0, "wanted_state_below": 50.0}}],
            "trigger/0": [{"path": "trigger/0", "timestamp": "2026-12-22T04:12:04.174167+00:00",
                           "changed_variables": {"trigger": {
                               "description": "state of binary_sensor.desk", "entity_id": "binary_sensor.desk",
                               "from_state": {"state": "on"}, "to_state": {"state": "off"}}}}],
        },
        "config": CONFIG,
        "blueprint_inputs": None,
        **overrides,
    }


def block(name, inp):
    return SimpleNamespace(name=name, input=inp, id="t1")


def test_trace_summary_shows_trigger_outcome_and_condition_values():
    out = summarize_trace(trace(), CONFIG)
    assert out["trigger"]["change"] == "on → off"
    assert "conditions were not met" in out["outcome"]
    assert out["steps"] == [{"path": "condition/0", "result": '{"result": false, "state": 90.0, "wanted_state_below": 50.0}'}]
    assert out["duration_s"] == 1.5
    assert "ran_on_a_different_version" not in out


def test_trace_summary_flags_runs_from_before_an_edit():
    assert summarize_trace(trace(), {**CONFIG, "conditions": []})["ran_on_a_different_version"] is True


def test_blueprint_runs_are_compared_by_inputs():
    saved = {"id": "1", "alias": "B", "use_blueprint": {"path": "x.yaml", "input": {"a": 1}}}
    t = trace(config={"expanded": True}, blueprint_inputs={k: v for k, v in saved.items() if k != "id"})
    assert "ran_on_a_different_version" not in summarize_trace(t, saved)


def test_unfinished_and_failed_runs():
    running = trace(state="running", script_execution=None, timestamp={"start": "2026-12-22T04:12:04+00:00", "finish": None})
    assert summarize_trace(running, CONFIG)["outcome"] == "running"
    failed = summarize_trace(trace(script_execution="error", error="Action light.x not found"), CONFIG)
    assert failed["error"] == "Action light.x not found"


def test_references_include_missing_entities_but_not_action_names():
    config = {
        "triggers": [{"device_id": "a" * 32, "entity_id": "b" * 32, "domain": "binary_sensor"}],
        "conditions": ["{{ is_state('binary_sensor.typo', 'on') and states.sensor.lux.state }}"],
        "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.a, light.b"}}],
    }
    entities, opaque = find_references(config, {"sensor.lux"})
    assert entities == {"binary_sensor.typo", "sensor.lux", "light.a", "light.b"}
    assert opaque == {"a" * 32, "b" * 32}


def test_report_flags_disabled_and_missing_and_orders_runs():
    entities = [{"entity_id": "automation.renamed", "state": "off", "attributes": {"id": "1001", "last_triggered": None}}]
    older = trace(timestamp={"start": "2026-12-21T04:12:04+00:00", "finish": None}, script_execution="finished")
    near_miss = trace(not_triggered=True, script_execution="not_triggered")
    report = build_report("automation", "1001", CONFIG, entities, {}, [older, trace(), near_miss])
    assert "DISABLED" in report["status"]["meaning"]
    assert report["status"]["last_ran"] == "never"
    assert "DOES NOT EXIST" in report["referenced_entities"]["light.room"]
    assert ["ran to the end" in r["outcome"] for r in report["runs"]] == [False, True]
    assert len(report["changes_that_did_not_trigger"]) == 1


def test_activity_names_the_cause():
    base = {"entity_id": "light.room", "state": "off", "when": "2026-12-22T04:12:04+00:00"}
    causes = [c["caused_by"] for c in summarize_activity([
        {**base, "context_entity_id": "automation.empty", "context_name": "Empty room", "context_source": "state of x"},
        {**base, "context_user_id": "u1"},
        base,
    ])["changes"]]
    assert causes[0] == "Empty room (automation.empty), triggered by state of x"
    assert "person" in causes[1]
    assert "not recorded" in causes[2]


async def test_diagnose_still_reports_when_traces_are_unreadable():
    with patch.object(tools.bridge, "get_automation_config", new=AsyncMock(return_value=CONFIG)), \
         patch.object(tools.bridge, "get_entities", new=AsyncMock(return_value=([], True))), \
         patch.object(tools.bridge, "get_traces", new=AsyncMock(side_effect=Exception("unauthorized"))):
        told = await tools.dispatch(block("diagnose", {"kind": "automation", "id": "1001"}), {}, False, is_admin=True)
    report, config = told.split("\n\nIts YAML:\n")
    report = json.loads(report)
    assert config.startswith("alias: Lights off\n"), "as lines, which edits have to match"
    assert "Could not read traces" in report["runs"]


# --- Proposing and choosing solutions ---

def solution(**overrides):
    return {"title": "T", "description": "D", "tradeoff": "X", "yaml": "alias: Fixed\n", "existing_id": "1001", **overrides}


async def propose(session, *solutions, config=AsyncMock(return_value=CONFIG), **more):
    with patch.object(tools.bridge, "get_automation_config", new=config):
        return await tools.dispatch(
            block("propose_solutions", {"problem": "P", "solutions": list(solutions), **more}), session, False, is_admin=True)


async def test_solutions_are_shown_without_staging_a_draft():
    session = {"pending_automation": None}
    await propose(session, solution(), solution())
    assert len(session["solutions"]["solutions"]) == 2
    assert session["pending_automation"] is None


@pytest.mark.parametrize("solutions", [
    [solution()],
    [solution()] * 4,
    [solution(), solution(yaml="a: [")],
    [solution(), solution(yaml="- just a list")],
])
async def test_bad_solutions_are_not_shown(solutions):
    session = {}
    assert "Nothing was shown" in await propose(session, *solutions)
    assert "solutions" not in session


async def test_solution_for_an_unknown_entry_is_not_shown():
    session = {}
    result = await propose(session, solution(), solution(), config=AsyncMock(side_effect=Exception("404")))
    assert "Nothing was shown" in result and "solutions" not in session


async def test_chosen_solution_still_needs_confirmation():
    session = {"pending_automation": None}
    await propose(session, solution(), solution(yaml="alias: Second\n"))
    await tools.dispatch(block("choose_solution", {"number": 2}), session, False, is_admin=True)
    assert session["pending_automation"]["yaml"] == "alias: Second\n"
    assert session["pending_automation"]["id"] == "1001"
    with patch.object(tools.bridge, "write_automation", new=AsyncMock()) as write:
        result = await tools.dispatch(block("create_automation", {"automation_id": "1001"}), session, False, is_admin=True)
    write.assert_not_awaited()
    assert "not confirmed" in result


async def test_choosing_again_after_confirm_keeps_the_confirmed_draft():
    session = {"pending_automation": None}
    await propose(session, solution(), solution())
    await tools.dispatch(block("choose_solution", {"number": 1}), session, False, is_admin=True)
    draft = session["pending_automation"]
    draft["yaml"] = "alias: Edited by hand\n"
    told = await tools.dispatch(block("choose_solution", {"number": 1}), session, True, is_admin=True)
    assert "create_automation" in told and "1001" in told
    assert session["pending_automation"] is draft and "Edited" in draft["yaml"]


async def test_choosing_a_manual_or_missing_solution_leaves_the_draft_alone():
    session = {"pending_automation": None}
    await propose(session, solution(), solution(yaml=None))
    for number in (0, 2, 3):
        await tools.dispatch(block("choose_solution", {"number": number}), session, False, is_admin=True)
    assert session["pending_automation"] is None


@pytest.mark.parametrize("numbers, offered", [([2, 1], [1, 2]), ([1], None), ([1, 1], None), ([1, 7], None)])
async def test_doing_several_together_is_offered_only_if_they_exist(numbers, offered):
    session = {"pending_automation": None}
    told = await propose(session, solution(), solution(), together={"numbers": numbers, "description": "Both"})
    assert len(session["solutions"]["solutions"]) == 2, "a bad combination must not cost the other options"
    assert session["solutions"].get("together", {}).get("numbers") == offered
    assert ("option 3" in told) == bool(offered)


async def test_what_has_no_draft_goes_to_the_specialist():
    session = {"pending_automation": None}
    await propose(session, solution(yaml=None), solution(), together={"numbers": [1, 2], "description": "Both"})
    for number, why in ((1, "by hand"), (3, "1 and 2 together")):
        told = await tools.dispatch(block("choose_solution", {"number": number}), session, False, is_admin=True)
        assert why in told and "hand_off" in told
    assert session["pending_automation"] is None


def test_choose_endpoint_opens_the_draft_and_rejects_old_cards(client):
    sid, session = session_store.get_or_create(None, OWNER)
    session["solutions"] = {"id": "new", "problem": "P", "solutions": [solution(), solution()]}
    body = {"session_id": sid, "solutions_id": "new", "number": 1}
    assert client.post("/api/solutions/choose", json=body).json()["automation"]["id"] == "1001"
    session_store.sessions.clear()  # as after a restart
    assert session_store.get(sid, OWNER)["pending_automation"]["yaml"] == "alias: Fixed\n"
    session_store.sessions[sid] = session
    assert client.post("/api/solutions/choose", json={**body, "number": 9}).status_code == 400
    assert client.post("/api/solutions/choose", json={**body, "solutions_id": "old"}).status_code == 409


def call(action, when=1798394638.6, **data):
    domain, service = action.split(".")
    return {"domain": domain, "service": service, "service_data": data, "when": when, "context_id": "c",
            "context_user_id": "u"}


HOME = [
    {"entity_id": "light.desk", "attributes": {}},
    {"entity_id": "light.room", "attributes": {"entity_id": ["light.desk"]}},
    {"entity_id": "light.house", "attributes": {"entity_id": ["light.room"]}},
    {"entity_id": "scene.film", "attributes": {"entity_id": ["light.desk"]}},
]


@pytest.mark.parametrize("made, reaches", [
    (call("light.turn_on", entity_id="light.desk"), True),
    (call("light.turn_on", entity_id=["light.other", "light.desk"]), True),
    (call("light.turn_on", entity_id="light.house"), True),
    (call("scene.turn_on", entity_id="scene.film"), True),
    (call("scene.apply", entities={"light.desk": "on"}), True),
    (call("light.turn_on", area_id="study"), True),
    (call("homeassistant.turn_off", entity_id="all"), True),
    (call("light.turn_on", entity_id="light.other"), False),
    (call("cover.close_cover", area_id="study"), False),
    (call("notify.phone", message="light.desk"), False),
])
def test_action_history_finds_every_call_that_may_reach_a_device(made, reaches):
    assert bool(summarize_action_calls([made], HOME, "light.desk")["calls"]) is reaches


def test_action_history_says_what_asked_and_hides_codes():
    by_automation = {**call("lock.unlock", entity_id="lock.door", code="12"), "context_name": "Lights off",
                     "context_entity_id": "automation.lights"}
    [made] = summarize_action_calls([by_automation, call("light.turn_on")], [], action="lock")["calls"]
    assert "Lights off (automation.lights)" in made["caused_by"]
    assert json.loads(made["data"]) == {"entity_id": "lock.door", "code": "[secret]"}


def test_action_history_stays_small():
    found = summarize_action_calls([call("light.turn_on", when=i, effect="e" * 999) for i in range(500)], [])
    assert len(found["calls"]) == 40 and found["older_calls_omitted"] == 460
    assert len(str(found)) < 20000
