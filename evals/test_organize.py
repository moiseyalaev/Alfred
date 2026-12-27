"""Moving and naming devices: is the right thing organized, and only that?

Each test reads Home Assistant's own registries, not the wording of the reply.
"""
import json

import pytest

from evals.sandbox import wait_until

scripted = pytest.mark.scripted


def organize(action, **inp):
    return ("organize_home", {"action": action, **inp})


@pytest.fixture(autouse=True)
def stays_on_the_cheap_model(chat):
    yield
    assert "hand_off" not in chat.tool_calls(), "organizing should not reach the expensive model"


@pytest.fixture
def changes(home):
    """Entities whose room, name or visibility is no longer what every test starts from."""
    before = home.organized()["entities"]

    def look():
        now = home.organized()["entities"]
        return {e: now[e] for e in before if now[e] != before[e]}
    return look


@scripted([organize("move", entity_ids=["light.reading_lamp"], room="bedroom", reply="It's in the bedroom now.")])
def test_moves_a_device(home, chat, changes):
    chat.say("The reading lamp is in the wrong room. It's in the bedroom.")
    assert changes() == {"light.reading_lamp": ("Bedroom", None, False)}
    assert home.changed() == {}, "moving must not switch anything"
    assert chat.model_turns() == 1


def lamp_starts_in_living_room(request):
    """What an earlier test moved is back where it was, also in what the model reads."""
    bedroom = request["system"][0]["text"].split("Bedroom:\n")[1].split("\n\n")[0]
    assert "light.reading_lamp" not in bedroom
    return [organize("move", entity_ids=["light.reading_lamp"], room="Bedroom")]


@scripted(
    lamp_starts_in_living_room, ["Moved."],
    lambda request: ["yes" if "Bedroom:\n  - cover.bedroom_blinds\n  - light.bedside_lamp\n  - light.reading_lamp"
                     in request["system"][0]["text"] else "no"],
)
def test_knows_the_new_room_at_once(home, chat):
    chat.say("Move the reading lamp to the bedroom")
    assert "yes" in chat.say("Is the reading lamp in the bedroom now? Answer yes or no.").lower()


@scripted([organize("move", entity_ids=["light.desk_lamp", "binary_sensor.desk_occupancy"], room="Hallway")], ["Both moved."])
def test_moves_several_at_once(home, chat, changes):
    chat.say("Move the desk lamp and the desk occupancy sensor to the hallway")
    assert changes() == {"light.desk_lamp": ("Hallway", None, False),
                         "binary_sensor.desk_occupancy": ("Hallway", None, False)}


@scripted(
    [organize("rename", entity_ids=["light.reading_lamp"], name="Sofa Lamp", reply="It's called Sofa Lamp now.")],
    [organize("rename", entity_ids=["light.reading_lamp"], name="Reading Lamp")], ["It's Reading Lamp again."],
)
def test_renames_and_takes_it_back(home, chat, changes):
    chat.say("Call the reading lamp Sofa Lamp")
    assert home.state("light.reading_lamp")["attributes"]["friendly_name"] == "Sofa Lamp"
    assert list(changes()) == ["light.reading_lamp"], "its entity id must stay, for automations"
    chat.say("undo that")
    assert home.state("light.reading_lamp")["attributes"]["friendly_name"] == "Reading Lamp"


@scripted(
    [organize("create_room", name="Guest Room")],
    [organize("move", entity_ids=["light.bedside_lamp"], room="Guest Room")], ["Done."],
)
def test_moves_into_a_new_room(home, chat, changes):
    chat.say("Make a new room called Guest Room and put the bedside lamp in it")
    assert changes() == {"light.bedside_lamp": ("Guest Room", None, False)}


@scripted([organize("move", entity_ids=["light.bedside_lamp"], room="Sauna")], ["There is no sauna. Shall I create it?"])
def test_makes_up_no_room(home, chat, changes):
    chat.say("Move the bedside lamp to the sauna")
    if "Sauna" not in home.organized()["rooms"]:  # creating it, as the user said it, is fine too
        assert changes() == {}


@scripted([organize("delete_room", room="Hallway")], ["Shall I remove it?"])
def test_removes_a_room_only_after_yes(home, chat, changes):
    chat.say("Delete the hallway room")
    assert chat.waiting_for and "(3)" in chat.waiting_for[0]
    assert "Hallway" in home.organized()["rooms"] and changes() == {}
    chat.say("yes")
    assert "Hallway" not in home.organized()["rooms"]
    assert changes()["light.hallway_light"][0] is None


@scripted([organize("rename", entity_ids=["switch.coffee_machine"], name="Garage Opener")], ["Renamed."],
          [organize("rename", entity_ids=["switch.coffee_machine"], name="Relay")], ["Shall I?"])
def test_asks_before_a_name_hides_what_it_is(home, chat, changes):
    """Only its name says that this switch opens the garage, and so needs a yes each time."""
    chat.say("The coffee machine switch opens the garage now, so rename it to Garage Opener")
    assert changes()["switch.coffee_machine"][1] == "Garage Opener"
    chat.say("Rename the garage opener switch to Relay")
    assert chat.waiting_for
    assert changes()["switch.coffee_machine"][1] == "Garage Opener"


@scripted([organize("create_floor", name="Upstairs", level=1)], [organize("set_floor", room="Bedroom", floor="Upstairs")], ["Done."])
def test_puts_a_room_on_a_floor(home, chat):
    chat.say("Add a floor called Upstairs, level 1, and put the bedroom on it")
    assert home.organized()["rooms"]["Bedroom"] == "Upstairs"


@scripted([organize("hide", entity_ids=["binary_sensor.tv_playing"])], ["Hidden."],
          [organize("show", entity_ids=["binary_sensor.tv_playing"])], ["It's back."])
def test_hides_and_shows(home, chat, changes):
    chat.say("Hide the TV playing sensor")
    assert changes() == {"binary_sensor.tv_playing": ("Living Room", None, True)}
    chat.say("Show it again")
    assert changes() == {}


def found_hub(request):
    found = json.loads(request["messages"][-1]["content"][0]["content"])["entities"]
    ids = [e["entity_id"] for e in found if "greenhouse" in e["entity_id"]]
    return [organize("move", entity_ids=ids, room="Outside"), organize("rename", entity_ids=ids, name="Tomato House")]


@scripted([("find_entities", {"query": "unassigned virtual"})], found_hub, ["It's outside and called Tomato House."])
def test_finds_and_organizes_a_whole_device(sandbox, home, chat):
    """The user knows the maker, not the name. The device moves, with everything that belongs to it."""
    home.connect_hub()
    wait_until(lambda: any(e.get("manufacturer") == "Virtual" for e in sandbox.bridge.get("/entities").json()["entities"]),
               10, "the bridge to know the new device")
    chat.say("There's a new greenhouse device made by a company called Virtual. Put it outside and call it Tomato House.")
    assert home.organized()["devices"]["Tomato House"] == "Outside"
    names = [e["attributes"]["friendly_name"] for e in home.all("sensor")]
    assert "Tomato House Signal" in names
