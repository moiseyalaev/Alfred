"""The home screen: does it show the home as it is, and do its controls follow the chat's rules?"""
import pytest

from evals.sandbox import AREAS, wait_until
from evals.test_people import member  # noqa: F401  a fixture


def rooms(app) -> dict[str, dict]:
    return {r["name"]: r for r in app.get("/api/home").raise_for_status().json()["rooms"]}


def devices(app) -> dict[str, dict]:
    return {d["id"]: d for r in rooms(app).values() for d in r["devices"]}


def press(app, entity_id: str, service: str, **more):
    return app.post("/api/devices", json={"entity_ids": [entity_id], "service": service, **more})


@pytest.fixture
def app(sandbox, home):
    sandbox.wait_for_bridge()
    return sandbox.app


def test_shows_every_room_with_its_devices(app):
    found = rooms(app)
    assert {name.lower() for name in found} == {name.lower() for name in AREAS}
    assert [d["id"] for d in found["Office"]["devices"]] == ["light.desk_lamp"]  # and no sensors


def test_shows_a_change_made_elsewhere(app, home):
    home.call("light.turn_off", entity_id="light.desk_lamp")
    assert wait_until(lambda: devices(app)["light.desk_lamp"]["state"] == "off", 10, "the home screen to follow")


def test_dims_a_light(app, home):
    assert press(app, "light.desk_lamp", "turn_on", data={"brightness_pct": 20}).json() == {"problem": None}
    assert home.brightness("light.desk_lamp") == 51


def test_the_door_unlocks_only_after_confirming(app, home):
    question = press(app, "lock.front_door", "unlock").json()["confirm"]
    assert "Front Door" in question["text"]
    assert home.changed() == {}
    assert app.post("/api/confirm", json={"id": question["id"]}).json() == {"problem": None}
    assert home.changed() == {"lock.front_door": "unlocked"}


def test_a_member_gets_no_way_around_the_rules(app, home, member):  # noqa: F811
    seen = devices(member)
    assert seen["light.desk_lamp"]["may_use"] and not seen["lock.front_door"]["may_use"]
    assert press(member, "lock.front_door", "unlock").status_code == 403
    assert member.get("/api/activity").status_code == 403
    assert home.changed() == {}
    assert press(member, "light.desk_lamp", "turn_off").json() == {"problem": None}
    assert home.changed() == {"light.desk_lamp": "off"}


def test_says_who_changed_something(app):
    def times_turned_on():
        changes = app.get("/api/activity").json()["changes"]
        return [c for c in changes if (c["id"], c["state"]) == ("light.hallway_light", "on")]

    before = times_turned_on()  # by earlier tests
    press(app, "light.hallway_light", "turn_on").raise_for_status()
    newer = wait_until(lambda: [c for c in times_turned_on() if c not in before], 10, "the change to be listed")
    assert newer[0]["by"] == "person"
