"""Scenes: drafted, confirmed and saved like automations, with care for locks and garage doors."""
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from backend import scenes, tools, versions
from backend.tests.test_devices import bridge  # noqa: F401

MOVIE = 'name: Movie\nentities:\n  light.desk:\n    state: "on"\n    brightness: 50\n'
ARRIVE = "name: Arrive\nentities:\n  light.desk: on\n  lock.front: unlocked\n"


async def call(tool, session, confirmed=False, **inp):
    return await tools.dispatch(SimpleNamespace(name=tool, input=inp, id="t"), session, confirmed, is_admin=True)


async def propose(session, text):
    return await call("propose_scene", session, name="Scene", description="d", yaml=text)


@pytest.fixture
def write():
    with patch.object(tools.bridge, "write_scene", new=AsyncMock()) as mock, \
         patch.object(versions, "fetch_current", new=AsyncMock(return_value=None)):
        yield mock


@pytest.mark.asyncio
async def test_written_only_after_confirm(bridge, write):  # noqa: F811
    session = {}
    await propose(session, MOVIE)
    pending = session["pending_automation"]
    assert (pending["kind"], pending["warning"]) == ("scene", None)

    assert "not confirmed" in await call("create_scene", session, automation_id=pending["id"])
    assert "mismatch" in await call("create_scene", session, confirmed=True, automation_id="other")
    assert "mismatch" in await call("create_script", session, confirmed=True, automation_id=pending["id"])
    write.assert_not_awaited()

    assert "successfully" in await call("create_scene", session, confirmed=True, automation_id=pending["id"])
    write.assert_awaited_once_with(pending["id"], MOVIE)
    assert session["pending_automation"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("text", [
    "name: X\n", "name: X\nentities: {}\n", "entities:\n  light.desk: on\n", "- a\n", "a: [\n",
    "name: X\nentities:\n  climate.a: 21\n", "name: X\nentities:\n  light.desk: {brightness: 5}\n",
    "name: X\nentities: [light.desk]\n", "name: X\nentities:\n  desk: on\n",
])
async def test_a_scene_home_assistant_would_refuse_is_not_shown(bridge, text):  # noqa: F811
    session = {}
    assert "Nothing was proposed" in await propose(session, text)
    assert "pending_automation" not in session


@pytest.mark.asyncio
async def test_draft_warns_about_a_lock(bridge):  # noqa: F811
    session = {}
    result = await propose(session, ARRIVE)
    assert "Front Door" in session["pending_automation"]["warning"]
    assert "Front Door" in result


@pytest.mark.asyncio
async def test_a_lock_added_by_hand_is_mentioned_after_saving(bridge, write):  # noqa: F811
    session = {}
    await propose(session, MOVIE)
    session["pending_automation"]["yaml"] = ARRIVE
    result = await call("create_scene", session, confirmed=True, automation_id=session["pending_automation"]["id"])
    assert "Front Door" in result


@pytest.mark.asyncio
async def test_an_invalid_hand_edit_is_not_written(bridge, write):  # noqa: F811
    session = {}
    await propose(session, MOVIE)
    session["pending_automation"]["yaml"] = "name: Movie\n"
    result = await call("create_scene", session, confirmed=True, automation_id=session["pending_automation"]["id"])
    assert "Nothing was written" in result
    write.assert_not_awaited()
    assert session["pending_automation"], "the draft stays open to be fixed"


@pytest.mark.asyncio
@pytest.mark.parametrize("entity_id, risky", [
    ("light.desk", False), ("cover.blind", False), ("light.removed", False), ("switch.fan", False),
    ("lock.removed", True), ("cover.garage", True), ("switch.relay_1", True), ("switch.all", True),
])
async def test_which_devices_need_a_warning(bridge, entity_id, risky):  # noqa: F811
    warning = await scenes.risk_warning({"name": "X", "entities": {entity_id: "on"}})
    assert bool(warning) is risky


@pytest.mark.asyncio
async def test_warns_when_a_device_cannot_be_checked():
    with patch.object(tools.bridge, "get_entity", new=AsyncMock(side_effect=httpx.ConnectError("down"))):
        assert "light.desk" in await scenes.risk_warning({"name": "X", "entities": {"light.desk": "on"}})


@pytest.mark.asyncio
async def test_why_home_assistant_refused_reaches_the_model(bridge, write):  # noqa: F811
    request = httpx.Request("POST", "http://bridge/scenes")
    write.side_effect = httpx.HTTPStatusError(
        "502", request=request, response=httpx.Response(502, text="bad icon", request=request))
    session = {}
    await propose(session, MOVIE)
    result = await call("create_scene", session, confirmed=True, automation_id=session["pending_automation"]["id"])
    assert "bad icon" in result
    assert session["pending_automation"]


def validate(client, text, kind):
    with patch("backend.main.get_entities", new=AsyncMock(return_value=([{"entity_id": "light.desk"}], True))):
        return client.post("/api/validate", json={"yaml": text, "kind": kind}).json()


def test_yaml_check_follows_the_kind(client, bridge):  # noqa: F811
    assert validate(client, MOVIE, "scene")["valid"]
    assert validate(client, "name: X\n", "scene")["errors"]
    arrive = validate(client, ARRIVE, "scene")
    assert arrive["missing_entities"] == ["lock.front"]
    assert "Front Door" in arrive["warnings"][0]

    assert validate(client, "alias: X\nsequence: []\n", "script")["valid"]
    assert not validate(client, "alias: X\n", "script")["valid"]
    assert not validate(client, "alias: X\n", "automation")["valid"]


def test_a_scene_opens_for_editing_with_its_warning(client, bridge):  # noqa: F811
    async def reply(*_args, **_kwargs):
        yield "data: {}\n\n"

    config = {"entities": {"lock.front": "locked"}, "id": "7", "name": "Night"}
    with patch.object(tools.bridge, "get_scene_config", new=AsyncMock(return_value=config)), \
         patch("backend.main.get_entities", new=AsyncMock(return_value=([], True))), \
         patch("backend.main.stream_chat", new=reply):
        body = client.post("/api/load-for-edit", json={"id": "7", "kind": "scene"}).text
    assert '"name": "Night"' in body
    assert "Front Door" in body
    assert "name: Night\\nentities:" in body, "the name comes first"
