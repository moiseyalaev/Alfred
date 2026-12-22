"""Which requests get past backend/access.py."""
import pytest

from backend.config import settings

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
