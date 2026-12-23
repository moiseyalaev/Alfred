from unittest.mock import AsyncMock, patch

import pytest

from backend import devices, repairs

ENTRIES = [
    {"entry_id": "on", "domain": "hue", "title": "Bridge", "state": "loaded", "disabled_by": None},
    {"entry_id": "off", "domain": "zha", "title": "Stick", "state": "not_loaded", "disabled_by": "user"},
    {"entry_id": "stuck", "domain": "x", "title": "X", "state": "failed_unload", "disabled_by": None},
]


@pytest.fixture
def bridge():
    with patch.multiple(
        repairs.bridge,
        get_connections=AsyncMock(return_value={"entries": ENTRIES}),
        get_apps=AsyncMock(return_value=[{"slug": "mqtt", "name": "MQTT"}, {"slug": "abc_automation_assistant", "name": "Alfred"}]),
        repair=AsyncMock(return_value={"state": "loaded", "reason": ""}),
    ):
        yield repairs.bridge


@pytest.mark.asyncio
@pytest.mark.parametrize("action,target,expected", [
    ("reload_integration", "on", "Bridge (hue)"),
    ("enable_integration", "off", "Stick (zha)"),
    ("restart_app", "mqtt", "MQTT"),
    ("restart_home_assistant", "", "Home Assistant"),
])
async def test_every_repair_waits_for_a_yes(bridge, action, target, expected):
    session = {}
    result = await devices.hold_repair({"action": action, "target": target}, session)
    assert "NOT done yet" in result and expected in result
    bridge.repair.assert_not_awaited()
    await devices.answer_pending(session, "yes", None)
    bridge.repair.assert_awaited_once_with(action, target)


@pytest.mark.asyncio
@pytest.mark.parametrize("action,target", [
    ("reload_integration", "nope"), ("reload_integration", "off"), ("reload_integration", "stuck"),
    ("enable_integration", "on"), ("restart_app", "nope"), ("restart_app", "abc_automation_assistant"),
    ("uninstall_app", "mqtt"),
])
async def test_refuses_what_makes_no_sense(bridge, action, target):
    session = {}
    assert "Nothing was changed" in await devices.hold_repair({"action": action, "target": target}, session)
    assert not session
