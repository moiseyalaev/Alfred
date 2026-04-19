import pytest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace

from backend import tools


def make_block(name: str, inp: dict, block_id: str = "tool_1"):
    return SimpleNamespace(name=name, input=inp, id=block_id)


@pytest.mark.asyncio
async def test_propose_script_stores_pending_with_kind_script():
    session = {"history": [], "pending_automation": None}
    block = make_block("propose_script", {
        "name": "Say Hi",
        "description": "Speaks a greeting",
        "yaml": "alias: Say Hi\nsequence:\n  - service: notify.notify\n    data:\n      message: hi\n",
    })
    result = await tools.dispatch(block, session, confirmed=False)
    assert "Script proposed" in result
    pending = session["pending_automation"]
    assert pending["kind"] == "script"
    assert pending["is_existing"] is False
    assert pending["name"] == "Say Hi"


@pytest.mark.asyncio
async def test_create_script_blocked_when_not_confirmed():
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: x\n", "is_existing": False,
    }}
    block = make_block("create_script", {"automation_id": "say_hi"})
    result = await tools.dispatch(block, session, confirmed=False)
    assert "not confirmed" in result.lower()


@pytest.mark.asyncio
async def test_create_script_dispatches_to_bridge_write_script():
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\n", "is_existing": True,
    }}
    block = make_block("create_script", {"automation_id": "say_hi"})
    with patch.object(tools.bridge, "write_script", new=AsyncMock(return_value=None)) as mock_write:
        result = await tools.dispatch(block, session, confirmed=True)
    mock_write.assert_awaited_once_with("say_hi", "alias: Say Hi\n")
    assert "successfully" in result.lower() or "written" in result.lower()
    assert session["pending_automation"] is None


@pytest.mark.asyncio
async def test_create_automation_does_not_dispatch_when_kind_is_script():
    """If pending kind is 'script' but Claude calls create_automation, error out — don't write a script as an automation."""
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\n", "is_existing": False,
    }}
    block = make_block("create_automation", {"automation_id": "say_hi"})
    result = await tools.dispatch(block, session, confirmed=True)
    assert "kind" in result.lower() or "mismatch" in result.lower()
