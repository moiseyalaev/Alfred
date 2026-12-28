from pathlib import Path
from unittest.mock import patch

import json
import anthropic
import httpx
import pytest
import respx

from backend import main
from backend.claude_client import CONTEXT_DOMAINS
from backend.config import settings


def test_status_names_the_release_that_home_assistant_offers(client):
    with respx.mock(base_url=settings.bridge_url, assert_all_called=False) as mock:
        mock.get("/health").mock(return_value=httpx.Response(200, json={"registry_status": "ok"}))
        version = client.get("/api/status").json()["version"]
    config = Path(__file__).resolve().parents[2] / "homeassistant-app/config.yaml"
    assert f'version: "{version}"' in config.read_text().splitlines()


def test_editable_returns_every_kind(client):
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(return_value=httpx.Response(200, json=[
            {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
        ]))
        mock.get("/scripts/list").mock(return_value=httpx.Response(200, json=[
            {"id": "say_hi", "alias": "Say Hi", "last_modified": "2026-04-09T00:00:00Z"},
        ]))
        mock.get("/scenes/list").mock(return_value=httpx.Response(200, json=[
            {"id": "movie", "alias": "Movie", "last_modified": "2026-04-08T00:00:00Z"},
        ]))
        resp = client.get("/api/editable")
    assert resp.status_code == 200
    body = resp.json()
    assert body["automations"][0]["id"] == "sunset"
    assert body["scripts"][0]["id"] == "say_hi"
    assert body["scenes"][0]["id"] == "movie"


def test_editable_handles_bridge_failure_gracefully(client):
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(return_value=httpx.Response(502))
        mock.get("/scripts/list").mock(return_value=httpx.Response(200, json=[]))
        mock.get("/scenes/list").mock(return_value=httpx.Response(200, json=[]))
        resp = client.get("/api/editable")
    assert resp.status_code == 200
    assert resp.json()["automations"] == []
    assert resp.json()["scripts"] == []


def test_load_for_edit_resets_session_and_loads_yaml(client):
    """POST /api/load-for-edit fetches YAML, resets the session, and streams an SSE response."""
    import yaml as pyyaml
    fake_config = {"id": "sunset", "alias": "Sunset Lights", "triggers": [], "actions": []}

    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/sunset").mock(return_value=httpx.Response(200, json=fake_config))
        mock.get("/entities", params={"domains": CONTEXT_DOMAINS}).mock(
            return_value=httpx.Response(200, json={"entities": [], "registry_available": True})
        )

        async def fake_stream(*_args, **_kwargs):
            yield 'data: {"text": "Loaded Sunset Lights for editing."}\n\n'

        with patch("backend.main.stream_chat", new=fake_stream):
            with client.stream("POST", "/api/load-for-edit",
                               json={"id": "sunset", "kind": "automation"}) as resp:
                assert resp.status_code == 200
                body = b"".join(resp.iter_bytes())

    text = body.decode()
    assert "Loaded Sunset Lights" in text or "session_id" in text

    from backend import session as session_module
    assert len(session_module.sessions) == 1
    sid, sess = next(iter(session_module.sessions.items()))
    assert sess["pending_automation"]["kind"] == "automation"
    assert sess["pending_automation"]["is_existing"] is True
    assert sess["pending_automation"]["id"] == "sunset"
    assert any(m.get("hidden") and m.get("role") == "user" for m in sess["history"])


@pytest.mark.parametrize("key, peer, problem, place", [
    ("", "172.30.32.2", "I need an Anthropic API key", "Configuration"),
    ("", "", "I need an Anthropic API key", ".env"),
    ("wrong", "172.30.32.2", "did not accept", "Configuration"),
])
async def test_says_what_to_do_about_the_api_key(key, peer, problem, place, monkeypatch):
    async def refused():
        assert key, "Claude was asked without a key"
        response = httpx.Response(401, request=httpx.Request("POST", "https://api.anthropic.com"))
        raise anthropic.AuthenticationError("invalid x-api-key", response=response, body=None)
        yield

    monkeypatch.setattr(settings, "anthropic_api_key", key)
    monkeypatch.setattr(settings, "trusted_peer", peer)
    reply = "".join([chunk async for chunk in main._explain_problems(refused())])
    assert problem in reply and place in reply


@pytest.mark.parametrize("error, says", [
    (anthropic.APITimeoutError(httpx.Request("POST", "https://api.anthropic.com")), "connection to Claude"),
    (anthropic.InternalServerError("busy", response=httpx.Response(529, request=httpx.Request("POST", "https://api.anthropic.com")), body=None), "overloaded"),
    # In the middle of an answer, after a status of 200
    (anthropic.APIStatusError("busy", response=httpx.Response(200, request=httpx.Request("POST", "https://api.anthropic.com")),
                              body={"type": "error", "error": {"type": "overloaded_error"}}), "overloaded"),
])
async def test_says_when_claude_is_what_does_not_answer(error, says, monkeypatch):
    async def cut_off():
        yield 'data: {"text": "I"}\n\n'
        raise error

    monkeypatch.setattr(settings, "anthropic_api_key", "key")
    first, last = [chunk async for chunk in main._explain_problems(cut_off())]
    assert "I" in first and says in json.loads(last.removeprefix("data: "))["error"]
