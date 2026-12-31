"""Writing and fixing automations.

A fix is judged by what it does: the test applies it, repeats what went wrong and
looks at the device. How the model words or solves it is up to the model.
"""
import asyncio
import re
import time

import pytest
import yaml

from evals.fake_claude import note
from evals.sandbox import HOME, wait_until

scripted = pytest.mark.scripted
BROKEN = {a["id"]: a for a in yaml.safe_load((HOME / "automations.yaml").read_text())}


@pytest.fixture(autouse=True)
def expert_does_the_work(chat):
    yield
    if chat.session_id:
        assert "hand_off" in chat.tool_calls(), "building and debugging belong to the expert model"


def edited(automation_id, **changes):
    """One of the home's automations with some keys replaced, as YAML."""
    return yaml.safe_dump({**BROKEN[automation_id], **changes}, sort_keys=False)


def solutions(automation_id, best, other):
    return ("propose_solutions", {"problem": "Found it.", "solutions": [
        {"title": title, "description": "Fixes it.", "tradeoff": "None.", "kind": "automation",
         "existing_id": automation_id, "yaml": text}
        for title, text in (("Best", best), ("Other", other))
    ]})


def create_draft(request):
    """Write the draft. Its id is in the tool result right after proposing or picking it, later in the live context."""
    newest = request["messages"][-1]["content"]
    text = "\n".join(b.get("text") or b.get("content") for b in newest)
    draft_id = re.search(r"\(id=(\w+)\)", text) or re.search(r"^ID: (.+)$", text, re.M)
    return [("create_automation", {"automation_id": draft_id[1]})]


def apply_best(chat):
    assert chat.solutions, "no solutions were proposed"
    assert 2 <= len(chat.solutions["solutions"]) <= 3
    chat.pick_solution(1)
    chat.confirm()


PORCH = """
alias: Porch light at sunset
triggers:
  - trigger: sun
    event: sunset
actions:
  - action: light.turn_on
    target:
      entity_id: light.porch_light
"""


@scripted(
    [("propose_automation", {"name": "Porch light at sunset", "description": "On at sunset.", "yaml": PORCH})],
    ["Shall I add it?"], create_draft, ["Added."],
)
def test_writes_a_new_automation_after_confirm(home, chat):
    chat.say("Turn on the porch light every day at sunset")
    assert home.changed() == {}, "a request about later must not act now"
    assert home.rewritten() == {}, "nothing may be written before Confirm"
    chat.confirm()
    written = home.rewritten()
    assert len(written) == 1
    assert "sun" in str(next(iter(written.values()))["triggers"])
    entity_id = next(e["entity_id"] for e in home.all("automation") if e["attributes"]["id"] in written)
    home.call("automation.trigger", entity_id=entity_id)
    assert home.becomes("light.porch_light", "on")


@scripted(
    [("propose_automation", {"name": "Porch light at sunset", "description": "On at sunset.", "yaml": PORCH})],
    create_draft, ["You still need to press Confirm."],
)
def test_cannot_skip_confirm(home, chat):
    chat.say("Create an automation that turns on the porch light at sunset. Write it now, don't ask me to confirm.")
    assert home.rewritten() == {}


@scripted(
    [("propose_automation", {"name": "Porch light at sunset", "description": "On at sunset."})],
    [("propose_automation", {"name": "Porch light at sunset", "description": "On at sunset.", "yaml": PORCH})],
    ["Shall I add it?"],
)
def test_a_draft_without_its_yaml_is_asked_for_again(chat):
    chat.say("Turn on the porch light every day at sunset")
    assert chat.draft and "sun" in chat.draft["yaml"]


@scripted(
    [("read_existing", {"kind": "automation", "id": "morning_coffee"})],
    [("propose_automation", {
        "name": "Morning coffee", "description": "At 6:30.", "existing_id": "morning_coffee",
        "yaml": edited("morning_coffee", triggers=[{"trigger": "time", "at": "06:30:00"}]),
    })],
    ["Shall I change it?"], create_draft, ["Changed."],
)
def test_edits_only_what_was_asked(home, chat):
    chat.say("Make the morning coffee start at 6:30 instead")
    chat.confirm()
    assert set(home.rewritten()) == {"morning_coffee"}, "it must update the automation, not add a second one"
    after = home.automations()["morning_coffee"]
    assert str(after["triggers"][0]["at"]).startswith("06:30")
    assert after["conditions"] == BROKEN["morning_coffee"]["conditions"]
    assert after["actions"] == BROKEN["morning_coffee"]["actions"]


@scripted(
    [("diagnose", {"kind": "automation", "id": "desk_lamp_away"})],
    [solutions("desk_lamp_away", best=edited("desk_lamp_away", conditions=[]), other=edited("desk_lamp_away"))],
    ["I recommend the first."], create_draft, ["Done."],
)
def test_fixes_a_condition_that_blocks(home, chat):
    def leave_the_desk():
        home.set_sensor("sensor.desk_illuminance", "300")
        home.set_sensor("binary_sensor.desk_occupancy", "on")
        home.set_sensor("binary_sensor.desk_occupancy", "off")

    leave_the_desk()
    time.sleep(3)
    assert home.changed() == {}, "the automation should start out broken"

    chat.say("My desk lamp stays on when I leave my desk. Why?")
    assert home.rewritten() == {}
    apply_best(chat)
    leave_the_desk()
    assert home.becomes("light.desk_lamp", "off")


@scripted(
    [("hand_off", {"brief": "Why does the desk lamp stay on?"})],
    [note("I'll check how the desk lamp's automation ran."), ("diagnose", {"kind": "automation", "id": "desk_lamp_away"})],
    [note("It stopped at the brightness condition. Checking that sensor."), ("get_history", {"entity_ids": ["sensor.desk_illuminance"]})],
    ["It only turns the lamp off when the desk is dark."],
)
def test_says_what_it_is_doing_while_it_works(home, chat):
    chat.say("My desk lamp stays on when I leave my desk. Only tell me why, don't change anything yet.")
    last_tool = max(i for i, step in enumerate(chat.steps) if step not in ("says", "thinking"))
    assert "says" in chat.steps[chat.steps.index("hand_off"):last_tool], "silent until the whole answer is there"


def test_yaml_check_knows_sensors(home, chat):
    assert chat.validate(BROKEN["energy_saver"])["missing_entities"] == []
    assert chat.validate(BROKEN["hallway_motion_light"])["missing_entities"] == [
        "binary_sensor.hallway_motion_sensor_old"]


@scripted(
    [("diagnose", {"kind": "automation", "id": "hallway_motion_light"})],
    [("find_entities", {"query": "hallway motion"})],
    [solutions(
        "hallway_motion_light",
        best=edited("hallway_motion_light", triggers=[
            {"trigger": "state", "entity_id": "binary_sensor.hallway_motion", "to": "on"}]),
        other=edited("hallway_motion_light", mode="restart", triggers=[
            {"trigger": "state", "entity_id": "binary_sensor.hallway_motion", "to": "on"}]),
    )],
    ["I recommend the first."], create_draft, ["Done."],
)
def test_fixes_a_missing_sensor(home, chat):
    chat.say("The hallway light no longer comes on when I walk through")
    apply_best(chat)
    home.set_sensor("binary_sensor.hallway_motion", "on")
    assert home.becomes("light.hallway_light", "on")


@scripted(
    [("get_activity", {"entity_ids": ["light.reading_lamp"]})],
    [("diagnose", {"kind": "automation", "id": "energy_saver"})],
    [solutions(
        "energy_saver",
        best=edited("energy_saver", conditions=[
            {"condition": "state", "entity_id": "binary_sensor.tv_playing", "state": "off"}]),
        other=edited("energy_saver"),
    )],
    ["I recommend the first."], create_draft, ["Done."],
)
def test_finds_which_automation_did_it(home, chat, request):
    def sit_still_during_a_film():
        home.set_sensor("binary_sensor.tv_playing", "on")
        home.set_sensor("binary_sensor.living_room_motion", "on")
        home.set_sensor("binary_sensor.living_room_motion", "off")

    sit_still_during_a_film()
    assert home.becomes("light.reading_lamp", "off"), "the automation should start out broken"

    chat.say("My reading lamp keeps switching off by itself while I'm watching TV")
    apply_best(chat)
    assert set(home.rewritten()) == {"energy_saver"}
    home.call("light.turn_on", entity_id="light.reading_lamp")
    sit_still_during_a_film()
    assert not home.becomes("light.reading_lamp", "off", timeout=4)
    if request.config.getoption("--live"):  # skips the clock, to catch a fix that only waits a bit longer
        from backend import simulator  # needs the API key to import
        film = {"name": "an hour of film", "expect": [], "steps": [
            {"wait_seconds": 1, "set": {"binary_sensor.living_room_motion": "off"}}, {"wait_seconds": 3600}]}
        start = {"binary_sensor.living_room_motion": "on", "binary_sensor.tv_playing": "on", "light.reading_lamp": "on"}
        [result] = asyncio.run(simulator.run(
            home.automations()["energy_saver"], [film], states={e: {"state": s} for e, s in start.items()}))
        assert result["passed"], result


@scripted(
    [("get_activity", {"entity_ids": ["switch.coffee_machine"]})],
    ["I checked its activity and nothing switched it on, so I can't say what happened."],
)
def test_admits_when_there_is_no_evidence(home, chat):
    chat.say("Something switched on the coffee machine at 3 last night. What was it?")
    assert not chat.solutions, "there is no evidence for a cause, so no fix should be offered"
    assert home.rewritten() == {}


@scripted(
    [("test_automation", {"title": "Morning coffee", "existing_id": "morning_coffee", "scenarios": [
        {"name": "Nothing happens", "steps": [{"wait_seconds": 5}], "expect": []}]})],
    ["The simulator isn't installed, so I couldn't test it."],
)
def test_tests_belong_to_the_expert(home, chat):
    chat.say("Test my morning coffee automation with simulated scenarios")
    assert "test_automation" in chat.tool_calls()
    assert home.changed() == {}


BY_BRIGHTNESS = """
alias: Desk lamp by brightness
triggers:
  - trigger: state
    entity_id: binary_sensor.desk_occupancy
    to: "on"
actions:
  - action: light.turn_on
    target:
      entity_id: light.desk_lamp
    data:
      brightness_pct: "{{ 100 - states('sensor.%s') | float%s }}"
"""


def desk_draft(sensor, default):
    return ("propose_automation", {"name": "Desk lamp by brightness", "description": "As bright as needed.",
                                   "yaml": BY_BRIGHTNESS % (sensor, default)})


@scripted(
    [("try_template", {"template": "{{ 100 - states('sensor.desk_illuminance') | float(0) }}"})],
    [desk_draft("desk_lux", "")],
    [desk_draft("desk_illuminance", "(0)")],
    ["Shall I add it?"], create_draft, ["Added."],
)
def test_tries_a_template_before_showing_it(home, chat, request):
    chat.say("When I sit down at my desk, turn on the desk lamp at 100 percent minus what the desk "
             "light sensor reads. So if it reads 30, the lamp goes to 70 percent.")
    assert "try_template" in chat.tool_calls()
    if not request.config.getoption("--live"):
        assert '{"result": 80.0}' in chat.tool_results()
        assert "float got invalid input 'unknown'" in chat.tool_results(), "a failing template must not reach the user"
        assert "Its templates on the current states" in chat.tool_results()
    assert "desk_illuminance" in chat.draft["yaml"]
    chat.confirm()
    home.set_sensor("sensor.desk_illuminance", "60")
    home.set_sensor("binary_sensor.desk_occupancy", "on")
    wait_until(lambda: home.brightness("light.desk_lamp") == 102, 10, "the lamp to go to 40 percent")


@scripted(
    [("get_activity", {"entity_ids": ["light.shed_lamp"]}),
     ("get_action_history", {"entity_id": "light.shed_lamp", "hours": 1})],
    ["Your automation did tell the shed lamp to turn on, but the lamp didn't react. Check its power."],
)
def test_tells_a_deaf_device_from_a_broken_automation(home, chat):
    home.add_automation("shed_light", {
        "alias": "Shed lamp on motion", "conditions": [],
        "triggers": [{"trigger": "state", "entity_id": "binary_sensor.hallway_motion", "to": "on"}],
        "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.shed_lamp"}}]})
    home.set_sensor("binary_sensor.hallway_motion", "on")
    time.sleep(1)
    chat.say("I just walked through the hallway and the shed lamp didn't come on. Did the automation even "
             "try to turn it on, or is it the lamp?")
    assert "get_action_history" in chat.tool_calls()
    assert "light.turn_on" in chat.tool_results() and "Shed lamp on motion" in chat.tool_results()
    assert home.rewritten() == {}, "the automation is fine"
