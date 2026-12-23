def test_health_endpoint(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_tests_cannot_reach_a_real_home():
    from backend.config import settings
    assert settings.bridge_url == "http://127.0.0.1:1"
    assert settings.ha_token == "test-token-not-used"
    assert settings.anthropic_api_key == "test-key-not-used"
