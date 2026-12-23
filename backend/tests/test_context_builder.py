from backend.context_builder import build_chat_prompt, build_expert_prompt, build_turn_context


def test_prompt_includes_script_section_when_pending_script():
    prompt = build_turn_context(
        entities=[],
        pending_automation={
            "id": "say_hi", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\nsequence: []\n",
            "kind": "script", "is_existing": False,
        },
    )
    assert "Pending Script" in prompt
    assert "Say Hi" in prompt
    assert "propose_script" in prompt or "create_script" in prompt


def test_prompt_includes_edit_existing_block_when_is_existing():
    prompt = build_turn_context(
        entities=[],
        pending_automation={
            "id": "sunset", "name": "Sunset", "description": "", "yaml": "alias: Sunset\n",
            "kind": "automation", "is_existing": True,
        },
    )
    assert "editing an existing automation" in prompt.lower()
    assert "sunset" in prompt
    assert "overwrite" in prompt.lower()


def test_prompt_no_pending_section_when_none():
    prompt = build_turn_context(entities=[], pending_automation=None)
    assert "Pending Automation" not in prompt
    assert "Pending Script" not in prompt


def test_prompt_explains_reading_and_editing_existing():
    prompt = build_expert_prompt(entities=[], ha_version="2025.1")
    assert "list_existing" in prompt
    assert "read_existing" in prompt
    assert "existing_id" in prompt


def entity(entity_id, state, name=""):
    return {"entity_id": entity_id, "state": state, "area_name": "Office", "attributes": {"friendly_name": name}}


def test_prompts_stay_the_same_when_states_or_order_change():
    before = [entity("light.desk", "on", "Desk"), entity("light.shelf", "off", "Shelf")]
    after = [entity("light.shelf", "on", "Shelf"), entity("light.desk", "off", "Desk")]
    for build in (build_chat_prompt, build_expert_prompt):
        for registry_available in (True, False):
            assert build(before, registry_available=registry_available) == build(
                after, registry_available=registry_available)
    assert build_turn_context(before) != build_turn_context(after)


def test_live_states_leave_out_the_usual_ones():
    context = build_turn_context([
        entity("light.desk", "on"), entity("light.shelf", "off"), entity("switch.fan", "unavailable"),
        entity("automation.night", "on"), entity("automation.old", "off"), entity("scene.movie", "2026-01-01"),
    ])
    assert "on: light.desk\n" in context
    assert "unavailable: switch.fan" in context
    assert "off: automation.old" in context
    for usual in ("light.shelf", "automation.night", "scene.movie"):
        assert usual not in context


def test_the_list_of_the_home_is_short():
    lamp = {**entity("light.desk_lamp", "on", "Desk lamp"), "device_name": "Hue 1", "manufacturer": "Signify"}
    led = {**entity("switch.plug_led", "on", "Plug LED"), "category": "config"}
    member = {**entity("light.spot_1", "on", "Spot"), "hidden": True}
    for build in (build_chat_prompt, build_expert_prompt):
        prompt = build([lamp, led, member])
        assert "Office:\n  - light.desk_lamp\n" in prompt, "no heading for one entity, no name that repeats the id"
        assert "plug_led" not in prompt and "spot_1" not in prompt
    assert "plug_led" not in build_turn_context([lamp, led, member])
    assert "light.spot_1 (Reading corner)" in build_chat_prompt([entity("light.spot_1", "on", "Reading corner")])
