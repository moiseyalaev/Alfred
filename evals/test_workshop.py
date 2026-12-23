"""The workshop: does it say what each automation does, find the broken one and repair a connection?"""
import pytest

from evals.sandbox import wait_until
from evals.test_people import member  # noqa: F401  a fixture


@pytest.fixture
def app(sandbox, home):
    sandbox.wait_for_bridge()
    return sandbox.app


def automations(app) -> dict[str, dict]:
    return {a["id"]: a for a in app.get("/api/workshop").raise_for_status().json()["automations"]}


def connection(app) -> dict:
    return next(c for c in app.get("/api/connections").raise_for_status().json()["connections"] if c["integration"] == "virtual_hub")


def test_finds_the_automation_that_waits_for_a_missing_sensor(app):
    found = automations(app)
    assert {i for i, a in found.items() if a["problem"]} == {"hallway_motion_light"}
    assert found["hallway_motion_light"]["problem"]["part"] == "when"
    assert found["desk_lamp_away"]["steps"]["only_if"] == ["Desk Illuminance is below 50"]


def test_shows_that_a_condition_stopped_a_run(app, home):
    before = len(automations(app)["desk_lamp_away"]["runs"])
    home.set_sensor("sensor.desk_illuminance", "200")
    home.set_sensor("binary_sensor.desk_occupancy", "on")
    home.set_sensor("binary_sensor.desk_occupancy", "off")

    def stopped():
        runs = automations(app)["desk_lamp_away"]["runs"]
        return runs and (len(runs) > before or before == 5) and runs[0]["result"] == "held"
    assert wait_until(stopped, 10, "the run to be listed")


def test_shows_an_edit_made_in_home_assistant(app, home, sandbox):
    assert automations(app)["morning_coffee"]["name"] != "Edited"
    config = home.automations()["morning_coffee"]
    sandbox.ha.post("/api/config/automation/config/morning_coffee", json={**config, "alias": "Edited"}).raise_for_status()
    assert wait_until(lambda: automations(app)["morning_coffee"]["name"] == "Edited", 10, "the edit to be shown")


def test_turns_an_automation_off_and_on(app, home):
    entity_id = automations(app)["morning_coffee"]["entity_id"]
    for service, state in (("turn_off", False), ("turn_on", True)):
        assert app.post("/api/devices", json={"entity_ids": [entity_id], "service": service}).json() == {"problem": None}
        assert wait_until(lambda: automations(app)["morning_coffee"]["is_on"] is state, 10, service)


def test_repairs_a_connection_only_after_a_yes(app, home):
    home.connect_hub()
    home.break_hub("offline")
    broken = wait_until(lambda: (c := connection(app))["level"] == "problem" and c, 10, "the hub to be listed as broken")
    home.call("virtual_hub.set_mode", mode="ok")
    question = app.post("/api/repairs", json=broken["repair"]).json()["confirm"]
    assert connection(app)["level"] == "problem"
    assert app.post("/api/confirm", json={"id": question["id"]}).json() == {"problem": None}
    assert wait_until(lambda: connection(app)["level"] == "ok", 10, "the hub to be connected")


def test_members_see_none_of_it(app, member):  # noqa: F811
    assert {member.get(f"/api/{path}").status_code for path in ("workshop", "connections")} == {403}
    assert member.post("/api/repairs", json={"action": "restart_home_assistant"}).status_code == 403
    assert member.post("/api/devices", json={"entity_ids": ["automation.morning_coffee"], "service": "turn_off"}).status_code == 403
