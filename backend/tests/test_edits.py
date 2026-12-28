"""Putting the lines Claude wants to change into the complete automation."""
import pytest
import yaml

from backend import edits, versions
from backend.tests.test_diagnose import CONFIG, block, propose, solution
from backend import tools

TEXT = """\
alias: Evening
triggers:
- trigger: state
  entity_id: binary_sensor.hall
  to: 'on'
  for: 50
actions:
- action: light.turn_on
  target:
    entity_id: light.hall
- action: light.turn_on
  target:
    entity_id: light.porch
"""


def edit(old, new):
    return {"old": old, "new": new}


@pytest.mark.parametrize("change", [
    edit("  for: 50", "  for: 60"),
    edit("for: 50\n", "for: 60"),  # without the indentation
])
def test_changes_only_the_line_it_names(change):
    assert edits.apply(TEXT, [change]) == TEXT.replace("for: 50", "for: 60")


def test_several_edits_add_and_remove_lines():
    out = edits.apply(TEXT, [
        edit("    entity_id: light.porch", "    entity_id: light.porch\n  data:\n    brightness_pct: 40"),
        edit("  for: 50", ""),
    ])
    config = yaml.safe_load(out)
    assert "for" not in config["triggers"][0]
    assert config["actions"][1] == {"action": "light.turn_on", "target": {"entity_id": "light.porch"},
                                    "data": {"brightness_pct": 40}}
    assert config["actions"][0] == yaml.safe_load(TEXT)["actions"][0]


def test_lines_given_less_deep_keep_their_shape():
    out = edits.apply(TEXT, [edit("target:\n  entity_id: light.hall", "target:\n  entity_id: light.hall\ndata:\n  flash: short")])
    assert yaml.safe_load(out)["actions"][0]["data"] == {"flash": "short"}


@pytest.mark.parametrize("changes, why", [
    ([edit("  for: 5", "  for: 6")], "not in the YAML"),  # part of a line would turn 50 into 60
    ([edit("- action: light.turn_on", "- action: light.turn_off")], "2 times"),
    ([edit("", "mode: single")], "empty"),
    ([edit("  to: 'on'\n  for: 50", "  to: 'on'"), edit("  for: 50", "  for: 60")], "same lines"),
    ([edit("  for: 50", "  for: [")], "invalid"),
    ([edit("  for: 50", "  for: 50")], "change nothing"),
])
def test_what_does_not_fit_exactly_goes_back(changes, why):
    with pytest.raises(ValueError, match=why):
        edits.apply(TEXT, changes)


def test_long_templates_and_other_alphabets_can_be_quoted():
    text = versions.to_yaml({"alias": "Küche", "variables": {"x": "{{ states('sensor.a') }} " * 20}, "mode": "single"})
    assert "alias: Küche\n" in text
    assert yaml.safe_load(edits.apply(text, [edit("mode: single", "mode: restart")])) == {**yaml.safe_load(text), "mode": "restart"}


def with_edits(*changes, **more):
    return solution(yaml=None, edits=list(changes), **more)


ALIAS = "alias: Lights off"


async def test_a_fix_made_of_edits_is_a_complete_automation():
    session = {"pending_automation": None}
    call = with_edits(edit(ALIAS, "alias: Fixed"))
    await propose(session, call, solution())
    stored = session["solutions"]["solutions"][0]
    assert yaml.safe_load(stored["yaml"]) == {**CONFIG, "alias": "Fixed"} and "edits" not in stored
    assert "edits" in call and call["yaml"] is None, "the call is sent to Claude again, as it was written"
    await tools.dispatch(block("choose_solution", {"number": 1}), session, False, is_admin=True)
    assert session["pending_automation"]["yaml"] == stored["yaml"]


async def test_edits_build_on_what_the_user_changed_in_the_draft():
    session = {"pending_automation": {"id": "1001", "kind": "automation", "is_existing": True,
                                      "yaml": f"{ALIAS}\nmode: restart\n"}}
    await propose(session, with_edits(edit(ALIAS, "alias: Fixed")), solution())
    assert session["solutions"]["solutions"][0]["yaml"] == "alias: Fixed\nmode: restart\n"


@pytest.mark.parametrize("bad", [
    with_edits(edit("alias: Wrong", "alias: Fixed")),
    with_edits(edit(ALIAS, "alias: Fixed"), existing_id=None),
    solution(edits=[edit(ALIAS, "alias: Fixed")]),
])
async def test_edits_that_do_not_fit_are_not_shown(bad):
    session = {}
    told = await propose(session, solution(), bad)
    assert told.startswith("Nothing was shown") and "solution 2" in told and "solutions" not in session


async def test_the_answer_to_a_wrong_edit_has_the_yaml():
    assert ALIAS in await propose({}, with_edits(edit("alias: Wrong", "alias: Fixed")), solution())
