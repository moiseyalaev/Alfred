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
    result = await tools.dispatch(block, session, confirmed=False, is_admin=True)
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
    result = await tools.dispatch(block, session, confirmed=False, is_admin=True)
    assert "not confirmed" in result.lower()


@pytest.mark.asyncio
async def test_create_script_dispatches_to_bridge_write_script():
    session = {"history": [], "pending_automation": {
        "id": "say_hi", "kind": "script", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\n", "is_existing": True,
    }}
    block = make_block("create_script", {"automation_id": "say_hi"})
    with patch.object(tools.bridge, "get_script_config", new=AsyncMock(return_value={"alias": "Say hi"})), \
         patch.object(tools.bridge, "write_script", new=AsyncMock(return_value=None)) as mock_write:
        result = await tools.dispatch(block, session, confirmed=True, is_admin=True)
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
    result = await tools.dispatch(block, session, confirmed=True, is_admin=True)
    assert "kind" in result.lower() or "mismatch" in result.lower()


# --- Reading existing configs + editing them from a normal chat ---

def test_tools_expose_read_tools():
    names = {t["name"] for t in tools.TOOLS}
    assert {"list_existing", "read_existing"} <= names


@pytest.mark.asyncio
async def test_list_existing_returns_every_kind():
    session = {"history": [], "pending_automation": None}
    with patch.object(tools.bridge, "list_automations", new=AsyncMock(return_value=[{"id": "111", "alias": "Sunset"}])), \
         patch.object(tools.bridge, "list_scripts", new=AsyncMock(return_value=[{"id": "say_hi", "alias": "Say Hi"}])), \
         patch.object(tools.bridge, "list_scenes", new=AsyncMock(return_value=[{"id": "m", "alias": "Movie"}])):
        result = await tools.dispatch(make_block("list_existing", {}), session, confirmed=False, is_admin=True)
    assert "111" in result and "Sunset" in result
    assert "say_hi" in result
    assert '{"id": "m", "name": "Movie"}' in result


@pytest.mark.asyncio
async def test_read_existing_returns_yaml():
    session = {"history": [], "pending_automation": None}
    cfg = {"id": "111", "alias": "Sunset", "triggers": [{"trigger": "sun", "event": "sunset"}]}
    with patch.object(tools.bridge, "get_automation_config", new=AsyncMock(return_value=cfg)):
        result = await tools.dispatch(make_block("read_existing", {"kind": "automation", "id": "111"}), session, confirmed=False, is_admin=True)
    assert "alias: Sunset" in result
    assert "sunset" in result
    assert session["pending_automation"] is None  # reading never stages a write


@pytest.mark.asyncio
async def test_propose_with_existing_id_targets_that_entry():
    session = {"history": [], "pending_automation": None}
    with patch.object(tools.bridge, "get_automation_config", new=AsyncMock(return_value={"id": "111", "alias": "Sunset"})):
        result = await tools.dispatch(make_block("propose_automation", {
            "name": "Sunset", "description": "d", "yaml": "alias: Sunset\n", "existing_id": "111",
        }), session, confirmed=False, is_admin=True)
    pending = session["pending_automation"]
    assert pending["id"] == "111"
    assert pending["is_existing"] is True
    assert "111" in result


@pytest.mark.asyncio
async def test_propose_with_unknown_existing_id_is_rejected():
    session = {"history": [], "pending_automation": None}
    with patch.object(tools.bridge, "get_script_config", new=AsyncMock(side_effect=Exception("404"))):
        result = await tools.dispatch(make_block("propose_script", {
            "name": "X", "description": "d", "yaml": "alias: X\n", "existing_id": "nope",
        }), session, confirmed=False, is_admin=True)
    assert session["pending_automation"] is None
    assert "not found" in result.lower() or "could not" in result.lower()


@pytest.mark.asyncio
async def test_existing_edit_still_requires_confirmation():
    session = {"history": [], "pending_automation": {
        "id": "111", "kind": "automation", "name": "Sunset", "description": "", "yaml": "alias: Sunset\n", "is_existing": True,
    }}
    with patch.object(tools.bridge, "write_automation", new=AsyncMock()) as w:
        result = await tools.dispatch(make_block("create_automation", {"automation_id": "111"}), session, confirmed=False, is_admin=True)
    w.assert_not_awaited()
    assert "not confirmed" in result.lower()


# --- Resolving opaque registry ids + reading sensor history ---

@pytest.mark.asyncio
async def test_resolve_ids_maps_registry_ids():
    session = {"history": [], "pending_automation": None}
    async def fake_resolve(i):
        if i == "2b5e":
            return {"id": i, "type": "entity", "entity_id": "binary_sensor.desk"}
        raise Exception("404")
    with patch.object(tools.bridge, "resolve_id", new=fake_resolve):
        result = await tools.dispatch(make_block("resolve_ids", {"ids": ["2b5e", "nope"]}), session, confirmed=False, is_admin=True)
    assert "binary_sensor.desk" in result
    assert "nope" in result and "not found" in result.lower()


@pytest.mark.asyncio
async def test_get_history_returns_summary():
    session = {"history": [], "pending_automation": None}
    raw = [[{"entity_id": "binary_sensor.desk", "state": "on", "last_changed": "2026-10-21T12:00:00+00:00"}]]
    with patch.object(tools.bridge, "get_history", new=AsyncMock(return_value=raw)) as h:
        result = await tools.dispatch(make_block("get_history", {"entity_ids": ["binary_sensor.desk"], "hours": 48}), session, confirmed=False, is_admin=True)
    h.assert_awaited_once_with(["binary_sensor.desk"], 48)
    assert "time_in_state_min" in result


@pytest.mark.asyncio
async def test_new_proposal_during_edit_session_does_not_target_edited_entry():
    """Regression: asking for a new automation mid-edit must not overwrite the one being edited."""
    session = {"history": [], "pending_automation": {
        "id": "abc", "kind": "automation", "name": "Old", "description": "", "yaml": "alias: Old\n", "is_existing": True,
    }}
    await tools.dispatch(make_block("propose_automation", {
        "name": "Porch", "description": "d", "yaml": "alias: Porch\n",
    }), session, confirmed=False, is_admin=True)
    assert session["pending_automation"]["id"] != "abc"
    assert session["pending_automation"]["is_existing"] is False


@pytest.mark.asyncio
async def test_get_history_honors_zero_trigger_delay():
    session = {"history": [], "pending_automation": None}
    with patch.object(tools.bridge, "get_history", new=AsyncMock(return_value=[])), \
         patch.object(tools, "summarize", return_value={}) as s:
        await tools.dispatch(make_block("get_history", {
            "entity_ids": ["binary_sensor.x"], "trigger_delay_min": 0, "max_dropout_min": 8,
        }), session, confirmed=False, is_admin=True)
    assert s.call_args.kwargs == {"max_dropout_min": 8.0, "trigger_delay_min": 0.0}


def test_find_entities_matches_every_word_and_caps_the_list():
    def sensor(n, area=""):
        return {"entity_id": f"sensor.{n}", "state": "5", "area_name": area,
                "attributes": {"friendly_name": n.title(), "unit_of_measurement": "°C"}}

    found = tools._find_entities([sensor("window", "Hall"), sensor("window", "Attic"), sensor("door", "Hall")],
                                 "hall window")
    assert [(e["area"], e["state"]) for e in found["entities"]] == [("Hall", "5 °C")]

    many = tools._find_entities([sensor(f"s{i}") for i in range(100)], "")
    assert len(many["entities"]) == tools.MAX_FOUND
    assert many["more_not_shown"] == 100 - tools.MAX_FOUND


@pytest.mark.asyncio
@pytest.mark.parametrize("tool", [t for t in tools.TOOLS if t["input_schema"].get("required")], ids=lambda t: t["name"])
async def test_a_call_that_leaves_something_out_goes_back_to_the_model(tool):
    session = {"history": [], "pending_automation": None}
    said = str(await tools.dispatch(make_block(tool["name"], {}), session, confirmed=True, is_admin=True))
    assert "Nothing was done" in said and all(f"`{field}`" in said for field in tool["input_schema"]["required"])
