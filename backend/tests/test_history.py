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
