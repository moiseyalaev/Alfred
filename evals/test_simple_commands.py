"""Commands that Home Assistant understands by itself: right, and without asking Claude."""
import pytest

from evals.sandbox import DEVICES

SHARED = [*DEVICES, "scene.movie_time", "climate.living_room_thermostat"]
HANDED_ON = "This one went to Claude."


@pytest.fixture(autouse=True)
def assist(sandbox, home):
    sandbox.share_with_assist(SHARED)
    yield
    sandbox.share_with_assist(SHARED, False)


@pytest.fixture(autouse=True)
def only_scripted(request):
    if request.config.getoption("--live"):
        pytest.skip("no case here needs the real model")


@pytest.mark.parametrize("command, expected", [
    ("turn off the desk lamp", {"light.desk_lamp": "off"}),
    ("Turn on the coffee machine.", {"switch.coffee_machine": "on"}),
    ("open the bedroom blinds", {"cover.bedroom_blinds": "open"}),
    ("lights out in the bedroom please", {"light.bedside_lamp": "off"}),
    ("turn off the lights in the living room", {"light.living_room_ceiling": "off", "light.reading_lamp": "off"}),
    ("movie time", {"light.living_room_ceiling": "off"}),
])
def test_a_plain_command_needs_no_model(home, chat, command, expected):
    assert chat.say(command)
    assert home.changed() == expected
    assert chat.tool_calls() == ["control_device"]


def test_sets_a_number(home, chat):
    assert "50%" in chat.say("set the reading lamp to 50 percent")
    assert home.brightness("light.reading_lamp") == pytest.approx(128, abs=2)
    chat.say("set the living room temperature to 21 degrees")
    assert home.state("climate.living_room_thermostat")["attributes"]["temperature"] == 21


def test_still_asks_before_unlocking(home, chat):
    assert chat.say("unlock the front door") == "Unlock Front Door?"
    assert home.changed() == {}
    assert chat.waiting_for
    chat.say("yes")
    assert home.changed() == {"lock.front_door": "unlocked"}


@pytest.mark.scripted([("control_device", {"entity_ids": ["light.reading_lamp"], "service": "turn_on",
                                           "data": {"brightness_pct": 20}})], ["Dimmed."])
def test_claude_knows_what_happened_before(home, chat):
    chat.say("set the reading lamp to 50 percent")
    chat.say("a lot dimmer please")
    assert home.brightness("light.reading_lamp") == pytest.approx(51, abs=2)


@pytest.mark.parametrize("command", [
    "turn on the porch light every day at sunset",
    "turn off the desk lamp in ten minutes",
    "turn off the desk lamp when I leave",
    "don't turn off the desk lamp",
    "turn off every light except the desk lamp",
    "turn off the desk lamp and the bedside lamp",
    "turn off the lamp",
    "turn on the sauna",
    "why did the hallway light come on last night?",
    "is the garage door closed?",
])
@pytest.mark.scripted([HANDED_ON])
def test_leaves_the_rest_to_claude(home, chat, command):
    assert chat.say(command) == HANDED_ON
    assert home.changed() == {}


@pytest.mark.scripted([HANDED_ON])
def test_never_does_half_of_a_room(sandbox, home, chat):
    sandbox.share_with_assist(["light.reading_lamp"], False)
    assert chat.say("turn off the lights in the living room") == HANDED_ON
    assert home.changed() == {}


@pytest.mark.scripted(["Which one do you mean?"], [HANDED_ON])
def test_an_answer_to_a_question_goes_to_claude(home, chat):
    chat.say("make it cozy")
    assert chat.say("movie time") == HANDED_ON
    assert home.changed() == {}
