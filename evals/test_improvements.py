"""The workshop's "Suggest a change": does what Alfred counted lead to a change that works?"""
import json
import sqlite3
import time

import pytest

from evals.test_automations import create_draft
from evals.test_find_a_fix import act, fix, look, pulse, state, try_every_fix

HALLWAY = {
    "alias": "Hallway light on motion",
    "triggers": [state("binary_sensor.hallway_motion", "on")],
    "actions": [act("light.turn_on", "light.hallway_light")],
}
BOTH = {**HALLWAY, "actions": [act("light.turn_on", ["light.hallway_light", "light.porch_light"])]}


@pytest.fixture
def app(sandbox, home):
    sandbox.wait_for_bridge()
    sandbox.app.put("/api/ideas/watching", json={"on": True}).raise_for_status()
    sandbox.app.post("/api/ideas/look").raise_for_status()
    yield sandbox.app
    sandbox.app.request("DELETE", "/api/ideas").raise_for_status()


@pytest.mark.scripted(
    look("hallway_light_on_motion"),
    fix("hallway", BOTH, {**HALLWAY, "actions": [*HALLWAY["actions"], act("light.turn_on", "light.porch_light")]}),
    ["I recommend the first."], create_draft, ["Done."],
)
def test_someone_does_the_rest_by_hand(home, chat, app, sandbox):
    entity_id = home.add_automation("hallway", HALLWAY)
    # A week in which someone switched on the porch light too, at another time and after another delay each day
    midnight = time.time() // 86400 * 86400
    rows = []
    for day in range(1, 8):
        t = midnight - day * 86400 + (17 + day % 4) * 3600 + day * 137
        rows += [(t, "light.hallway_light", "on", "automation", entity_id), (t + 15 * day, "light.porch_light", "on", "unknown", None),
                 (t + 7200, "light.hallway_light", "off", "unknown", None), (t + 7300 + day * 60, "light.porch_light", "off", "unknown", None)]
    with sqlite3.connect(sandbox.dir / "changes.db", timeout=10) as db:
        db.executemany("INSERT OR REPLACE INTO changes VALUES (?, ?, ?, ?, ?)", rows)
    app.post("/api/ideas/look").raise_for_status()
    [found] = [i for i in app.get("/api/ideas").json()["improvements"] if i["entity_id"] == entity_id]
    # After the other tests, the motion sensor also counts as one that misses people
    assert found["why"].startswith("Someone does the rest by hand")

    before = home.changed()
    chat.say(found["ask"])
    assert "hand_off" in chat.tool_calls(), "improving an automation belongs to the expert model"
    assert home.rewritten() == {} and home.changed() == before, "looking must not change anything"

    def does_both():
        home.call("light.turn_off", entity_id=["light.hallway_light", "light.porch_light"])
        pulse(home, "binary_sensor.hallway_motion")
        # Waiting a minute first, or only after dark, is a fair suggestion too, but not one that can be tried here
        has_porch = "light.porch_light" in json.dumps(home.automations()["hallway"])
        return home.becomes("light.hallway_light", "on", timeout=3) and has_porch
    try_every_fix(chat, home, "hallway", does_both)
    assert not [i for i in app.get("/api/ideas").json()["improvements"] if i["entity_id"] == entity_id], "it was changed"
