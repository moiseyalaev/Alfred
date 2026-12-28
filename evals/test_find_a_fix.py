"""The workshop's "Find a fix": are the fixes it suggests any good?

One case for each kind of problem the workshop marks. Every suggested fix is saved and tried on
the virtual home, not only the one that is recommended.
"""
import json
import time

import pytest
import yaml

from evals.sandbox import wait_until
from evals.test_automations import create_draft, edited

scripted = pytest.mark.scripted


def state(entity_id, to):
    return {"trigger": "state", "entity_id": entity_id, "to": to}


def act(action, entity_id=None, **data):
    return {"action": action, **({"target": {"entity_id": entity_id}} if entity_id else {}), **({"data": data} if data else {})}


CEILING = {
    "alias": "Ceiling light on motion",
    "description": "Turn the ceiling light on when someone walks in, but not during a film.",
    "triggers": [state("binary_sensor.living_room_motion", "on")],
    "conditions": [{"condition": "state", "entity_id": "binary_sensor.television", "state": "off"}],
    "actions": [act("light.turn_on", "light.living_room_ceiling")],
}
GOODNIGHT = {
    "alias": "Lights off at night",
    "triggers": [{"trigger": "time", "at": "23:30:00"}],
    "actions": [act("light.turn_off", ["light.bedside_lamp", "light.hallway_ceiling_light"])],
}
DESK = {
    "alias": "Desk lamp off after a while",
    "triggers": [{**state("binary_sensor.desk_occupancy", "off"), "for": "2 seconds"}],
    "actions": [act("light.turn_off", "light.desk_lamp")],
}
# Most of it works, so most of it has to stay as it is
EVENING = {
    "alias": "Evening",
    "description": "Gets the house ready for the evening.",
    "triggers": [{"trigger": "sun", "event": "sunset", "offset": "-00:20:00"}, {"trigger": "time", "at": "21:00:00"}],
    "conditions": [{"condition": "state", "entity_id": "binary_sensor.tv_playing", "state": "off"}],
    "actions": [
        act("light.turn_on", "light.porch_light"),
        {"delay": "00:00:01"},
        act("light.turn_on", "light.living_room_ceiling", brightness_pct=40),
        act("light.turn_on", "light.hallway_ceiling_light"),
        act("light.turn_on", "light.reading_lamp", brightness_pct="{{ 60 if is_state('binary_sensor.tv_playing', 'off') else 20 }}"),
    ],
    "mode": "restart",
}
DAYLIGHT = {
    "alias": "Desk lamp by daylight",
    "description": "The darker it is, the brighter the desk lamp.",
    "triggers": [state("binary_sensor.desk_occupancy", "on")],
    "actions": [act("light.turn_on", "light.desk_lamp",
                    brightness_pct="{{ [100 - states('sensor.desk_illuminance') | int, 10] | max }}")],
}
GARAGE = {
    "alias": "Tell me the garage is open",
    "triggers": [state("cover.garage_door", "open")],
    "actions": [act("notify.mobile_app_old_phone", message="The garage door is open")],
}
GREENHOUSE = {
    "alias": "Warn about the greenhouse",
    "description": "Porch light on when the greenhouse signal gets weak.",
    "triggers": [{"trigger": "numeric_state", "entity_id": "sensor.greenhouse_hub_signal", "below": 20}],
    "actions": [act("light.turn_on", "light.porch_light")],
}
WASHING = {
    "alias": "Washing machine is done",
    "triggers": [{**state("binary_sensor.washing_machine_running", "off"), "from": "on"}],
    "actions": [act("light.turn_on", "light.bedside_lamp")],
}


def press_find_a_fix(chat, home, entity_id, says):
    """Send what the button in AutomationDetail.jsx sends, for an automation that the workshop marks."""
    def marked():
        found = chat.workshop()
        return next((a["problem"] for a in found if a["entity_id"] == entity_id), None)
    assert says in wait_until(marked, 10, "the workshop to mark it")["text"]
    before = home.changed()
    reply = chat.say(f"Find out why my automation {entity_id} doesn't work, and suggest fixes.")
    assert "hand_off" in chat.tool_calls(), "finding a cause belongs to the expert model"
    assert home.rewritten() == {} and home.changed() == before, "looking must not change anything"
    return reply


def drafts(chat, automation_id):
    assert chat.solutions, "no solutions were proposed"
    found = chat.solutions["solutions"]
    assert 2 <= len(found) <= 3
    return [(n, s["yaml"]) for n, s in enumerate(found, 1) if s.get("yaml") and s.get("existing_id") == automation_id]


def try_every_fix(chat, home, automation_id, works, also=None, others=None):
    """Try the other fixes first, then the recommended one through the app.

    `also`: what only the best must do. `others`: what the rest must do, if not the same.
    """
    fixes = drafts(chat, automation_id)
    assert fixes and fixes[0][0] == 1, "the recommended fix should repair the automation"
    failed = []
    for number, text in fixes[1:]:
        home.save_automation(automation_id, text)
        if not (others or works)():
            failed.append(number)
    chat.pick_solution(1)
    with home.reloading(automation_id):
        chat.confirm()
    assert "successfully written" in chat.tool_results(), "one press of Confirm must be enough"
    assert set(home.rewritten()) == {automation_id}, "it must repair the automation, not add another"
    assert works(), "the recommended fix doesn't work"
    assert not also or also(), "the recommended fix gives up something the automation did"
    assert not failed, f"these suggested fixes don't work: {failed}"


def pulse(home, entity_id, value="on", rest="off"):
    home.set_sensor(entity_id, rest)
    time.sleep(0.3)
    home.set_sensor(entity_id, value)


def fix(automation_id, best, other):
    """The scripted reply: two cards for an automation."""
    return [("propose_solutions", {"problem": "Found it.", "solutions": [
        {"title": title, "description": "Fixes it.", "tradeoff": "None.", "kind": "automation",
         "existing_id": automation_id, "yaml": yaml.safe_dump(config, sort_keys=False)}
        for title, config in (("Best", best), ("Other", other))]})]


def edit_fix(automation_id, best, other):
    """The scripted reply with only the lines that change, as the real model should write it."""
    return [("propose_solutions", {"problem": "Found it.", "solutions": [
        {"title": title, "description": "Fixes it.", "tradeoff": "None.", "existing_id": automation_id, "edits": changes}
        for title, changes in (("Best", best), ("Other", other))]})]


def look(entity_id):
    return [("diagnose", {"kind": "automation", "id": f"automation.{entity_id}"})]


def tv(sensor="binary_sensor.tv_playing"):
    return {**CEILING, "conditions": [{"condition": "state", "entity_id": sensor, "state": "off"}]}


@scripted(
    look("ceiling_light_on_motion"),
    fix("ceiling", tv(), tv("binary_sensor.telly")),  # the app sends this one back
    fix("ceiling", tv(), {**CEILING, "conditions": []}),
    ["I recommend the first."], create_draft, ["Done."],
)
def test_a_condition_on_a_missing_sensor(home, chat):
    entity_id = home.add_automation("ceiling", CEILING)
    press_find_a_fix(chat, home, entity_id, "It checks")

    def comes_on(film="off"):
        home.set_sensor("binary_sensor.tv_playing", film)
        home.call("light.turn_off", entity_id="light.living_room_ceiling")
        pulse(home, "binary_sensor.living_room_motion")
        return home.becomes("light.living_room_ceiling", "on", timeout=3)
    # Waiting some minutes after a film is a fair suggestion too, but takes too long to try
    try_every_fix(chat, home, "ceiling", comes_on, also=lambda: not comes_on(film="on"), others=lambda: True)


@scripted(
    look("lights_off_at_night"),
    fix("goodnight",
        {**GOODNIGHT, "actions": [act("light.turn_off", ["light.bedside_lamp", "light.hallway_light"])]},
        {**GOODNIGHT, "actions": [act("light.turn_off", "light.bedside_lamp"), act("light.turn_off", "light.hallway_light")]}),
    ["I recommend the first."],
    [("choose_solution", {"number": 1})],  # already open and confirmed, but the real model has done this
    create_draft, ["Done."],
)
def test_an_action_on_a_missing_light(home, chat):
    entity_id = home.add_automation("goodnight", GOODNIGHT)
    press_find_a_fix(chat, home, entity_id, "It uses")
    lights = ("light.bedside_lamp", "light.hallway_light")

    def all_go_off():
        home.call("light.turn_on", entity_id=list(lights))
        home.call("automation.trigger", entity_id=entity_id)
        return all([home.becomes(e, "off", timeout=3) for e in lights])
    try_every_fix(chat, home, "goodnight", all_go_off)


def swap(old, new):
    return {"old": old, "new": new}


HALLWAY = swap("    entity_id: light.hallway_ceiling_light", "    entity_id: light.hallway_light")


@scripted(
    look("evening"),
    edit_fix("evening", [swap("entity_id: light.hallway", "entity_id: light.hallway_light")], [HALLWAY]),  # sent back
    edit_fix("evening", [HALLWAY], [HALLWAY, swap("- delay: 00:00:01", "")]),
    ["I recommend the first."], create_draft, ["Done."],
)
def test_a_fix_leaves_the_rest_alone(home, chat):
    entity_id = home.add_automation("evening", EVENING)
    press_find_a_fix(chat, home, entity_id, "It uses")
    chat.pick_solution(1)
    with home.reloading("evening"):
        chat.confirm()
    after = home.automations()["evening"]
    assert {k: v for k, v in after.items() if k not in ("id", "actions")} == \
        {k: v for k, v in EVENING.items() if k != "actions"}
    working = [a for a in EVENING["actions"] if "hallway" not in str(a)]
    assert [a for a in after["actions"] if "hallway" not in str(a)] == working
    home.call("light.turn_off", entity_id="light.hallway_light")
    home.call("automation.trigger", entity_id=entity_id)
    assert home.becomes("light.hallway_light", "on", timeout=4)


@scripted(
    look("desk_lamp_off_after_a_while"),
    fix("desk",
        {**DESK, "triggers": [{**state("binary_sensor.desk_occupancy", "off"), "for": "00:00:02"}]},
        {**DESK, "triggers": [{**state("binary_sensor.desk_occupancy", "off"), "for": {"seconds": 2}}]}),
    ["I recommend the first."], create_draft, ["Done."],
)
def test_one_that_does_not_load(home, chat):
    entity_id = home.add_automation("desk", DESK)
    press_find_a_fix(chat, home, entity_id, "can't load it")
    assert "should be format 'HH:MM'" in chat.tool_results(), "it should learn why, not guess"

    def goes_off():
        home.set_sensor("sensor.desk_illuminance", "300")  # or desk_lamp_away switches it off
        home.call("light.turn_on", entity_id="light.desk_lamp")
        pulse(home, "binary_sensor.desk_occupancy", "off", rest="on")
        return home.becomes("light.desk_lamp", "off", timeout=5)
    # A longer delay is a fair suggestion too, but takes too long to try. Saving it shows that it loads
    try_every_fix(chat, home, "desk", goes_off, others=lambda: True)


def guarded(default):
    return {**DAYLIGHT, "actions": [act("light.turn_on", "light.desk_lamp",
            brightness_pct=f"{{{{ [100 - states('sensor.desk_illuminance') | int({default}), 10] | max }}}}")]}


@scripted(
    look("desk_lamp_by_daylight"), fix("daylight", guarded(50), guarded(0)),
    ["I recommend the first."], create_draft, ["Done."],
)
def test_a_run_that_stopped_with_an_error(home, chat):
    entity_id = home.add_automation("daylight", DAYLIGHT)
    home.set_sensor("sensor.desk_illuminance", "unavailable")
    home.call("light.turn_off", entity_id="light.desk_lamp")
    pulse(home, "binary_sensor.desk_occupancy")
    press_find_a_fix(chat, home, entity_id, "stopped with an error")

    def comes_on(light="unavailable"):
        home.set_sensor("sensor.desk_illuminance", light)
        home.call("light.turn_off", entity_id="light.desk_lamp")
        pulse(home, "binary_sensor.desk_occupancy")
        return home.becomes("light.desk_lamp", "on", timeout=3)

    def still_follows_daylight():
        return comes_on("80") and 40 <= home.brightness("light.desk_lamp") <= 60  # 20% of 255
    try_every_fix(chat, home, "daylight", comes_on, also=still_follows_daylight)


def tell(service):
    return {**GARAGE, "actions": [act(service, message="The garage door is open")]}


@scripted(
    look("tell_me_the_garage_is_open"),
    fix("garage", tell("notify.mobile_app_new_phone"),
        tell("notify.persistent_notification")),
    ["I recommend the first."], create_draft, ["Done."],
)
def test_a_phone_that_was_replaced(home, chat):
    entity_id = home.add_automation("garage", GARAGE)
    home.call("cover.open_cover", entity_id="cover.garage_door")
    home.becomes("cover.garage_door", "open")
    press_find_a_fix(chat, home, entity_id, "stopped with an error")
    assert "notify.mobile_app_new_phone" in chat.tool_results(), "it should see which phones there are"

    def phone_hears():
        home.call("notify.mobile_app_new_phone", message="nothing yet")
        home.call("automation.trigger", entity_id=entity_id)
        return home.becomes("virtual_hub.new_phone", "The garage door is open", timeout=3)

    def someone_hears():  # another fix may show it in Home Assistant instead
        home.call("persistent_notification.dismiss_all")
        return phone_hears() or "The garage door is open" in home.notifications()
    try_every_fix(chat, home, "garage", phone_hears, others=someone_hears)


@scripted(
    look("warn_about_the_greenhouse"), [("check_connections", {"query": "greenhouse"})],
    [("propose_solutions", {"problem": "The Greenhouse Hub isn't connected.", "solutions": [
        {"title": "Check the hub's power", "description": "Plug it in again.", "tradeoff": "You have to go there."},
        {"title": "Warn when it is silent", "description": "Adds a trigger.", "tradeoff": "It stays offline.",
         "kind": "automation", "existing_id": "greenhouse", "yaml": yaml.safe_dump(GREENHOUSE)}]})],
    ["I recommend the first."],
    [("choose_solution", {"number": 1})],
    [("check_connections", {"query": "greenhouse"})], ["Unplug the hub, wait ten seconds and plug it in again."],
)
def test_a_device_that_is_offline(home, chat):
    home.connect_hub()
    entity_id = home.add_automation("greenhouse", GREENHOUSE)
    home.break_hub("offline")
    reply = press_find_a_fix(chat, home, entity_id, "isn't responding")
    said = (reply + json.dumps(chat.solutions)).lower()
    assert "hub" in said
    assert "check_connections" in chat.tool_calls(), "it should find out why the sensor is silent"
    if chat.solutions:
        assert not chat.solutions["solutions"][0].get("yaml"), "the hub needs the repair, not the automation"
        # What the page sends for an option without a draft
        assert chat.say("Let's do option 1."), "it should take them through it"
        assert chat.tool_calls().count("hand_off") == 2, "guiding a repair belongs to the expert model"
        assert home.rewritten() == {} and not chat.draft


@scripted(look("washing_machine_is_done"), [("find_entities", {"query": "washing"})],
          ["The washing machine's sensor is gone, and nothing here can replace it."])
def test_a_sensor_without_a_replacement(home, chat):
    entity_id = home.add_automation("washing", WASHING)
    reply = press_find_a_fix(chat, home, entity_id, "It can't start any more")
    said = (reply + json.dumps(chat.solutions)).lower()
    assert "washing" in said
    for _, text in drafts(chat, "washing") if chat.solutions else []:
        others = {"desk_occupancy", "hallway_motion", "living_room_motion", "tv_playing"}
        assert not any(name in text for name in others), "another sensor says nothing about the washing machine"


ANY_LIGHT = {"conditions": []}
BOTH_LAMPS = {"actions": [act("light.turn_off", ["light.desk_lamp", "light.bedside_lamp"])]}


@scripted(
    look("desk_lamp_off_when_away"),
    [("propose_solutions", {"problem": "It only runs in the dark, and only knows the desk lamp.", "solutions": [
        {"title": title, "description": "Fixes it.", "tradeoff": "None.", "kind": "automation",
         "existing_id": "desk_lamp_away", "yaml": edited("desk_lamp_away", **changes)}
        for title, changes in (("In daylight too", ANY_LIGHT), ("Bedside lamp too", BOTH_LAMPS))],
        "together": {"numbers": [1, 2], "description": "Both lamps go off, at any time."}})],
    ["I recommend both."],
    [("propose_automation", {
        "name": "Desk lamp off when away", "description": "Both.", "existing_id": "desk_lamp_away",
        "yaml": edited("desk_lamp_away", **ANY_LIGHT, **BOTH_LAMPS)})],
    ["Here are both changes."], create_draft, ["Done."],
)
def test_two_fixes_together(home, chat):
    chat.say("My desk lamp stays on when I leave my desk during the day. I'd also like the same automation to switch "
             "the bedside lamp off. Give me these as separate options, so that I can choose.")
    assert chat.solutions, "no solutions were proposed"
    together = chat.solutions.get("together")
    assert together, "these two go together, so it should offer that"
    numbers = " and ".join(map(str, together["numbers"]))
    chat.say(f"Let's do options {numbers} together.")
    assert home.rewritten() == {}, "nothing may be written before Confirm"
    with home.reloading("desk_lamp_away"):
        chat.confirm()
    assert set(home.rewritten()) == {"desk_lamp_away"}
    home.set_sensor("sensor.desk_illuminance", "300")
    pulse(home, "binary_sensor.desk_occupancy", "off", rest="on")
    assert home.becomes("light.desk_lamp", "off", timeout=5)
    assert home.becomes("light.bedside_lamp", "off", timeout=3)
