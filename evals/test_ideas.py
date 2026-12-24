"""Ideas for automations: does the app read the real logbook, and tell people from automations?"""
import sqlite3

import pytest

from evals.sandbox import wait_until


@pytest.fixture
def app(sandbox, home):
    sandbox.wait_for_bridge()
    yield sandbox.app
    sandbox.app.request("DELETE", "/api/ideas").raise_for_status()


def test_notes_who_did_what_and_changes_nothing(app, home, sandbox):
    app.put("/api/ideas/watching", json={"on": True}).raise_for_status()
    home.add_automation("follow", {
        "alias": "Follow", "triggers": [{"trigger": "state", "entity_id": "binary_sensor.living_room_motion", "to": "on"}],
        "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.porch_light"}}]})
    home.call("light.turn_on", entity_id="light.hallway_light")
    home.set_sensor("binary_sensor.living_room_motion", "on")
    home.call("scene.turn_on", entity_id="scene.movie_time")
    states, automations = sandbox.states(), home.automations()

    def read():
        app.post("/api/ideas/look").raise_for_status()
        with sqlite3.connect(sandbox.dir / "changes.db") as db:
            rows = db.execute("SELECT entity_id, state, who, cause FROM changes ORDER BY at").fetchall()
        kept = {i: change for i, *change in rows}
        return "scene.movie_time" in kept and kept["light.hallway_light"][0] == "on" and kept

    kept = wait_until(read, 10, "the changes to be kept", interval=0.5)  # the logbook is asked up to the last whole second
    assert kept["light.hallway_light"] == ["on", "person", None]
    assert kept["light.porch_light"] == ["on", "automation", "automation.follow"]
    assert kept["scene.movie_time"] == ["used", "person", None]
    assert kept["light.living_room_ceiling"] == ["off", "scene", "scene.movie_time"]
    assert app.get("/api/ideas").json()["changes"] >= len(kept)
    assert sandbox.states() == states and home.automations() == automations
