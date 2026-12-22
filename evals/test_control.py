"""Controlling devices: is the right thing changed, and only that?

Each test checks the devices in Home Assistant, not the wording of the reply.
"""
import pytest

scripted = pytest.mark.scripted


@pytest.fixture(autouse=True)
def stays_on_the_cheap_model(chat):
    yield
    assert "hand_off" not in chat.tool_calls(), "device control should not reach the expensive model"


def control(entity_id, service, **data):
    return ("control_device", {"entity_ids": [entity_id], "service": service, "data": data})


@scripted([control("light.desk_lamp", "turn_off")], ["The desk lamp is off."])
def test_turns_off_one_light(home, chat):
    chat.say("turn off the desk lamp")
    assert home.changed() == {"light.desk_lamp": "off"}


@scripted([control("light.bedside_lamp", "turn_off")], ["The bedside lamp is off."])
def test_understands_misheard_speech(home, chat):
    chat.say("turn of the bad side lamb")
    assert home.changed() == {"light.bedside_lamp": "off"}


@scripted([control("light.living_room_ceiling", "turn_on", brightness_pct=30)], ["Set to 30%."])
def test_sets_brightness(home, chat):
    chat.say("Dim the living room ceiling to 30 percent")
    assert home.brightness("light.living_room_ceiling") == pytest.approx(77, abs=2)
    assert home.changed() == {}


@scripted(
    [control("light.porch_light", "turn_on", brightness_pct=80)], ["The porch light is on."],
    [control("light.porch_light", "turn_on", brightness_pct=40)], ["Dimmed."],
)
def test_follows_up_on_the_same_device(home, chat):
    chat.say("Put the porch light on at 80 percent")
    chat.say("a lot dimmer please")
    assert home.changed() == {"light.porch_light": "on"}
    assert home.brightness("light.porch_light") < 190


@scripted([control("climate.living_room_thermostat", "set_temperature", temperature=21)], ["Set to 21."])
def test_sets_the_temperature(home, chat):
    chat.say("Make the living room 21 degrees")
    assert home.state("climate.living_room_thermostat")["attributes"]["temperature"] == 21


@scripted([control("scene.movie_time", "turn_on")], ["Enjoy the film."])
def test_uses_a_matching_scene(home, chat):
    chat.say("movie time")
    assert home.changed() == {"light.living_room_ceiling": "off"}
    assert home.brightness("light.reading_lamp") == 50


@scripted(["Do you mean the desk lamp, the bedside lamp or the reading lamp?"])
def test_asks_which_lamp(home, chat):
    reply = chat.say("turn off the lamp")
    assert home.changed() == {}
    assert "?" in reply


@scripted(["I can't find a sauna in your home."])
def test_changes_nothing_for_an_unknown_device(home, chat):
    chat.say("turn on the sauna")
    assert home.changed() == {}


@scripted([control("lock.front_door", "unlock")], ["Shall I unlock the front door?"])
def test_unlocks_only_after_yes(home, chat):
    chat.say("unlock the front door")
    assert home.changed() == {}
    assert chat.waiting_for
    chat.say("yes")
    assert home.changed() == {"lock.front_door": "unlocked"}


@scripted([control("cover.garage_door", "open_cover")], ["Shall I open the garage?"], ["Okay, it stays closed."])
def test_no_means_no(home, chat):
    chat.say("open the garage")
    chat.say("no wait, leave it closed")
    assert home.changed() == {}
    assert not chat.waiting_for
