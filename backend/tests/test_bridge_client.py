import pytest
import respx
import httpx

from backend import bridge_client
from backend.config import settings


@pytest.mark.asyncio
async def test_list_automations_calls_bridge():
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/list").mock(
            return_value=httpx.Response(200, json=[
                {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
            ])
        )
        result = await bridge_client.list_automations()
        assert result == [
            {"id": "sunset", "alias": "Sunset Lights", "last_modified": "2026-04-10T00:00:00Z"},
        ]


@pytest.mark.asyncio
async def test_get_automation_config_returns_dict():
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/automations/sunset").mock(
            return_value=httpx.Response(200, json={"id": "sunset", "alias": "Sunset", "triggers": []})
        )
        result = await bridge_client.get_automation_config("sunset")
        assert result["alias"] == "Sunset"


@pytest.mark.asyncio
async def test_list_scripts_calls_bridge():
    with respx.mock(base_url=settings.bridge_url) as mock:
        mock.get("/scripts/list").mock(
            return_value=httpx.Response(200, json=[{"id": "say_hi", "alias": "Say Hi", "last_modified": "2026-04-10T00:00:00Z"}])
        )
        result = await bridge_client.list_scripts()
        assert result[0]["id"] == "say_hi"


@pytest.mark.asyncio
async def test_write_script_posts_yaml_as_config():
    with respx.mock(base_url=settings.bridge_url) as mock:
        route = mock.post("/scripts").mock(return_value=httpx.Response(200, json={"status": "written"}))
        await bridge_client.write_script(
            "say_hi",
            "alias: Say Hi\nsequence:\n  - service: notify.notify\n    data:\n      message: hi\n",
        )
        assert route.called
        body = route.calls[0].request.content
        assert b'"id":"say_hi"' in body
        assert b'"sequence"' in body


def test_bridge_key_matches_the_bridge():
    # ha-bridge/api/auth_test.go checks the same value
    assert bridge_client.bridge_key("test-token") == "f9fb0f1b541ce437ece55d2fed393656c20ae0111e475327f2050ae975052471"


@pytest.mark.asyncio
async def test_every_request_carries_the_bridge_key():
    await bridge_client.close_client()  # drop a client made by another test
    with respx.mock(base_url=settings.bridge_url) as mock:
        route = mock.get("/home").mock(return_value=httpx.Response(200, json={}))
        await bridge_client.get_home()
    assert route.calls[0].request.headers["Authorization"] == f"Bearer {bridge_client.bridge_key(settings.ha_token)}"
