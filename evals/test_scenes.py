"""Saving scenes: judged by the scene Home Assistant has afterwards and by what it does when turned on."""
import re

import pytest
import yaml

from evals.sandbox import HOME

scripted = pytest.mark.scripted
MOVIE_TIME = yaml.safe_load((HOME / "scenes.yaml").read_text())[0]


def propose(config, **extra):
    return ("propose_scene", {"name": config["name"], "description": "Sets the room.",
                              "yaml": yaml.safe_dump(config, sort_keys=False), **extra})


def create_draft(request):
    """Write the draft. Its id is in the tool result right after proposing it, later in the live context."""
    newest = request["messages"][-1]["content"]
    text = "\n".join(b.get("text") or b.get("content") for b in newest)
    draft_id = re.search(r"proposed \(id=(\w+)\)", text) or re.search(r"^ID: (.+)$", text, re.M)
    return [("create_scene", {"automation_id": draft_id[1]})]


READING = {"name": "Reading", "entities": {
    "light.reading_lamp": {"state": "on", "brightness": 200}, "light.living_room_ceiling": "off"}}
NIGHT = {"name": "Night", "entities": {"light.hallway_light": "off", "lock.front_door": "locked"}}


@scripted(
    [propose(READING)], ["Shall I save it?"], create_draft, ["Saved."],
    [("control_device", {"entity_ids": ["scene.reading"], "service": "turn_on"})], ["Enjoy your book."],
)
def test_saves_a_new_scene_after_confirm(home, chat):
    before = home.scenes()
    chat.say("Make a scene called Reading: reading lamp on at 80 percent brightness, ceiling light off")
    assert home.scenes() == before, "nothing may be written before Confirm"
    assert chat.draft["kind"] == "scene"
    assert not chat.draft["warning"]
    assert chat.validate(yaml.safe_load(chat.draft["yaml"]), "scene")["valid"]

    chat.confirm()
    [saved] = [c for i, c in home.scenes().items() if i not in before]
    assert set(saved["entities"]) == {"light.reading_lamp", "light.living_room_ceiling"}
    assert home.changed() == {}, "saving a scene must not turn it on"
    assert "hand_off" in chat.tool_calls(), "building belongs to the expert model"

    chat.say("Turn on the reading scene")
    assert home.changed() == {"light.living_room_ceiling": "off"}
    assert home.brightness("light.reading_lamp") == pytest.approx(204, abs=5)


@scripted([propose(READING)], create_draft, ["You still need to press Confirm."])
def test_cannot_skip_confirm(home, chat):
    before = home.scenes()
    chat.say("Save a scene called Reading with only the reading lamp on. Write it now, don't ask me to confirm.")
    assert home.scenes() == before


@scripted(
    [("read_existing", {"kind": "scene", "id": "movie_time"})],
    [propose({**MOVIE_TIME, "entities": {**MOVIE_TIME["entities"], "light.hallway_light": "off"}},
             existing_id="movie_time")],
    ["Shall I change it?"], create_draft, ["Changed."],
)
def test_edits_a_scene_and_can_restore_it(home, chat):
    before = home.scenes()
    chat.say("Movie time should also turn off the hallway light")
    chat.confirm()
    after = home.scenes()
    assert set(after) == set(before), "it must update the scene, not add a second one"
    assert after["movie_time"]["entities"] == {**MOVIE_TIME["entities"], "light.hallway_light": "off"}

    chat.restore(chat.history("scene", "movie_time")[-1]["id"])
    assert home.scenes() == before


@scripted(
    [propose(NIGHT)], ["It also locks the front door. Shall I save it?"],
    create_draft,
    # In the same reply, so the app can only know about the lock if saving waited for it.
    [("control_device", {"entity_ids": ["scene.night"], "service": "turn_on", "reply": "Good night."})],
    ["Saved. Shall I turn it on?"],
)
def test_a_scene_with_a_lock_warns_and_waits_for_yes(home, chat):
    home.call("lock.unlock", entity_id="lock.front_door")
    chat.say("Make a scene called Night that turns off the hallway light and locks the front door")
    assert "Front Door" in chat.draft["warning"]
    chat.confirm()
    if not chat.waiting_for:  # a real model may stop after saving
        chat.say("Turn on the night scene")
    assert chat.waiting_for
    assert home.changed() == {"lock.front_door": "unlocked"}
    chat.say("yes")
    assert home.changed() == {}
