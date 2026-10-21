from backend.context_builder import build_system_prompt


def test_prompt_includes_script_section_when_pending_script():
    prompt = build_system_prompt(
        entities=[],
        ha_version="2025.1",
        pending_automation={
            "id": "say_hi", "name": "Say Hi", "description": "", "yaml": "alias: Say Hi\nsequence: []\n",
            "kind": "script", "is_existing": False,
        },
        registry_available=True,
    )
    assert "Pending Script" in prompt
    assert "Say Hi" in prompt
    assert "propose_script" in prompt or "create_script" in prompt


def test_prompt_includes_edit_existing_block_when_is_existing():
    prompt = build_system_prompt(
        entities=[],
        ha_version="2025.1",
        pending_automation={
            "id": "sunset", "name": "Sunset", "description": "", "yaml": "alias: Sunset\n",
            "kind": "automation", "is_existing": True,
        },
        registry_available=True,
    )
    assert "editing an existing automation" in prompt.lower()
    assert "sunset" in prompt
    assert "overwrite" in prompt.lower()


def test_prompt_no_pending_section_when_none():
    prompt = build_system_prompt(entities=[], ha_version="2025.1", pending_automation=None)
    assert "Pending Automation" not in prompt
    assert "Pending Script" not in prompt


def test_prompt_explains_reading_and_editing_existing():
    prompt = build_system_prompt(entities=[], ha_version="2025.1", pending_automation=None)
    assert "list_existing" in prompt
    assert "read_existing" in prompt
    assert "existing_id" in prompt
