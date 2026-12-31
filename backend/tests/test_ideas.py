"""Finding habits in what happened at home, and judging the ideas on later days."""
import asyncio
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest

from backend import changes, habits, ideas
from backend.config import settings

PLACE = habits.Home("UTC", 52.37, 4.89)
DAY, HOUR = 86400, 3600
MIDNIGHT = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def row(t, entity_id, state, by="unknown"):
    return {"t": t, "id": entity_id, "state": state, "by": by}


def days(count, seed=1):
    """(midnight, random) for each of the last days, not today."""
    r = random.Random(seed)
    return [(MIDNIGHT - n * DAY, r) for n in range(count, 0, -1)]


def pressed(t, entity_id, minutes=20):
    return [row(t, entity_id, "on"), row(t + minutes * 60, entity_id, "off")]


def door_then_light(count, share=0.9):
    """The hallway light goes on after the door opens. Motion fires all day and means nothing."""
    rows = []
    for start, r in days(count):
        for hour in (8, 13, 18, 21):
            t = start + (hour + r.random()) * HOUR
            rows += pressed(t, "binary_sensor.door", 1)
            if r.random() < share:
                rows += pressed(t + r.uniform(5, 40), "light.hallway")
        for _ in range(40):
            rows += pressed(start + r.uniform(7, 23) * HOUR, "binary_sensor.motion", 2)
    return rows


def test_finds_what_follows_what():
    [idea] = [i for i in habits.find(door_then_light(10), PLACE) if i["state"] == "on"]
    assert (idea["kind"], idea["trigger"], idea["to"], idea["ids"]) == ("after", "binary_sensor.door", "on", ("light.hallway",))
    assert idea["share"] > 0.75 and 5 < idea["delay"] < 40


def test_finds_a_regular_time_but_not_a_timer():
    rows = []
    for start, r in days(12):
        rows += pressed(start + 7 * HOUR + r.uniform(-600, 600), "switch.coffee", r.uniform(20, 200))
        rows += pressed(start + 22 * HOUR + r.uniform(0, 3), "light.garden", r.uniform(20, 100))  # a schedule in the Hue app
    [idea] = [i for i in habits.find(rows, PLACE) if i["state"] == "on"]
    assert idea["ids"] == ("switch.coffee",) and idea["kind"] in ("clock", "sunset")


@pytest.mark.parametrize("moment", ["clock", "sunrise", "sunset"])
@pytest.mark.parametrize("limits", [habits.SURE, habits.UNSURE])
def test_blinds_on_a_schedule_are_not_habits(moment, limits):
    # In UTC, the sun would rise here before 4 in May, which still counts as the night before
    place = PLACE._replace(time_zone="Etc/GMT-2")
    log = habits.Log([], place)
    at = {"clock": lambda t: t + 20 * HOUR, "sunrise": lambda t: log.sun(t + 12 * HOUR)[0], "sunset": lambda t: log.sun(t + 12 * HOUR)[1]}[moment]
    rows = []
    for n, (start, r) in enumerate(days(10)):
        # Early and late in turns: by chance, the weekdays alone could be as exact as a timer
        late = 35 if n % 2 else -35
        rows += [row(start + r.uniform(12, 14) * HOUR, "cover.blind", "open"), row(at(start) + late, "cover.blind", "closed")]
    assert not [f for f in habits.find(rows, place, limits=limits) if f["state"] == "closed"]
    for r in rows:
        r["by"] = "person"  # Home Assistant knows that someone did it in the app
    assert [f for f in habits.find(rows, place, limits=limits) if f["state"] == "closed"]


def test_lights_switched_whenever_are_no_habit():
    rows = []
    for start, r in days(20):
        for i in ("light.a", "light.b", "light.c"):
            for _ in range(3):
                rows += pressed(start + r.uniform(7, 23) * HOUR, i, r.uniform(5, 60))
        for _ in range(50):
            rows += pressed(start + r.uniform(7, 23) * HOUR, "binary_sensor.motion", 3)
    assert habits.find(rows, PLACE) == []


def test_what_an_automation_did_is_not_a_habit():
    rows = [{**r, "by": "automation"} if r["id"] == "light.hallway" else r for r in door_then_light(10)]
    assert habits.find(rows, PLACE) == []


def test_leaves_out_what_is_risky_or_automated_already():
    rows = door_then_light(10)
    assert habits.find(rows, PLACE, never={"light.hallway"}) == []
    assert not [i for i in habits.find(rows, PLACE, automated=lambda trigger, ids: True) if i["kind"] == "after"]


def test_judges_an_idea_only_on_later_days():
    rows = door_then_light(14)
    since = MIDNIGHT - 4 * DAY
    [idea] = [i for i in habits.find([r for r in rows if r["t"] < since], PLACE) if i["state"] == "on"]
    ran, right = habits.check(idea, rows, PLACE, since)
    assert 14 <= ran <= 16 and right >= 0.7 * ran
    quiet = [r for r in rows if r["t"] < since or r["id"] != "light.hallway"]
    assert habits.check(idea, quiet, PLACE, since) == (ran, 0)


def test_notices_a_sensor_that_misses_people():
    rows = []
    for n, (start, _) in enumerate(days(12)):
        rows += pressed(start + 19 * HOUR, "light.dining", 60)
        rows += pressed(start + 19 * HOUR - 30, "binary_sensor.good", 90)
        rows += pressed(start + (19 * HOUR if n % 2 else 9 * HOUR), "binary_sensor.poor", 90)
    rooms = {"Dining": {"sensors": ["binary_sensor.good", "binary_sensor.poor"], "devices": ["light.dining"]}}
    assert habits.blind_sensors(rows, PLACE, rooms) == [
        {"id": "binary_sensor.poor", "room": "Dining", "presses": 24, "missed": 12}]


def test_notices_someone_at_home_while_every_phone_is_away():
    rows = [row(MIDNIGHT - 5 * DAY, p, "home") for p in ("person.a", "person.b")]
    for n, (start, _) in enumerate(days(4)):
        for p, leaves in (("person.a", 9), ("person.b", 10)):
            rows += [row(start + leaves * HOUR, p, "away"), row(start + 15 * HOUR, p, "home")]
        rows += pressed(start + 9.5 * HOUR, "binary_sensor.motion", 5)  # one of them is still at home
        if n == 0:
            rows += pressed(start + 12 * HOUR, "binary_sensor.motion", 5)
    found = habits.away_but_active(rows, PLACE, ["person.a", "person.b"], {"binary_sensor.motion"})
    assert found == {"times": 4, "active": 1}


def test_blinds_that_one_button_moves_are_not_habits():
    r, rows = random.Random(1), []
    for n in range(12):
        for hour, moving, end in ((7, "opening", "open"), (20, "closing", "closed")):
            pressed_at = MIDNIGHT + n * DAY + (hour + r.uniform(-3, 3)) * HOUR
            for i in range(4):
                t = pressed_at + r.uniform(0, 25)
                rows += [row(t, f"cover.{i}", moving), row(t + r.uniform(8, 30), f"cover.{i}", end)]
    assert habits.find(rows, PLACE) == []


def test_a_blind_that_stops_halfway_was_closed():
    rows = [row(MIDNIGHT, "cover.a", "open"), row(MIDNIGHT + HOUR, "cover.a", "closing"), row(MIDNIGHT + HOUR + 9, "cover.a", "open"),
            row(MIDNIGHT + 2 * HOUR, "cover.a", "open"), row(MIDNIGHT + 3 * HOUR, "cover.a", "closed")]
    assert [s for _, s, _ in habits.Log(rows, PLACE).timeline["cover.a"]] == ["open", "closed", "open", "closed"]


@pytest.mark.parametrize("before, reports, after", [
    ("closed", "closing opening closing opening open", ["open"]),
    ("open", "opening closing opening closing closed", ["closed"]),
    ("open", "opening closed", ["closed"]),              # the only direction it reported was wrong
    ("closed", "closing opening closing", ["closed"]),   # it never says where it came to rest
    ("closed", "closing open opening closing open", ["open"]),
    ("open", "closing open", ["closed"]),                # stopped halfway
])
def test_a_cover_that_reports_both_directions_moved_once(before, reports, after):
    began = MIDNIGHT + 9 * HOUR
    rows = [row(MIDNIGHT, "cover.a", before)] + [row(began + 2 * k, "cover.a", s) for k, s in enumerate(reports.split())]
    found = [(t, s) for t, s, _ in habits.Log(rows, PLACE).timeline["cover.a"]]
    assert found == [(MIDNIGHT, before)] + [(began, s) for s in after if s != before]


def test_a_cover_that_reports_both_directions_is_one_habit():
    rows = []
    for start, r in days(10):
        for hour, moves, end in ((9, ("closing", "opening"), "open"), (20, ("closing", "opening"), "closed")):
            t = start + (hour + r.uniform(-0.3, 0.3)) * HOUR
            first = r.randrange(2)
            rows += [row(t + k / 2, "cover.a", moves[(k + first) % 2]) for k in range(40)] + [row(t + 25, "cover.a", end)]
    found = habits.find(rows, PLACE)
    assert sorted((f["state"], round(f["at"] / HOUR) + 4) for f in found if f["kind"] == "clock") == [("closed", 20), ("open", 9)]


@pytest.mark.parametrize("earliest, latest, is_steady", [(1.2, 1.9, True), (300, 301, True), (5, 40, False)])
def test_what_follows_after_the_same_time_each_time_is_a_machine(earliest, latest, is_steady):
    r, rows = random.Random(2), []
    for n in range(12):
        t = MIDNIGHT + n * DAY + r.uniform(8, 22) * HOUR
        rows += pressed(t, "binary_sensor.door", 5) + pressed(t + r.uniform(earliest, latest), "light.a", 1200)
    assert [f["steady"] for f in habits.find(rows, PLACE) if f["state"] == "on"] == [is_steady]


# What is kept

def entry(t, entity_id, state, **more):
    return {"when": datetime.fromtimestamp(t, timezone.utc).isoformat(), "entity_id": entity_id, "state": state, **more}


def entity(entity_id, **more):
    attributes = {"friendly_name": entity_id.split(".")[1].title(), **more.pop("attributes", {})}
    return {"entity_id": entity_id, "state": "off", "attributes": attributes, **more}


HOME = [
    entity("light.hallway", area_name="Hallway"), entity("binary_sensor.door", area_name="Hallway"),
    entity("binary_sensor.motion", area_name="Hallway", attributes={"device_class": "motion"}),
    entity("person.anna"), entity("scene.movie"), entity("sensor.power"), entity("light.secret", hidden=True),
    entity("binary_sensor.battery", attributes={"device_class": "battery"}),
]


@pytest.fixture
def bridge(monkeypatch):
    """Home Assistant with ten days of the door and the light."""
    def logbook(ids, hours, until):
        now = time.time()
        return [entry(r["t"], r["id"], r["state"]) for r in rows if r["id"] in ids and now - hours * HOUR < r["t"] < now - until * HOUR]
    rows = door_then_light(10)
    mocks = {
        "get_logbook": AsyncMock(side_effect=logbook), "get_entities": AsyncMock(return_value=(HOME, True)),
        "get_home": AsyncMock(return_value={"time_zone": "UTC", "latitude": 52.37, "longitude": 4.89}),
        "list_automations": AsyncMock(return_value=[]),
    }
    for name, mock in mocks.items():
        monkeypatch.setattr(f"backend.bridge_client.{name}", mock)
    return mocks


async def read_new() -> int:
    with changes.open_db() as conn:
        conn.execute("INSERT OR REPLACE INTO facts VALUES ('look', 1)")
    return await changes.read_new(HOME, 1)


@pytest.mark.asyncio
async def test_keeps_who_did_it_but_not_which_person_or_where(bridge):
    now = time.time() - 60
    bridge["get_logbook"].side_effect = None
    bridge["get_logbook"].return_value = [
        entry(now, "scene.movie", "2026-12-23T20:00:00", context_user_id="user-of-anna", context_domain="scene"),
        entry(now + 1, "light.hallway", "off", context_user_id="user-of-anna", context_domain="scene"),
        entry(now + 2, "light.hallway", "on", context_user_id="user-of-anna", context_entity_id="automation.x"),
        entry(now + 2.5, "binary_sensor.door", "on", context_entity_id="person.anna"),
        entry(now + 3, "light.hallway", "off", context_user_id="user-of-anna", context_domain="light"),
        entry(now + 4, "light.hallway", "on"),
        entry(now + 5, "person.anna", "Dr. Smith's office"),
        {"when": entry(now, "", "")["when"], "entity_id": "automation.x", "name": "X", "message": "triggered"},
    ]
    await read_new()
    kept = changes.since()
    assert [(r["id"], r["state"], r["by"], r["cause"]) for r in kept] == [
        ("scene.movie", "used", "person", None), ("light.hallway", "off", "scene", "scene.movie"),
        ("light.hallway", "on", "automation", "automation.x"), ("binary_sensor.door", "on", "device", None),
        ("light.hallway", "off", "person", None),
        ("light.hallway", "on", "unknown", None), ("person.anna", "away", "unknown", None),
    ]
    file = Path(settings.session_db_path).with_name("changes.db")
    assert file.stat().st_mode & 0o777 == 0o600
    assert b"user-of-anna" not in file.read_bytes() and b"Smith" not in file.read_bytes()
    asked = {i for call in bridge["get_logbook"].await_args_list for i in call.args[0]}
    assert asked == {"light.hallway", "binary_sensor.door", "binary_sensor.motion", "person.anna", "scene.movie"}


@pytest.mark.asyncio
async def test_reads_only_what_is_new_and_forgets_what_is_old(bridge):
    await read_new()
    with changes.open_db() as conn:
        conn.execute("INSERT INTO changes VALUES (?, 'light.hallway', 'on', 'unknown', NULL)", (time.time() - 91 * DAY,))
    assert len(changes.since(365)) == len(changes.since()) + 1
    assert await read_new() == 0
    assert len(changes.since(365)) == len(changes.since())
    asked = [call.args[1:] for call in bridge["get_logbook"].await_args_list]
    assert len(asked) == 11  # ten days, one at a time, and then only what is new
    assert all(hours - until < 24.3 for hours, until in asked)
    assert asked[0][0] == pytest.approx(240.25, abs=0.01) and asked[-1][0] < 0.3


@pytest.mark.asyncio
async def test_goes_on_after_a_failure_with_what_it_has(bridge):
    logbook, calls = bridge["get_logbook"].side_effect, []

    def busy(ids, hours, until):
        calls.append(hours)
        if len(ids) > 3 or 100 < until < 124 and len(calls) < 30:  # too much at once, and then a day that fails
            raise httpx.HTTPError("too slow")
        return logbook(ids, hours, until)
    bridge["get_logbook"].side_effect = busy
    with pytest.raises(httpx.HTTPError):
        await read_new()
    kept, done = len(changes.since()), len(calls)
    assert kept > 0
    calls.extend([0] * 30)
    assert await read_new() > 0
    assert max(calls[done + 30:]) < 150  # not from the start again
    assert len(changes.since()) > kept


@pytest.mark.asyncio
@pytest.mark.parametrize("start_again", [False, True])
@pytest.mark.parametrize("held_up", ["get_logbook", "list_automations"])  # while it reads, and just before it counts
async def test_nothing_comes_back_after_forgetting(bridge, held_up, start_again):
    gate, reached, answer = asyncio.Event(), asyncio.Event(), bridge[held_up].side_effect

    async def slow(*args):
        reached.set()
        await gate.wait()
        return answer(*args) if answer else []
    bridge[held_up].side_effect = slow
    look = ideas.start_look()
    await reached.wait()
    assert ideas.start_look() is look
    ideas.forget()
    if start_again:  # the old look still may not write
        ideas.set_watching(True)
    gate.set()
    await look
    assert changes.since() == [] and changes.get_fact("read_at") is None and changes.get_fact("looked_at") is None


@pytest.mark.asyncio
async def test_what_changes_most_makes_room_for_the_rest(bridge, monkeypatch):
    monkeypatch.setattr(changes, "_MAX_ALL_PER_DAY", 100)
    now = time.time()
    counts = {"light.hallway": 20, "binary_sensor.motion": 70, "binary_sensor.door": 60}  # the door has no device class here
    bridge["get_logbook"].side_effect = lambda ids, hours, until: [
        entry(now - n * 60 - 5, i, "on" if n % 2 else "off") for i, count in counts.items() if i in ids and until < 1 for n in range(count)]
    await read_new()
    assert {r["id"] for r in changes.since()} == {"light.hallway", "binary_sensor.motion"}
    bridge["get_logbook"].reset_mock()
    await read_new()
    assert all("binary_sensor.door" not in call.args[0] for call in bridge["get_logbook"].await_args_list)


def test_notes_judges_and_forgets(client, bridge):
    assert client.post("/api/ideas/look").json() == {"ok": True, "is_done": True}
    listed = client.get("/api/ideas").json()
    [idea] = [i for i in listed["ideas"] if i["name"] == "When Door turns on, turn on Hallway"]
    # Judged on the last three days at once. Nothing happened today, so late in the evening that is two days of four times
    assert idea["since"]["ran"] >= 8 and idea["since"]["right"] >= 0.6 * idea["since"]["ran"]
    assert client.put(f"/api/ideas/{idea['id']}", json={"verdict": "good"}).status_code == 200
    assert client.put("/api/ideas/nothing", json={"verdict": "good"}).status_code == 404
    client.post("/api/ideas/look")
    again = client.get("/api/ideas").json()["ideas"]
    assert [i["verdict"] for i in again if i["id"] == idea["id"]] == ["good"] and len(again) == len(listed["ideas"])

    assert client.request("DELETE", "/api/ideas").status_code == 200
    after = client.get("/api/ideas").json()
    assert after["ideas"] == [] and after["changes"] == 0 and not after["is_watching"]
    assert b"light.hallway" not in Path(settings.session_db_path).with_name("changes.db").read_bytes()
    assert client.post("/api/ideas/look").status_code == 409
    client.put("/api/ideas/watching", json={"on": True})
    assert client.get("/api/ideas").json()["is_watching"]


def noted(*found, verdict=None):
    """Put ideas in the database as an earlier look would have."""
    with changes.open_db() as conn:
        ideas._create_table(conn)
        for idea in found:
            conn.execute("INSERT INTO ideas (id, idea, noted_at, ran, right, verdict) VALUES (?, ?, ?, 0, 0, ?)",
                         (ideas._id(idea), json.dumps(idea), time.time(), verdict))


def after(trigger, action, right=9, state="on", **more):
    return {"kind": "after", "trigger": trigger, "to": "on", "only": "", "ids": [action], "state": state, "ran": 10,
            "right": right, "delay": 20, "steady": False, "span": 10, **more}


def test_the_page_shows_the_best_first_and_sets_the_rest_aside(client, bridge):
    noted(*[after(f"binary_sensor.{n}", f"light.{n}", right=n) for n in range(6, 11)], after("binary_sensor.5", "light.5", right=5),
          after("light.a", "light.b", steady=True, delay=1),
          *[{"kind": "blind", "id": f"binary_sensor.{r}", "room": r, "presses": 20, "missed": 9} for r in ("Hall", "Attic")])
    shown = client.get("/api/ideas").json()["ideas"]
    assert [(i["section"], i["name"].split(",")[0]) for i in shown] == [
        *[("best", f"When binary_sensor.{n} turns on") for n in (10, 9, 8, 7, 6)],
        ("noticed", "Don't rely on these 2 sensors alone"), ("more", "When binary_sensor.5 turns on"),
        ("automated", "When light.a turns on")]
    assert "probably does it already" in shown[-1]["why"] and len(shown[5]["lines"]) == 2


def test_ideas_with_the_same_trigger_are_one_with_one_verdict(client, bridge):
    noted(after("binary_sensor.door", "light.hallway"), after("binary_sensor.door", "cover.blind", state="closed", right=8),
          after("binary_sensor.motion", "light.b"))
    first, other = client.get("/api/ideas").json()["ideas"]
    assert first["name"] == "When Door turns on, turn on Hallway and close cover.blind"
    assert first["lines"] == ["Turn on Hallway: 9 of 10 times, usually after 20 seconds", "Close cover.blind: 8 of 10 times, usually after 20 seconds"]
    client.put(f"/api/ideas/{first['id']}", json={"verdict": "good"}).raise_for_status()
    assert [(i["verdict"], i["section"]) for i in client.get("/api/ideas").json()["ideas"]] == [(None, "best"), ("good", "judged")]
    client.put(f"/api/ideas/{first['id']}", json={"verdict": None}).raise_for_status()
    assert {i["verdict"] for i in client.get("/api/ideas").json()["ideas"]} == {None}


def test_less_certain_ideas_come_last_until_they_are_clear(client, bridge):
    unsure = after("binary_sensor.b", "light.b", right=10, is_unsure=True)
    noted(*[after(f"binary_sensor.{n}", f"light.{n}", right=n) for n in range(5, 11)], unsure,
          {**after("binary_sensor.door", "light.hallway"), "ids": ["light.hallway"], "is_unsure": True})
    more = [i for i in client.get("/api/ideas").json()["ideas"] if i["section"] == "more"]
    assert [i["is_unsure"] for i in more] == [False, True, True]
    with changes.open_db() as conn:
        conn.execute("INSERT INTO facts VALUES ('rules', ?)", (ideas._RULES,))
    client.post("/api/ideas/look").raise_for_status()  # ten days of the door and the hallway light, none of the other
    [hallway] = [i for i in client.get("/api/ideas").json()["ideas"] if "turn on Hallway" in i["name"]]
    assert not hallway["is_unsure"]
    assert not any("light.b" in i["name"] for i in client.get("/api/ideas").json()["ideas"])
    assert any("light.5" in i["name"] for i in client.get("/api/ideas").json()["ideas"])


def test_finds_more_with_less_certainty():
    rows = door_then_light(4)
    assert not habits.find(rows, PLACE) and habits.find(rows, PLACE, limits=habits.UNSURE)


def test_ideas_from_older_rules_go_unless_someone_judged_them(client, bridge):
    noted(after("cover.a", "cover.b", state="opening"))
    noted(after("cover.a", "cover.c", state="opening"), verdict="bad")
    client.post("/api/ideas/look").raise_for_status()
    names = [i["name"] for i in client.get("/api/ideas").json()["ideas"]]
    assert not any("cover.b" in n for n in names) and any("cover.c" in n for n in names) and any("Hallway" in n for n in names)
    noted(after("cover.a", "cover.d"))
    client.post("/api/ideas/look").raise_for_status()  # the same rules now, so nothing goes
    assert any("cover.d" in i["name"] for i in client.get("/api/ideas").json()["ideas"])


@pytest.mark.parametrize("rules, looks", [(ideas._RULES, 0), (ideas._RULES - 1, 1)])
async def test_looks_at_once_when_the_rules_are_new(monkeypatch, rules, looks):
    with changes.open_db() as conn:
        conn.execute("INSERT INTO facts VALUES ('looked_at', ?), ('rules', ?)", (time.time(), rules))
    look, sleep = AsyncMock(), AsyncMock(side_effect=asyncio.CancelledError)
    monkeypatch.setattr(ideas, "start_look", look)
    monkeypatch.setattr(ideas.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await ideas.look_forever()
    assert look.await_count == looks


async def test_running_out_of_memory_ends_the_counting_and_waits_a_day(bridge, monkeypatch, tmp_path, caplog):
    killed = tmp_path / "python"
    killed.write_text("#!/bin/sh\nkill -9 $$\n")
    killed.chmod(0o755)
    monkeypatch.setattr(ideas.sys, "executable", str(killed))
    sleep = AsyncMock(side_effect=asyncio.CancelledError)
    monkeypatch.setattr(ideas.asyncio, "sleep", sleep)
    with pytest.raises(asyncio.CancelledError):
        await ideas.look_forever()
    assert sleep.await_args.args[0] >= DAY and "enough free memory" in caplog.text
    assert changes.since() and changes.get_fact("looked_at") is None


async def test_the_counting_gets_no_keys(bridge, monkeypatch, tmp_path):
    seen, spy = tmp_path / "seen", tmp_path / "python"
    spy.write_text(f"#!/bin/sh\ncat > /dev/null\nenv > {seen}\n")
    spy.chmod(0o755)
    monkeypatch.setattr(ideas.sys, "executable", str(spy))
    monkeypatch.setenv("SUPERVISOR_TOKEN", "secret")
    await ideas.look()
    assert "SESSION_DB_PATH" in seen.read_text() and "secret" not in seen.read_text() and "test-token" not in seen.read_text()


def test_never_suggests_a_lock_or_a_garage_door(client, bridge):
    rows = door_then_light(10)
    garage = entity("cover.garage", attributes={"device_class": "garage"})
    bridge["get_entities"].return_value = ([*HOME, garage], True)
    bridge["get_logbook"].side_effect = lambda ids, hours, until: [
        entry(r["t"], "cover.garage" if r["id"] == "light.hallway" else r["id"], r["state"]) for r in rows
        if ("cover.garage" if r["id"] == "light.hallway" else r["id"]) in ids]
    client.post("/api/ideas/look").raise_for_status()
    assert client.get("/api/ideas").json()["changes"] > 0
    assert not [i for i in client.get("/api/ideas").json()["ideas"] if "garage" in i["name"].lower()]


def test_never_suggests_a_group_with_a_lock_in_it(client, bridge):
    home = [entity("light.hallway", attributes={"entity_id": ["lock.front"]}) if e["entity_id"] == "light.hallway" else e for e in HOME]
    bridge["get_entities"].return_value = ([*home, entity("lock.front")], True)
    client.post("/api/ideas/look").raise_for_status()
    assert not [i for i in client.get("/api/ideas").json()["ideas"] if "turn on Hallway" in i["name"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("stop", [ideas.forget, lambda: ideas.set_watching(False)])
async def test_a_new_look_does_not_join_one_that_was_stopped(bridge, stop):
    old = ideas.start_look()
    await asyncio.sleep(0)
    stop()
    ideas.set_watching(True)
    await ideas.start_look()
    assert old.done() and changes.get_fact("looked_at") and changes.since()


@pytest.mark.asyncio
async def test_does_not_look_when_turned_off(bridge):
    ideas.forget()
    await ideas.look()
    assert changes.since() == [] and bridge["get_logbook"].await_count == 0


@pytest.mark.asyncio
async def test_a_switch_that_flaps_is_left_out(bridge):
    now = time.time()
    bridge["get_logbook"].side_effect = None
    bridge["get_logbook"].return_value = [entry(now - 60, "binary_sensor.door", "on")] + [
        entry(now - n * 60, "light.hallway", "on" if n % 2 else "off") for n in range(10 * 1440)]
    await read_new()
    assert [r["id"] for r in changes.since()] == ["binary_sensor.door"]


def test_a_switch_that_flaps_does_not_hold_up_the_search():
    rows = [row(MIDNIGHT - n * 60, "light.a", "on" if n % 2 else "off") for n in range(30 * 1440)]
    started = time.monotonic()
    assert habits.find(rows, PLACE) == []
    assert time.monotonic() - started < 5


def test_nothing_is_written_to_home_assistant_or_sent_to_claude(client, bridge, monkeypatch):
    def refuse(*_, **__):
        raise AssertionError("shadow mode must only note")
    for name in ("call_service", "write_automation", "write_script", "write_scene"):
        monkeypatch.setattr(f"backend.bridge_client.{name}", refuse)
    monkeypatch.setattr("anthropic.resources.messages.AsyncMessages.stream", refuse)
    monkeypatch.setattr("anthropic.resources.messages.AsyncMessages.create", refuse)
    assert client.post("/api/ideas/look").status_code == 200
