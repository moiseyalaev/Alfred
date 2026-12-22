"""Which requests get past backend/access.py."""
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend import bridge_client
from backend.config import settings
from backend.main import app

PHONE = "home.tail1234.ts.net"


@pytest.mark.parametrize("host, origin", [
    ("localhost:8000", None),
    ("localhost:8000", "http://localhost:8000"),
    ("localhost:5173", "http://localhost:5173"),  # Vite passes both on
    ("127.0.0.1:8000", "http://127.0.0.1:8000"),
    ("192.168.1.20:8000", "http://192.168.1.20:8000"),
    ("[::1]:8000", "http://[::1]:8000"),
    (PHONE, f"https://{PHONE}"),
])
def test_the_apps_own_pages_get_in(client, host, origin):
    headers = {"Host": host, **({"Origin": origin} if origin else {})}
    assert client.delete("/api/session/none", headers=headers).status_code == 204


@pytest.mark.parametrize("headers", [
    {"Host": "localhost:8000", "Origin": "https://evil.example"},
    {"Host": "localhost:8000", "Origin": "http://localhost:3000"},
    {"Host": "localhost:8000", "Origin": "null"},
    {"Host": "evil.example:8000", "Origin": "http://evil.example:8000"},  # DNS rebinding
    {"Host": "evil.example"},
    {"Host": "evilts.net"},
    {"Host": "[bad"},
    {"Host": PHONE, "Tailscale-Funnel-Request": "?1"},
])
def test_everyone_else_is_refused(client, headers):
    assert client.delete("/api/session/none", headers=headers).status_code == 403


def test_a_name_can_be_allowed(client, monkeypatch):
    monkeypatch.setattr(settings, "app_allowed_hosts", "ha.home.example, other.example")
    headers = {"Host": "ha.home.example", "Origin": "https://ha.home.example"}
    assert client.get("/health", headers=headers).status_code == 200


def test_pages_cannot_load_images_from_elsewhere(client):
    assert "img-src 'self' data:;" in client.get("/health").headers["Content-Security-Policy"]


ANN = {"id": "ann-id", "name": "Ann", "username": "ann", "is_active": True, "is_admin": True}
INGRESS = {"Host": "home.example:8123", "Origin": "https://home.example:8123",  # Home Assistant's own address
           "X-Remote-User-Id": ANN["id"]}


def test_only_the_trusted_peer_gets_in(monkeypatch):
    monkeypatch.setattr(bridge_client, "get_ha_users", AsyncMock(return_value=[ANN]))
    monkeypatch.setattr(settings, "trusted_peer", "172.30.32.2")
    supervisor = TestClient(app, client=("172.30.32.2", 5000))
    assert supervisor.delete("/api/session/none", headers=INGRESS).status_code == 204

    forged = {**INGRESS, "X-Forwarded-For": "172.30.32.2", "X-Ingress-Path": "/x", "X-Remote-User-Name": "admin"}
    for address in ("172.30.32.1", "172.30.33.5", "127.0.0.1"):
        other = TestClient(app, client=(address, 5000))
        assert other.delete("/api/session/none", headers=forged).status_code == 403


@pytest.mark.parametrize("site, status", [
    ("same-origin", 204), ("none", 204), ("same-site", 403), ("cross-site", 403),
])
def test_other_websites_are_refused_behind_the_trusted_peer(monkeypatch, site, status):
    monkeypatch.setattr(bridge_client, "get_ha_users", AsyncMock(return_value=[ANN]))
    monkeypatch.setattr(settings, "trusted_peer", "172.30.32.2")
    supervisor = TestClient(app, client=("172.30.32.2", 5000))
    assert supervisor.delete("/api/session/none", headers={**INGRESS, "Sec-Fetch-Site": site}).status_code == status


def test_websockets_are_refused(client):
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/health"):
        pass


def test_the_trusted_peers_address_means_nothing_elsewhere(client):
    assert client.get("/health", headers={**INGRESS, "X-Forwarded-For": "172.30.32.2"}).status_code == 403
