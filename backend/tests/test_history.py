from datetime import datetime, timezone

from backend.history import summarize

T0 = datetime(2026, 10, 21, 12, 0, tzinfo=timezone.utc)


def at(minutes):
    return T0.replace(minute=0).timestamp() + minutes * 60


def iso(minutes):
    return datetime.fromtimestamp(at(minutes), timezone.utc).isoformat()


# presence: on 0-60, off 60-70, on 70-120 ; vib: on 0-10, off 10-120
RAW = [
    [{"entity_id": "binary_sensor.desk", "state": "on", "last_changed": iso(0)},
     {"state": "off", "last_changed": iso(60)},
     {"state": "on", "last_changed": iso(70)}],
    [{"entity_id": "binary_sensor.vib", "state": "on", "last_changed": iso(0)},
     {"state": "off", "last_changed": iso(10)}],
]


def test_time_in_state_and_stretches():
    out = summarize(RAW, end=at(120))
    desk = out["entities"]["binary_sensor.desk"]
    assert desk["time_in_state_min"] == {"on": 110.0, "off": 10.0}
    assert desk["stretches"]["off"]["count"] == 1
    assert desk["stretches"]["on"]["longest_min"] == 60.0
    assert len(desk["changes"]) == 3


def test_overlap_between_two_entities():
    out = summarize(RAW, end=at(120))
    overlap = out["overlap_min"]
    # desk on & vib off = 50 (10-60) + 50 (70-120)
    assert overlap["binary_sensor.desk=on & binary_sensor.vib=off"] == 100.0
    assert overlap["binary_sensor.desk=on & binary_sensor.vib=on"] == 10.0


def test_unavailable_states_are_kept_and_changes_capped():
    many = [[{"entity_id": "sensor.x", "state": str(i % 2), "last_changed": iso(i)} for i in range(100)]]
    out = summarize(many, end=at(100), max_changes=20)
    assert len(out["entities"]["sensor.x"]["changes"]) == 20
    assert out["entities"]["sensor.x"]["changes_omitted"] == 80


# presence: on 0-30, off 30-37 (7-min dropout), on 37-60, off 60-62 (2-min), on 62-90, off 90-200 (left)
# vib: off 0-32, on 32-34 (during first dropout), off 34-200
DROPS = [
    [{"entity_id": "binary_sensor.desk", "state": "on", "last_changed": iso(0)},
     {"state": "off", "last_changed": iso(30)},
     {"state": "on", "last_changed": iso(37)},
     {"state": "off", "last_changed": iso(60)},
     {"state": "on", "last_changed": iso(62)},
     {"state": "off", "last_changed": iso(90)}],
    [{"entity_id": "binary_sensor.vib", "state": "off", "last_changed": iso(0)},
     {"state": "on", "last_changed": iso(32)},
     {"state": "off", "last_changed": iso(34)}],
]


def test_dropouts_are_short_off_gaps_between_on_periods():
    d = summarize(DROPS, end=at(200))["entities"]["binary_sensor.desk"]["dropouts"]
    assert d["count"] == 2  # the final 110-min "off" is a real departure, not a dropout
    assert d["long_enough_to_trigger"] == 1  # default trigger delay is 5 min
    assert [g["length_min"] for g in d["gaps"]] == [7.0, 2.0]


def test_dropouts_report_whether_other_sensor_was_active():
    d = summarize(DROPS, end=at(200))["entities"]["binary_sensor.desk"]["dropouts"]
    assert d["gaps"][0]["other_sensor_active"] is True
    assert d["gaps"][1]["other_sensor_active"] is False
    assert d["other_sensor"] == "binary_sensor.vib"
    assert d["other_sensor_active_during_any_dropout"] == 1


def test_dropout_threshold_is_configurable():
    d = summarize(DROPS, end=at(200), max_dropout_min=5)["entities"]["binary_sensor.desk"]["dropouts"]
    assert d["count"] == 1


def test_non_binary_entities_have_no_dropouts():
    raw = [[{"entity_id": "sensor.temp", "state": "21.5", "last_changed": iso(0)}]]
    assert "dropouts" not in summarize(raw, end=at(10))["entities"]["sensor.temp"]


def test_trigger_delay_is_configurable_and_counts_uncovered():
    d = summarize(DROPS, end=at(200), trigger_delay_min=2)["entities"]["binary_sensor.desk"]["dropouts"]
    assert d["long_enough_to_trigger"] == 2
    # the 7-min gap had vibration, the 2-min gap did not
    assert d["if_other_sensor_must_also_be_quiet"] == {
        "triggering_dropouts_prevented": 1,
        "triggering_dropouts_still_firing": 1,
    }


def test_overlap_and_dropouts_scale_linearly():
    import time
    n = 20000
    a = [[{"entity_id": "binary_sensor.a", "state": "on" if i % 2 else "off", "last_changed": iso(i / 10)} for i in range(n)]]
    b = [[{"entity_id": "binary_sensor.b", "state": "off" if i % 3 else "on", "last_changed": iso(i / 7)} for i in range(n)]]
    t = time.perf_counter()
    summarize(a + b, end=at(n))
    assert time.perf_counter() - t < 2.0
