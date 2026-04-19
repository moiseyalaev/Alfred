import respx
import httpx

from backend.config import settings


def test_editable_returns_automations_and_scripts(client):
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(return_value=httpx.Response(200, json=[
            {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
        ]))
        mock.get("/scripts/list").mock(return_value=httpx.Response(200, json=[
            {"id": "say_hi", "alias": "Say Hi", "last_modified": "2026-04-09T00:00:00Z"},
        ]))
        resp = client.get("/api/editable")
    assert resp.status_code == 200
    body = resp.json()
    assert body["automations"][0]["id"] == "sunset"
    assert body["scripts"][0]["id"] == "say_hi"


def test_editable_handles_bridge_failure_gracefully(client):
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(return_value=httpx.Response(502))
        mock.get("/scripts/list").mock(return_value=httpx.Response(200, json=[]))
        resp = client.get("/api/editable")
    assert resp.status_code == 200
    assert resp.json()["automations"] == []
    assert resp.json()["scripts"] == []
