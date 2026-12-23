"""Automations in plain words: common spellings read well, and unknown ones never break it."""
import pytest

from backend.plain_words import MAX_LINES, Describer

NAMES = {
    "light.desk": "Desk lamp", "binary_sensor.hall": "Hall sensor", "sensor.lux": "Desk brightness", "person.ann": "Ann",
    "zone.home": "Home", "scene.film": "Film", "climate.hall": "Thermostat", "a" * 32: "Remote", "input_datetime.wake": "Wake time",
}
says = Describer(NAMES, {"binary_sensor.hall": "motion"})


@pytest.mark.parametrize("trigger, expected", [
    ({"trigger": "state", "entity_id": "binary_sensor.hall", "to": "off", "for": {"minutes": 5}}, "Hall sensor stops seeing movement for 5 minutes"),
    ({"platform": "state", "entity_id": ["light.desk"], "to": True}, "Desk lamp turns on"),
    ({"trigger": "state", "entity_id": "person.ann", "to": "not_home"}, "Ann becomes not home"),
    ({"trigger": "state", "entity_id": "light.gone_lamp"}, "“gone lamp” changes"),
    ({"trigger": "numeric_state", "entity_id": "sensor.lux", "above": 10, "below": 50}, "Desk brightness goes between 10 and 50"),
    ({"trigger": "time", "at": "07:00:00", "weekday": ["mon", "tue", "wed", "thu", "fri"]}, "It is 07:00 on a weekday"),
    ({"trigger": "time", "at": 27000}, "It is 07:30"),
    ({"trigger": "time", "at": [{"entity_id": "input_datetime.wake"}]}, "It is Wake time"),
    ({"trigger": "time_pattern", "minutes": "/15"}, "Every 15 minutes"),
    ({"trigger": "sun", "event": "sunset", "offset": "-00:30:00"}, "30 minutes before sunset"),
    ({"trigger": "sun", "event": "sunset"}, "At sunset"),
    ({"trigger": "zone", "entity_id": "person.ann", "zone": "zone.home", "event": "leave"}, "Ann leaves Home"),
    ({"trigger": "device", "device_id": "a" * 32, "type": "remote_button_short_press"}, "Remote: remote button short press"),
    ({"trigger": "light.turned_on", "target": {"entity_id": "light.desk"}}, "Desk lamp: light turned on"),
    ({"trigger": "state", "entity_id": "light.desk", "to": "on", "for": "{{ x }}"}, "Desk lamp turns on for a calculated time"),
    ({"alias": "Bedtime", "trigger": "time", "at": "22:00"}, "Bedtime"),
])
def test_when(trigger, expected):
    assert says.describe({"triggers": [trigger], "actions": []})["when"] == [expected]


@pytest.mark.parametrize("condition, expected", [
    ({"condition": "numeric_state", "entity_id": "sensor.lux", "below": 50}, "Desk brightness is below 50"),
    ({"condition": "time", "after": "22:00:00", "before": "06:00:00"}, "It is between 22:00 and 06:00"),
    ({"condition": "time", "weekday": ["sat", "sun"]}, "It is the weekend"),
    ({"condition": "time", "weekday": "mon"}, "It is Monday"),
    ({"or": [{"condition": "state", "entity_id": "light.desk", "state": "on"}, {"condition": "sun", "after": "sunset"}]},
     "Desk lamp is on or it is after sunset"),
    ({"condition": "not", "conditions": [{"condition": "state", "entity_id": "person.ann", "state": "home"}]}, "Not: Ann is home"),
    ("{{ is_state('light.desk', 'on') }}", "A calculation is true"),
])
def test_only_if(condition, expected):
    assert says.describe({"conditions": condition})["only_if"] == [expected]


@pytest.mark.parametrize("action, expected", [
    ({"action": "light.turn_on", "target": {"entity_id": "light.desk"}, "data": {"brightness_pct": 40}}, "Turn on Desk lamp at 40%"),
    ({"service": "light.turn_off", "data": {"entity_id": "light.desk"}}, "Turn off Desk lamp"),
    ({"action": "climate.set_temperature", "target": {"entity_id": "climate.hall"}, "data": {"temperature": 20}}, "Set Thermostat to 20°"),
    ({"action": "light.turn_off", "target": {"area_id": "living_room"}}, "Turn off living room"),
    ({"action": "scene.turn_on", "target": {"entity_id": "scene.film"}}, "Turn on the scene Film"),
    ({"action": "notify.mobile_app_phone", "data": {"message": "Hi"}}, "Send a message to mobile app phone"),
    ({"delay": "00:01:30"}, "Wait 1 minute and 30 seconds"),
    ({"if": [{"condition": "state", "entity_id": "light.desk", "state": "on"}], "then": [{"delay": 5}], "else": [{"stop": "x"}]},
     "If Desk lamp is on: wait 5 seconds; otherwise stop"),
    ({"choose": [{"conditions": "{{ a }}", "sequence": {"scene": "scene.film"}}]}, "If a calculation is true: turn on the scene Film"),
    ({"action": "light.turn_on", "target": "{{ x }}"}, "Something calculated"),
])
def test_then(action, expected):
    said = says.describe({"actions": [action]})["then"]
    assert len(said) == 1 and expected.lower() in said[0].lower()


def test_an_alarm_code_is_never_shown():
    config = {"actions": [{"action": "alarm_control_panel.alarm_disarm", "target": {"entity_id": "alarm_control_panel.a"}, "data": {"code": "9876"}}]}
    assert "9876" not in str(says.describe(config))


@pytest.mark.parametrize("config", [
    {"triggers": [{"trigger": "state", "entity_id": "sensor.alarm_code", "to": "4821"}]},
    {"triggers": [{"trigger": "numeric_state", "entity_id": "sensor.front_pin", "above": 4820}]},
    {"conditions": [{"condition": "state", "entity_id": "input_text.door", "state": "4821"}]},  # its name says code
    {"actions": [{"choose": [{"conditions": [{"condition": "state", "entity_id": "input_text.keypad", "state": ["4821"]}], "sequence": []}]}]},
    {"actions": [{"action": "light.turn_on", "target": {"entity_id": "light.a"}, "data": {"brightness_pct": "{{ 4821 }}"}}]},
    {"actions": [{"action": "climate.set_temperature", "target": {"entity_id": "climate.a"}, "data": {"temperature": "{{ 4821 }}"}}]},
    {"actions": [{"action": "{{ 'light.4821' }}"}]},
    {"triggers": [{"trigger": "time", "at": "{{ 4821 }}"}]},
    {"triggers": [{"trigger": "numeric_state", "entity_id": "sensor.a", "below": "{{ 4821 }}"}]},
])
def test_codes_and_templates_are_never_shown(config):
    said = str(Describer({"input_text.door": "Door code"}, {}).describe(config))
    assert "4821" not in said and "48" not in said and "{" not in said.strip("{}")


def test_an_email_address_is_never_shown():
    assert "ann" not in str(says.describe({"actions": [{"action": "notify.ann@example.com"}]}))


def test_shortens_long_automations_and_names_the_blueprint():
    assert len(says.describe({"actions": [{"delay": 1}] * 30})["then"]) == MAX_LINES + 1
    assert says.describe({"use_blueprint": {"path": "homeassistant/motion_light.yaml"}})["when"] == ["As the blueprint “motion light” says"]


@pytest.mark.parametrize("junk", [None, 5, "x", [], {}, [None], [5], [[]], {"trigger": 5}, {"delay": []}, {"choose": None}, {"if": 3},
                                  {"repeat": None}, {"action": 5}, {"trigger": "time", "at": None}, {"trigger": "numeric_state"},
                                  {"condition": "sun"}, {"condition": "state"}, {"for": [], "trigger": "state"}, {"trigger": "describe"}])
def test_survives_what_it_does_not_know(junk):
    for part in ("triggers", "conditions", "actions"):
        says.describe({part: junk})
