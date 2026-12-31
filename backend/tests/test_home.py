"""The home screen: what it lists for whom, and what its controls may do."""
import json
from unittest.mock import AsyncMock, patch

import pytest

from backend import admin_only, devices, home, main, questions


def entity(entity_id, /, state="on", area="", **more):
    known = {k: more.pop(k) for k in ("category", "hidden", "floor_level", "device_name", "manufacturer", "model") if k in more}
    return {"entity_id": entity_id, "state": state, "area_name": area, "attributes": more, **known}


HOME = [
    entity("light.desk", area="Office", friendly_name="Desk lamp", brightness=128, supported_color_modes=["brightness"], floor_level=1),
    entity("light.plain", "off", "Office", supported_color_modes=["onoff"]),
    entity("switch.led", area="Office", category="config"),
    entity("light.group_member", area="Office", hidden=True),
    entity("sensor.office_temperature", "21.44", "Office", device_class="temperature"),
    entity("sensor.server_cpu", "71", "Office", device_class="temperature"),
    entity("lock.front", "locked", "Hall", friendly_name="Front door"),
    entity("climate.hall", "heat", "Hall", current_temperature=19, temperature=20),
    entity("cover.blind", "open", "Bedroom", current_position=40, device_class="blind"),
    entity("switch.heater", "off", "Bedroom", friendly_name="Heater"),
    entity("fan.loose", "off"),
    entity("light.dead", "unavailable", hidden=True, friendly_name="Secret lamp"),
    entity("person.ann", "home", "Hall"),
    entity("scene.film", "2026-01-01", friendly_name="Film", id="1", entity_id=["light.desk"]),
    entity("scene.leave", "2026-01-01", friendly_name="Leave", id="2", entity_id=["lock.front"]),
    entity("sun.sun", "below_horizon"),
]


def rooms(described):
    return {r["name"]: r for r in described["rooms"]}


def test_lists_rooms_with_what_people_use():
    seen = home.describe(HOME, True, is_admin=True)
    assert [r["name"] for r in seen["rooms"]] == ["Bedroom", "Hall", "Office", ""]
    office = rooms(seen)["Office"]
    assert [d["id"] for d in office["devices"]] == ["light.desk", "light.plain"]
    assert office["floor"] == 1 and office["temperature"] == 21.4
    desk, plain = office["devices"]
    assert desk["level"] == 50 and desk["dimmable"] and not plain["dimmable"]
    assert rooms(seen)["Hall"]["temperature"] == 19
    assert seen["is_night"] and [s["name"] for s in seen["scenes"]] == ["Film", "Leave"]


def test_a_group_names_the_devices_in_it():
    lamps = [entity("light.a"), entity("light.b"), entity("light.hidden", hidden=True)]
    room = entity("light.room", entity_id=["light.a", "light.b", "light.hidden", "light.gone"])
    everything = entity("light.all", entity_id=["light.room"])
    listed = {d["id"]: sorted(d["members"]) for d in rooms(home.describe([*lamps, room, everything], True, is_admin=True))[""]["devices"]}
    assert listed == {"light.a": [], "light.b": [], "light.room": ["light.a", "light.b"], "light.all": ["light.a", "light.b", "light.room"]}


def test_a_group_does_not_tell_members_about_devices_kept_from_them(monkeypatch):
    lamps = [entity("light.a"), entity("light.secret"), entity("light.room", entity_id=["light.a", "light.secret"])]
    monkeypatch.setattr(admin_only, "visible", lambda entities, _: [e for e in entities if e["entity_id"] != "light.secret"])
    assert "light.secret" not in json.dumps(home.describe(lamps, True, is_admin=False))


def test_scenes_name_the_room_they_are_in():
    seen = home.describe([entity("scene.relax", area="Office", id="1"), entity("scene.away", id="2")], True, is_admin=True)
    assert {s["id"]: s["room"] for s in seen["scenes"]} == {"scene.relax": "Office", "scene.away": ""}


def test_leaves_out_the_scenes_of_a_lamp_app():
    seen = home.describe([entity("scene.hall_relax", friendly_name="Hall Relax", group_name="Hall")], True, is_admin=True)
    assert seen["scenes"] == []


@pytest.mark.parametrize("color, expected", [([255, 0, 300], [255, 0, 255]), ((1, 2, 3), [1, 2, 3]), (None, None), ("red", None), ([1], None)])
def test_a_light_has_its_color(color, expected):
    seen = home.describe([entity("light.a", rgb_color=color)], True, is_admin=True)
    assert seen["rooms"][0]["devices"][0]["color"] == expected


def test_the_weather_outside():
    rain = entity("weather.forecast_home", "rainy", temperature=8.4, wind_speed=12, wind_speed_unit="km/h")
    other = entity("weather.airport", "sunny", temperature=9)
    seen = home.describe([other, rain], True, is_admin=False)
    assert seen["weather"] == {"condition": "rainy", "temperature": 8.4, "wind_speed": 12, "wind_unit": "km/h"}
    assert home.describe([other, entity("weather.forecast_home", "unavailable")], True, is_admin=True)["weather"]["condition"] == "sunny"
    assert home.describe(HOME, True, is_admin=True)["weather"] is None


def test_a_printers_heat_is_not_the_rooms():
    warm = [entity(f"sensor.p2s_{part}_temperature", "60", "Guest", device_class="temperature") for part in ("chamber", "nozzle", "bed")]
    assert home.describe(warm, True, is_admin=True)["rooms"] == []


@pytest.mark.parametrize("printer", [
    [{"device_name": "Filament box", "manufacturer": "Bambu Lab"}],  # a device of its own, next to the printer
    [{"device_name": "3D Printer"}],
    [{"device_name": "Maker"}, {"device_name": "Maker", "friendly_name": "Maker Nozzle"}],  # known only by another reading of it
])
def test_no_reading_of_a_printer_is_the_rooms(printer):
    seen = home.describe([
        entity("sensor.guest", "67", "Guest", device_class="temperature", device_name="Room sensor"),
        *(entity(f"sensor.maker_{i}", "32", "Guest", device_class="temperature", **about) for i, about in enumerate(printer)),
    ], True, is_admin=True)
    assert rooms(seen)["Guest"]["temperature"] == 67


@pytest.mark.parametrize("value", ["nan", "unavailable", None, "inf"])
def test_a_sensor_without_a_reading_is_no_temperature(value):
    seen = home.describe([entity("sensor.t", value, "Office", device_class="temperature")], True, is_admin=True)
    assert seen["rooms"] == []


def test_members_see_but_cannot_use_what_is_admin_only(client):
    admin_only.mark("cover.blind", None)
    seen = home.describe(HOME, True, is_admin=False)
    may_use = {d["id"]: d["may_use"] for r in seen["rooms"] for d in r["devices"]}
    assert "cover.blind" not in may_use  # marked, so not even shown
    assert may_use["light.desk"] and may_use["fan.loose"]
    assert not may_use["lock.front"] and not may_use["climate.hall"] and not may_use["switch.heater"]
    assert [s["name"] for s in seen["scenes"]] == ["Film"]
    assert "person" not in str(seen)


def test_members_see_nothing_marked_while_renames_are_unknown(client):
    admin_only.mark("cover.blind", None)
    assert home.describe(HOME, False, is_admin=False)["rooms"] == []


def test_recent_changes_say_who_did_it():
    def change(when, **more):
        return {"when": when, "entity_id": "light.desk", "name": "Desk lamp", "state": "off", **more}

    changes = home.recent_changes([
        change("2026-01-01T10:00:00+00:00", context_user_id="u1"),
        change("2026-01-01T12:00:00+00:00", context_entity_id="automation.away", context_name="Away"),
        change("2026-01-01T11:00:00+00:00"),
        change("2026-01-01T13:00:00+00:00", state="unavailable"),
    ], {"u1": "Ann"})
    assert [(c["by"], c["who"]) for c in changes] == [("automation", "Away"), ("unknown", None), ("person", "Ann")]


# The controls


@pytest.fixture
def bridge():
    async def get_entity(entity_id):
        return next(e for e in HOME if e["entity_id"] == entity_id)

    call_service = AsyncMock(side_effect=lambda domain, service, ids, data, expected: [
        {"entity_id": i, "state": {"unlock": "unlocked"}.get(service, service.removeprefix("turn_")), "attributes": {}} for i in ids])
    with patch.multiple(devices.bridge, get_entity=get_entity, call_service=call_service,
                        get_entities=AsyncMock(return_value=(HOME, True))):
        yield call_service


def press(client, entity_id, service, **more):
    return client.post("/api/devices", json={"entity_ids": [entity_id], "service": service, **more})


def test_a_press_changes_an_ordinary_device(client, bridge):
    assert press(client, "light.desk", "turn_on", data={"brightness_pct": 30}).json() == {"problem": None}
    assert bridge.await_args.args[:4] == ("light", "turn_on", ["light.desk"], {"brightness_pct": 30})


def test_a_lock_needs_a_yes_and_only_once(client, bridge):
    asked = press(client, "lock.front", "unlock").json()["confirm"]
    assert asked["text"] == "Unlock: Front door"
    bridge.assert_not_awaited()
    assert client.post("/api/confirm", json={"id": asked["id"]}).json() == {"problem": None}
    assert bridge.await_args.args[:4] == ("lock", "unlock", ["lock.front"], {})
    assert client.post("/api/confirm", json={"id": asked["id"]}).status_code == 409
    bridge.assert_awaited_once()


def test_a_yes_that_comes_late_does_nothing(client, bridge):
    asked = press(client, "lock.front", "unlock").json()["confirm"]
    with patch.object(questions, "PENDING_TTL_SECONDS", -1):
        assert client.post("/api/confirm", json={"id": asked["id"]}).status_code == 409
    bridge.assert_not_awaited()


@pytest.mark.parametrize("entity_id, service", [
    ("lock.front", "unlock"), ("climate.hall", "set_temperature"), ("switch.heater", "turn_on"), ("scene.leave", "turn_on"),
])
def test_members_are_refused(member, bridge, entity_id, service):
    assert press(member, entity_id, service).status_code == 403
    bridge.assert_not_awaited()


def test_members_cannot_find_out_what_is_hidden(member, bridge):
    with patch.object(admin_only, "marks", return_value={"light.desk", "light.dead"}):
        answers = [press(member, i, "turn_on") for i in ("light.desk", "light.dead", "light.made_up")]
    assert len({(a.status_code, a.text) for a in answers}) == 1
    bridge.assert_not_awaited()


@pytest.mark.parametrize("entity_id, service, data", [
    ("light.desk", "delete", {}),
    ("light.desk", "turn_on", {"entity_id": "lock.front"}),
    ("light.desk", "turn_on", {"brightness_pct": float("nan")}),
    ("light.desk?", "turn_on", {}),
    ("light.desk\n", "turn_on", {}),
    ("light.x/../desk", "turn_on", {}),
    ("light.desk", "\ud800", {}),
    ("media_player.tv", "play_media", {}),
    ("person.ann", "turn_on", {}),
])
def test_refuses_what_no_control_does(client, bridge, entity_id, service, data):
    body = json.dumps({"entity_ids": [entity_id], "service": service, "data": data})
    assert client.post("/api/devices", content=body, headers={"Content-Type": "application/json"}).status_code in (400, 422)
    bridge.assert_not_awaited()


def test_activity_works_without_the_names_of_people(client):
    entry = {"when": "2026-01-01T10:00:00+00:00", "entity_id": "light.desk", "state": "on", "context_user_id": "u1"}
    with patch.multiple(main, get_entities=AsyncMock(return_value=(HOME, True)), get_ha_users=AsyncMock(side_effect=OSError)), \
            patch("backend.activity.newest", AsyncMock(return_value=[entry])):
        assert client.get("/api/activity").json()["changes"][0]["by"] == "person"
