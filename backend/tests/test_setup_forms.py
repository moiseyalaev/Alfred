import json
from unittest.mock import AsyncMock, patch

import pytest

from backend import setup_forms
from backend.setup_forms import describe

TEXTS = {
    "component.hue.config.step.user.title": "Connect {name}",
    "component.hue.config.step.user.data.api_key": "Key",
    "component.hue.config.error.invalid_auth": "Wrong key",
    "component.hue.config.abort.already_configured": "Already set up",
    "component.hue.issues.old_bridge.fix_flow.step.confirm.title": "Remove it?",
}


def form(*fields, **more):
    return {"type": "form", "step_id": "user", "data_schema": list(fields), "errors": None, **more}


def test_shows_a_form_in_home_assistants_words():
    step = form({"name": "api_key", "type": "string", "required": True}, errors={"base": "invalid_auth"},
                description_placeholders={"name": "Bridge"})
    shown = describe(step, TEXTS, "config", "hue")
    assert shown["title"] == "Connect Bridge" and shown["error"] == "Wrong key"
    [field] = shown["fields"]
    assert field["label"] == "Key" and field["required"]


def test_a_secret_is_typed_hidden_and_a_saved_one_never_sent_back():
    saved = {"suggested_value": "hunter2"}
    shown = describe(form(
        {"name": "password", "type": "string", "description": saved},
        {"name": "x", "selector": {"text": {"type": "password"}}, "description": saved},
        {"name": "host", "type": "string", "description": {"suggested_value": "10.0.0.2"}},
    ), {}, "config", "hue")
    assert [f["type"] for f in shown["fields"]] == ["password", "password", "text"]
    assert "hunter2" not in json.dumps(shown) and shown["fields"][2]["value"] == "10.0.0.2"


def test_understands_the_kinds_of_fields():
    shown = describe(form(
        {"name": "a", "type": "integer", "valueMin": 1, "valueMax": 9, "default": 3},
        {"name": "b", "type": "select", "options": [["x", "X label"]]},
        {"name": "c", "selector": {"select": {"options": [{"value": "y", "label": "Y"}], "multiple": True}}},
        {"name": "d", "type": "multi_select", "options": {"z": "Z"}},
        {"name": "e", "type": "constant", "value": "note"},
    ), {}, "config", "hue")
    a, b, c, d = shown["fields"]
    assert (a["type"], a["min"], a["max"], a["whole"], a["value"]) == ("number", 1, 9, True, 3)
    assert b["options"] == [{"value": "x", "label": "X label"}]
    assert c["type"] == d["type"] == "multi" and d["options"][0]["value"] == "z"


@pytest.mark.parametrize("step", [
    {"type": "external", "url": "https://login.example.com"},
    form({"name": "where", "selector": {"location": {}}}),
    form({"name": "more", "type": "expandable", "schema": []}),
])
def test_leaves_what_the_card_cannot_show_to_home_assistant(step):
    shown = describe(step, {}, "config", "hue")
    assert shown["status"] == "elsewhere" and shown["link"].startswith("https://my.home-assistant.io/")


@pytest.mark.parametrize("step,status,title", [
    ({"type": "create_entry", "title": "Bridge"}, "done", "Bridge is connected."),
    ({"type": "abort", "reason": "already_configured"}, "done", "Already set up"),
    ({"type": "abort", "reason": "reauth_successful"}, "done", "Reauth successful"),
    ({"type": "abort", "reason": "cannot_connect"}, "stopped", "Cannot connect"),
])
def test_says_how_it_ended(step, status, title):
    shown = describe(step, TEXTS, "config", "hue")
    assert (shown["status"], shown["title"]) == (status, title)


def test_menu_wait_and_repair():
    menu = describe({"type": "menu", "step_id": "user", "menu_options": ["by_hand"]}, {}, "config", "hue")
    assert menu["options"] == [{"value": "by_hand", "label": "By hand"}]
    assert describe({"type": "progress", "step_id": "x", "progress_action": "y"}, {}, "config", "hue")["status"] == "wait"
    assert describe({"type": "form", "step_id": "confirm", "data_schema": []}, TEXTS, "repair", "hue")["title"] == "Remove it?"


@pytest.mark.asyncio
async def test_only_opens_forms_that_exist():
    raw = {"entries": [{"entry_id": "e", "domain": "hue", "title": "Bridge", "supports_reconfigure": False}],
           "flows": [{"flow_id": "f", "handler": "sonos", "context": {"source": "zeroconf"}}], "issues": None}
    with patch.multiple(setup_forms.bridge, get_connections=AsyncMock(return_value=raw),
                        get_setup_handlers=AsyncMock(return_value=["hue", "sonos"])):
        async def shown(kind, integration, target=""):
            session = {}
            await setup_forms.open_form({"kind": kind, "integration": integration, "id": target}, session)
            return [e["setup"]["name"] for e in session.get("device_events", [])]
        assert await shown("add", "hue") == ["Hue"]
        assert await shown("discovered", "sonos", "f") == ["Sonos"]
        for wrong in [("add", "huee"), ("discovered", "hue", "f"), ("sign_in", "hue", "e"),
                      ("reconfigure", "hue", "e"), ("repair", "hue", "x")]:
            assert await shown(*wrong) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("flow,flow_id", [("..", "services"), ("config", "../services"), ("config", ""), ("x", "abc")])
async def test_an_address_from_the_browser_cannot_leave_the_forms(flow, flow_id):
    with patch.object(setup_forms.bridge, "setup_step", AsyncMock()) as step, pytest.raises(setup_forms.SetupError):
        await setup_forms.answer(flow, flow_id, "hue", {"domain": "lock"})
    step.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("value", [float("nan"), "\ud800"])
async def test_refuses_what_cannot_be_sent(value):
    with patch.object(setup_forms.bridge, "setup_step", AsyncMock()) as sent, pytest.raises(setup_forms.SetupError):
        await setup_forms.answer("config", "abc", "hue", {"password": value})
    sent.assert_not_called()
