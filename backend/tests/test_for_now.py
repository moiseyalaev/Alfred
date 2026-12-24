"""The list for now: what looks off, what is usual around this time, and what it must never offer."""
import itertools
import random
from datetime import datetime, timezone
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from backend import changes, for_now, habits, ideas

HOUR, DAY = 3600, 86400
PLACE = habits.Home("UTC", 52.37, 4.89)
MIDNIGHT = datetime(2026, 12, 23, tzinfo=timezone.utc).timestamp()  # a Wednesday
TEN_PM = MIDNIGHT + 22 * HOUR


@pytest.fixture(autouse=True)
def nothing_learned(monkeypatch):
    monkeypatch.setattr(for_now, "_learned", for_now._Learned())


def entity(entity_id, /, state="on", room="", since=None, **attributes):
    changed = datetime.fromtimestamp(since if since is not None else TEN_PM - 60, timezone.utc).isoformat()
    return {"entity_id": entity_id, "state": state, "area_name": room, "last_changed": changed,
            "attributes": {"friendly_name": entity_id.split(".")[1].replace("_", " ").title(), **attributes}}


def row(t, entity_id, state, by="unknown"):
    return {"t": t, "id": entity_id, "state": state, "by": by, "cause": None}


def evenings(entity_id, state="off", other="on", count=14, every=1, by="unknown", spread=600, seed=1, hour=22):
    """Someone does this at about ten in the evening, and it is undone the next morning."""
    r, rows = random.Random(seed), []
    for n in range(count, 0, -1):
        rows.append(row(MIDNIGHT - n * DAY + (8 + r.random()) * HOUR, entity_id, other, "automation"))
        if n % every == 0:
            rows.append(row(MIDNIGHT - n * DAY + hour * HOUR + r.uniform(-spread, spread), entity_id, state, by))
    return rows


def show(monkeypatch, entities, rows=(), now=TEN_PM):
    monkeypatch.setattr(for_now.time, "time", lambda: now)
    monkeypatch.setattr(changes, "since", lambda days: sorted(rows, key=lambda r: r["t"]))
    monkeypatch.setattr(changes, "get_fact", lambda name: 1.0 if name == "read_at" else None)
    monkeypatch.setattr(for_now.bridge, "get_entities", AsyncMock(return_value=(entities, True)))
    monkeypatch.setattr(for_now.bridge, "get_home", AsyncMock(return_value={"time_zone": "UTC", "latitude": 52.37, "longitude": 4.89}))
    return for_now.rows()


async def test_offers_what_is_usual_around_this_time(monkeypatch):
    lamp = [entity("light.lamp", room="Office")]
    [found] = await show(monkeypatch, lamp, evenings("light.lamp"))
    assert (found["name"], found["ids"], found["service"], found["is_tip"]) == ("Turn off Office Lamp", ["light.lamp"], "turn_off", False)
    assert found["why"].startswith("10 of 10 weekdays, about ") and found["why"].endswith(" PM")


@pytest.mark.parametrize("hour", [0, 4, 4.2])  # a day starts at 4 in the morning
async def test_a_habit_around_the_start_of_a_day(monkeypatch, hour):
    [found] = await show(monkeypatch, [entity("light.lamp")], evenings("light.lamp", hour=hour, spread=1500), now=MIDNIGHT + hour * HOUR)
    assert int(found["why"].split()[0]) >= 9


async def test_nothing_usual_at_another_time_or_when_it_is_done(monkeypatch):
    rows = evenings("light.lamp")
    assert await show(monkeypatch, [entity("light.lamp")], rows, now=MIDNIGHT + 15 * HOUR) == []
    assert await show(monkeypatch, [entity("light.lamp", "off")], rows) == []
    assert await show(monkeypatch, [entity("light.lamp", "unavailable")], rows) == []


@pytest.mark.parametrize("rows", [
    evenings("light.lamp", by="automation"),
    evenings("light.lamp", spread=2),   # a schedule in the Hue app
    evenings("light.lamp", every=3),    # too seldom
    evenings("light.lamp", count=4),    # too few days to say
    [r for base in evenings("binary_sensor.motion", "off") for r in (base, {**base, "t": base["t"] + 30, "id": "light.lamp"})],
], ids=["automation", "schedule", "seldom", "new", "always 30 s after the sensor"])
async def test_what_a_machine_does_or_is_rare_is_not_usual(monkeypatch, rows):
    assert await show(monkeypatch, [entity("light.lamp"), entity("binary_sensor.motion")], rows) == []


def after_motion(delay, also_by_day):
    """The lamp goes on 2 to 5 seconds after motion at ten in the evening. The sensor also sees people at other times."""
    r, rows = random.Random(4), []
    for n in range(14, 0, -1):
        start = MIDNIGHT - n * DAY
        hours = [22 + r.uniform(-0.2, 0.2)] + ([r.uniform(8, 21.5) for _ in range(10)] if also_by_day else [])
        for hour in sorted(hours):
            t = start + hour * HOUR
            rows += [row(t, "binary_sensor.motion", "on"), row(t + 90, "binary_sensor.motion", "off")]
        rows += [row(t + r.uniform(*delay), "light.lamp", "on"), row(t + 1.5 * HOUR, "light.lamp", "off", "automation")]
    return rows


@pytest.mark.parametrize("also_without, expected", [(True, 1), (False, 0)])
async def test_someone_who_presses_soon_after_the_motion_sensor_is_no_machine(monkeypatch, also_without, expected):
    found = await show(monkeypatch, [entity("light.lamp", "off")], after_motion((2, 5), also_without))
    assert len(found) == expected  # with nothing to tell them apart, it counts as a machine


async def test_lamps_that_follow_motion_only_in_the_dark_are_a_machine(monkeypatch):
    rows = after_motion((2, 2.5), False)
    rows += [row(MIDNIGHT - n * DAY + 11 * HOUR + m * 1200, "binary_sensor.motion", s) for n in range(1, 15) for m in range(6) for s in ("on", "off")]
    assert await show(monkeypatch, [entity("light.lamp", "off")], rows) == []


def test_many_presses_on_one_evening_are_not_yet_a_machine():
    rows = [row(TEN_PM - DAY + n * 1200 + d, i, s) for n in range(6) for d, i, s in (
        (0, "binary_sensor.motion", "on"), (3, "light.lamp", "on"), (60, "binary_sensor.motion", "off"), (900, "light.lamp", "off"))]
    log = habits.Log(rows, PLACE)
    assert habits.without_machines(log, habits.presses(log)) == habits.presses(log)


async def test_a_press_that_a_person_surely_made_counts_even_after_a_steady_delay(monkeypatch):
    rows = [r for base in evenings("binary_sensor.motion", "off")
            for r in (base, {**base, "t": base["t"] + 30, "id": "light.lamp", "by": "person" if base["state"] == "off" else "automation"})]
    assert [f["ids"] for f in await show(monkeypatch, [entity("light.lamp")], rows)] == [["light.lamp"]]


@pytest.mark.parametrize("sun", [0, 1], ids=["sunrise", "sunset"])
async def test_blinds_that_follow_the_sun_are_a_schedule(monkeypatch, sun):
    r, log, rows = random.Random(5), habits.Log([], PLACE), []
    for n in range(14, 0, -1):
        at = log.sun(MIDNIGHT - n * DAY + 12 * HOUR)[sun] + r.gauss(0, 30) if n != 6 else MIDNIGHT - n * DAY + 15 * HOUR  # once by hand
        rows += [row(MIDNIGHT - n * DAY + 11 * HOUR, "cover.blind", "open", "automation"), row(at, "cover.blind", "closed")]
    now = log.sun(MIDNIGHT + 12 * HOUR)[sun]
    assert await show(monkeypatch, [entity("cover.blind", "open")], rows, now=now) == []


async def test_a_schedule_does_not_hide_what_someone_also_does_by_hand(monkeypatch):
    rows = evenings("light.lamp", spread=5, hour=20) + evenings("light.lamp", "on", "off", by="automation", hour=21) + evenings("light.lamp", seed=8)
    assert len(await show(monkeypatch, [entity("light.lamp")], rows)) == 1
    assert await show(monkeypatch, [entity("light.lamp")], rows, now=MIDNIGHT + 20 * HOUR - 600) == []


@pytest.mark.parametrize("minutes", [5, 10])
def test_a_fixed_routine_is_rarely_taken_for_a_schedule(minutes):
    r, taken = random.Random(9), 0
    for _ in range(300):
        times = [MIDNIGHT - n * DAY + 22 * HOUR + r.gauss(0, minutes * 60) for n in range(1, 11)]
        log = habits.Log([row(t, "light.lamp", "off") for t in (MIDNIGHT - 10 * DAY, MIDNIGHT)], PLACE)
        taken += bool(habits.scheduled(log, times))
    assert taken <= 9


async def test_offers_nothing_that_is_also_usually_undone_now(monkeypatch):
    rows = []
    for n in range(14, 0, -1):
        t = MIDNIGHT - n * DAY + 22 * HOUR + random.Random(n).uniform(-900, 900)
        rows += [row(t, "cover.blind", "closed"), row(t + 900 + 60 * n, "cover.blind", "open")]
    assert await show(monkeypatch, [entity("cover.blind", "closed")], rows) == []


async def test_leaves_out_what_a_robots_dock_does(monkeypatch):
    home = [entity("switch.dock_dry", "off"), entity("vacuum.robot", "docked")]
    rows = evenings("switch.dock_dry", "on", "off")
    assert len(await show(monkeypatch, home, rows)) == 1
    for e in home:
        e["device_name"] = "Robot"
    assert await show(monkeypatch, home, rows) == []
    # The dock can be a device of its own, but not everything that starts alike is one
    home[0]["device_name"] = "Robot Dock"
    assert await show(monkeypatch, home, rows) == []
    home[0]["device_name"] = "Robotics corner"
    assert len(await show(monkeypatch, home, rows)) == 1


async def test_lamps_in_several_rooms_say_where(monkeypatch):
    rows = evenings("light.a")
    rows += [{**r, "t": r["t"] + 0.5 * i, "id": f"light.{n}"} for r in rows for i, n in enumerate("bcd", 1)]
    home = [entity("light.a", room="Hall"), entity("light.b", room="Hall"), entity("light.c", room="Den"),
            entity("light.d", entity_id=["light.a", "light.b", "light.c"])]
    [found] = await show(monkeypatch, home, rows)
    assert found["name"] == "Turn off 3 lights in Den and Hall" and len(found["ids"]) == 4


def test_one_lamp_with_groups_is_not_called_lights():
    lamps = [entity("light.lamp", room="Hall"), entity("light.den", room="Den", is_hue_group=True), entity("light.up", is_hue_group=True)]
    assert for_now._what(lamps) == "Den and 2 more"


async def test_what_is_switched_all_day_is_not_about_now(monkeypatch):
    r = random.Random(3)
    rows = [row(MIDNIGHT - n * DAY + r.uniform(6, 23) * HOUR, "light.lamp", state) for n in range(1, 15) for _ in range(12) for state in ("on", "off")]
    assert await show(monkeypatch, [entity("light.lamp")], rows) == []


@pytest.mark.parametrize("others", [3, 5])
async def test_a_habit_of_a_lamp_that_is_also_used_at_other_times(monkeypatch, others):
    r = random.Random(3)
    rows = evenings("light.lamp", spread=1800)
    for n in range(1, 15):
        for k in range(others):  # on for a quarter of an hour, now and then between 9 and 8
            t = MIDNIGHT - n * DAY + (9 + (k + 0.7 * r.random()) * 11 / others) * HOUR
            rows += [row(t, "light.lamp", "on"), row(t + 900, "light.lamp", "off")]
        rows.append(row(MIDNIGHT - n * DAY + 20.5 * HOUR, "light.lamp", "on"))
    [found] = await show(monkeypatch, [entity("light.lamp")], rows)
    assert found["state"] == "off" and found["why"].startswith("10 of 10 weekdays")


def test_a_lamp_without_a_habit_is_rarely_taken_for_one():
    r, wrong = random.Random(1), 0
    for _ in range(1000):
        offs = {day: [r.uniform(-8, 8) * HOUR for _ in range(6)] for day in range(10)}
        hits = sum(min(map(abs, of_day)) <= HOUR for of_day in offs.values())
        wrong += hits >= 5 and for_now._by_luck(offs, 10, hits) <= for_now._MAX_LUCK
    assert wrong < 60


async def test_lamps_switched_together_are_one_row(monkeypatch):
    rows = evenings("light.desk")
    rows += [{**r, "t": r["t"] + 1.5 * i, "id": f"light.{name}"} for r in rows for i, name in enumerate(("shelf", "floor"), 1)]
    names = ("desk", "shelf", "floor")
    [found] = await show(monkeypatch, [entity(f"light.{n}", "off" if n == "floor" else "on", "Office") for n in names], rows)
    assert found["name"] == "Turn off Office lights" and found["ids"] == ["light.desk", "light.shelf"]


async def test_never_offers_to_open_or_unlock(monkeypatch):
    home = [entity("lock.front", "locked"), entity("cover.garage", "closed", device_class="garage"), entity("switch.garage_door", "off"),
            entity("cover.blind", "closed", device_class="blind")]
    rows = [r for i, (e, to, was) in enumerate((("lock.front", "unlocked", "locked"), ("cover.garage", "open", "closed"),
                                               ("switch.garage_door", "on", "off"), ("cover.blind", "open", "closed")))
            for r in evenings(e, to, was, seed=i)]
    assert [f["ids"] for f in await show(monkeypatch, home, rows)] == [["cover.blind"]]


@pytest.mark.parametrize("how", [{"hidden": True}, {"category": "config"}])
@pytest.mark.parametrize("group, inside, to, was", [
    ("cover.all", entity("cover.garage", "closed", device_class="garage"), "open", "closed"),
    ("switch.all", entity("switch.garage_door", "off"), "on", "off")])
async def test_never_offers_a_group_with_a_hidden_garage_in_it(monkeypatch, how, group, inside, to, was):
    home = [{**entity(group, was), "attributes": {"friendly_name": "All", "entity_id": [inside["entity_id"]]}}, {**inside, **how}]
    assert await show(monkeypatch, home, evenings(group, to, was)) == []
    home[1]["entity_id"], home[0]["attributes"]["entity_id"] = "light.x", ["light.x"]
    assert len(await show(monkeypatch, home, evenings(group, to, was))) == 1  # so only the garage was in the way


async def test_a_door_left_open_at_night_comes_first(monkeypatch):
    door = entity("lock.front", "unlocked", since=TEN_PM - 3 * HOUR)
    first, second = await show(monkeypatch, [door, entity("light.lamp")], evenings("light.lamp") + evenings("lock.front", "locked", "unlocked", seed=2))
    assert (first["name"], first["service"], first["is_tip"]) == ("Lock Front", "lock", True)
    assert first["why"] == "Unlocked for 3 hours, and it is after 10 PM"
    assert second["ids"] == ["light.lamp"]  # and locking isn't there twice


@pytest.mark.parametrize("now, since", [(TEN_PM - 2 * HOUR, 5 * HOUR), (TEN_PM, 300)])
async def test_an_open_door_is_fine_by_day_or_for_a_moment(monkeypatch, now, since):
    assert await show(monkeypatch, [entity("lock.front", "unlocked", since=now - since)], now=now) == []


async def test_a_light_on_much_longer_than_usual(monkeypatch):
    rows = [row(MIDNIGHT - n * DAY + h * HOUR, "light.dining", s) for n in range(1, 9) for h, s in ((18, "on"), (19, "off"))]
    [found] = await show(monkeypatch, [entity("light.dining", since=TEN_PM - 5 * HOUR)], rows)
    assert found["why"] == "On for 5 hours, usually about 1 hour" and found["is_tip"]
    assert await show(monkeypatch, [entity("light.dining", since=TEN_PM - 1.5 * HOUR)], rows) == []
    assert await show(monkeypatch, [entity("light.new", since=TEN_PM - 9 * HOUR)], rows) == []  # nothing to compare with


@pytest.mark.parametrize("group", [{"entity_id": ["light.dining"]}, {"is_hue_group": True}])
async def test_a_group_of_lights_is_never_on_too_long(monkeypatch, group):
    rows = [row(MIDNIGHT - n * DAY + h * HOUR, "light.home", s) for n in range(1, 9) for h, s in ((18, "on"), (19, "off"))]
    assert await show(monkeypatch, [entity("light.home", since=TEN_PM - 5 * HOUR, **group)], rows) == []


async def test_a_lamp_that_is_there_twice_takes_one_row(monkeypatch):
    rows = [row(MIDNIGHT - n * DAY + h * HOUR, i, s) for n in range(1, 9) for h, s in ((18, "on"), (19, "off")) for i in ("light.x", "light.x_2")]
    home = [entity(i, since=TEN_PM - 5 * HOUR - d, friendly_name="Reading lamp") for d, i in enumerate(("light.x", "light.x_2"))]
    [found] = await show(monkeypatch, home, rows)
    assert found["name"] == "Turn off Reading lamp" and found["ids"] == ["light.x", "light.x_2"]


def test_tips_are_the_same_in_any_order_of_the_devices():
    on = {"light.x": ("", 5), "light.x_2": ("Den", 5.0005), "light.y": ("", 5.001), "light.hall": ("Hall", 5.001), "fan.x": ("Den", 5)}
    home = [entity(i, room=room, since=TEN_PM - hours * HOUR) for i, (room, hours) in on.items()]
    home += [entity(f"lock.{n}", "unlocked", since=TEN_PM - HOUR) for n in "ab"]
    usually = {i: [HOUR] * 6 for i in on}
    found = [for_now._tips(list(order), usually, 0, timezone.utc, TEN_PM) for order in itertools.permutations(home)]
    assert all(tips == found[0] for tips in found)
    assert [len(tip["ids"]) for tip in found[0]] == [1, 1, 3, 1, 1]


async def test_an_outdoor_light_after_sunrise(monkeypatch):
    noon = MIDNIGHT + 12 * HOUR
    home = [entity("light.path", room="Garden", since=noon - 9 * HOUR), entity("light.lamp", room="Office", since=noon - 9 * HOUR)]
    assert [f["why"] for f in await show(monkeypatch, home, now=noon)] == ["Still on after sunrise"]


async def test_never_more_than_three_and_room_for_what_is_usual(monkeypatch):
    doors = [entity(f"lock.{n}", "unlocked", since=TEN_PM - HOUR) for n in "abcd"]
    lamps = [entity(f"light.{n}") for n in "xyz"]
    rows = [r for i, n in enumerate("xyz") for r in evenings(f"light.{n}", seed=i + 5)]
    assert [f["is_tip"] for f in await show(monkeypatch, doors + lamps, rows)] == [True, True, False]


@pytest.mark.parametrize("stop", [ideas.forget, lambda: ideas.set_watching(False)], ids=["forget", "turn off"])
@pytest.mark.parametrize("while_learning", [False, True])
async def test_forgets_with_the_history(client, monkeypatch, stop, while_learning):
    real_fact = changes.get_fact
    lamp, rows = [entity("light.lamp")], evenings("light.lamp")
    assert await show(monkeypatch, lamp, rows)
    monkeypatch.setattr(changes, "get_fact", real_fact)
    with changes.open_db() as conn:
        conn.execute("INSERT OR REPLACE INTO facts VALUES ('read_at', 2), ('off', 0)")
    if while_learning:
        monkeypatch.setattr(changes, "since", lambda days: (stop(), rows)[1])
        assert await for_now.rows() == []
    else:
        assert await for_now.rows()
        stop()
    assert for_now._learned == for_now._Learned()


def test_only_admins_get_it(client, monkeypatch):
    monkeypatch.setattr(for_now, "rows", AsyncMock(return_value=[]))
    assert client.get("/api/for-now").json() == {"rows": []}


def test_a_day_on_which_the_clock_changes():
    zone = ZoneInfo("America/New_York")
    log = habits.Log([], habits.Home("America/New_York", 40, -74))
    assert for_now._clock(log.clock(datetime(2026, 11, 1, 22, 13, tzinfo=zone).timestamp())) == "10:15 PM"
    assert for_now._clock(log.clock(datetime(2026, 11, 2, 0, 2, tzinfo=zone).timestamp())) == "12:00 AM"
