"""The workshop: only problems that are certain, and repairs only after a yes."""
from unittest.mock import AsyncMock, patch

import pytest

from backend import connections, main, workshop


def automation(state="on", **config):
    """One automation as the workshop shows it."""
    traces = config.pop("traces", None)
    entities = [
        {"entity_id": "automation.a", "state": state, "attributes": {"id": "1", "last_triggered": None}},
        {"entity_id": "light.desk", "state": "on", "attributes": {"friendly_name": "Desk lamp"}},
        {"entity_id": "light.dead", "state": "unavailable", "attributes": {"friendly_name": "Old lamp"}},
    ]
    return workshop.describe({"1": {"alias": "A", **config}}, entities, {}, {"b" * 32}, traces)[0]


def on(entity_id):
    return {"trigger": "state", "entity_id": entity_id, "to": "on"}


def off(entity_id):
    return {"action": "light.turn_off", "target": {"entity_id": entity_id}}


@pytest.mark.parametrize("config, part, words", [
    ({"triggers": [on("light.gone")]}, "when", "can't start any more"),
    ({"triggers": [on("light.gone"), on("light.desk")]}, "when", "One of the things"),
    ({"triggers": [{"trigger": "device", "device_id": "b" * 32}]}, "when", "a device"),
    ({"conditions": [{"condition": "state", "entity_id": "light.gone", "state": "on"}]}, "only_if", "no longer has"),
    ({"actions": [off("light.gone")]}, "then", "no longer has"),
    ({"actions": [off("light.dead")]}, "then", "Old lamp isn't responding"),
    ({"state": "unavailable"}, None, "can't load"),
])
def test_finds_what_is_certainly_wrong(config, part, words):
    problem = automation(**config)["problem"]
    assert problem["part"] == part and words in problem["text"]


@pytest.mark.parametrize("config", [
    {"triggers": [on("light.desk")], "actions": [off("light.desk")]},
    {"actions": [{"action": "scene.create", "data": {"scene_id": "before", "snapshot_entities": ["light.desk"]}},
                 {"action": "scene.turn_on", "target": {"entity_id": "scene.before"}}]},
    {"actions": [off("all")]},
    {"use_blueprint": {"path": "x/y.yaml", "input": {}}},
])
def test_no_false_alarms(config):
    assert automation(**config)["problem"] is None


def trace(at, execution, item_id="1", **more):
    return {"item_id": item_id, "state": "stopped", "script_execution": execution, "timestamp": {"start": at}, **more}


def test_runs_come_newest_first_and_hide_secrets():
    shown = automation(traces=[
        trace("2026-01-01T10:00:00+00:00", "finished"),
        trace("2026-01-01T12:00:00+00:00", "error", error="login failed, password=hunter2secret"),
        trace("2026-01-01T11:00:00+00:00", "failed_conditions"),
        trace("2026-01-01T13:00:00+00:00", "finished", item_id="2"),
    ])
    assert [r["result"] for r in shown["runs"]] == ["error", "held", "done"]
    assert shown["problem"]["part"] == "then"
    assert "hunter2secret" not in str(shown)


RAW = {
    "entries": [
        {"entry_id": "e1", "domain": "hue", "title": "Hue", "state": "setup_retry", "reason": "timeout"},
        {"entry_id": "e2", "domain": "tado", "title": "Tado", "state": "setup_error"},
        {"entry_id": "e3", "domain": "sun", "title": "Sun", "state": "loaded"},
        {"entry_id": "e4", "domain": "cast", "title": "", "state": "not_loaded", "disabled_by": "user"},
        {"entry_id": "e5", "domain": "zwave", "title": "Z", "state": "failed_unload"},
    ],
    "flows": [
        {"flow_id": "f1", "handler": "tado", "context": {"source": "reauth", "entry_id": "e2"}},
        {"flow_id": "f2", "handler": "shelly", "context": {"source": "zeroconf", "title_placeholders": {"name": "Plug"}}},
    ],
    "issues": {"issues": [
        {"domain": "homeassistant", "issue_id": "config_entry_reauth_tado", "translation_key": "config_entry_reauth"},
        {"domain": "hue", "issue_id": "old_firmware", "is_fixable": True},
    ]},
}


def test_connections_offer_what_helps():
    seen = {i["id"]: i for i in connections.overview(RAW, [])}
    assert [i["level"] for i in seen.values()] == ["problem"] * 4 + ["new", "ok", "off"]
    assert seen["e1"]["repair"] == {"action": "reload_integration", "target": "e1"} and seen["e1"]["form"] is None
    assert seen["e2"]["form"] == {"kind": "sign_in", "integration": "tado", "id": "e2"}
    assert seen["e4"]["repair"]["action"] == "enable_integration" and seen["e4"]["name"] == "Cast"
    assert seen["e5"]["repair"]["action"] == "restart_home_assistant"
    assert seen["f2"]["form"]["kind"] == "discovered" and seen["f2"]["name"] == "Plug"
    assert seen["hue/old_firmware"]["form"] == {"kind": "repair", "integration": "hue", "id": "old_firmware"}


def test_a_secret_in_a_repair_stays_hidden():
    issue = {"domain": "mqtt", "issue_id": "bad_url_https://user:hunter2secret@host", "is_fixable": True}
    raw = {"entries": [], "issues": {"issues": [issue]}}
    assert "hunter2secret" not in str(connections.summarize(raw, []))
    assert [i["form"] for i in connections.overview(raw, [])] == [None]


def test_a_repair_with_an_entry_id_keeps_its_form():
    issue_id = "config_entry_broken_hue_01MAGTB56383JDG7JCH0E9SBK4"
    raw = {"entries": [], "issues": {"issues": [{"domain": "hue", "issue_id": issue_id, "is_fixable": True}]}}
    shown = connections.overview(raw, [])[0]
    assert shown["form"]["id"] == issue_id and shown["name"] == "Hue"


def test_a_repair_waits_for_a_yes(client):
    repair = AsyncMock(return_value={"state": "loaded"})
    with patch.multiple("backend.bridge_client", get_connections=AsyncMock(return_value=RAW), repair=repair):
        asked = client.post("/api/repairs", json={"action": "reload_integration", "target": "e1"}).json()["confirm"]
        assert "Reconnect the integration Hue" in asked["text"]
        repair.assert_not_awaited()
        assert client.post("/api/confirm", json={"id": asked["id"]}).json() == {"problem": None}
        repair.assert_awaited_once_with("reload_integration", "e1")
        assert client.post("/api/repairs", json={"action": "delete_integration", "target": "e1"}).status_code == 422


@pytest.mark.parametrize("path", ["workshop", "connections"])
def test_says_so_when_home_assistant_is_away(client, path):
    with patch.multiple(main, get_connections=AsyncMock(side_effect=OSError)), patch.object(workshop, "overview", AsyncMock(side_effect=OSError)):
        assert client.get(f"/api/{path}").status_code == 502
