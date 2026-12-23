from backend.connections import summarize


def entry(entry_id, domain, state="loaded", **more):
    return {"entry_id": entry_id, "domain": domain, "title": domain.title(), "state": state,
            "source": "user", "disabled_by": None, "reason": None, **more}


RAW = {
    "entries": [
        entry("h", "hue"),
        entry("z", "zha", "setup_retry", reason="No answer; password=abc"),
        entry("o", "off_one", "not_loaded", disabled_by="user"),
        entry("i", "ignored", "not_loaded", source="ignore"),
        entry("s", "spotify"),
    ],
    "flows": [
        {"handler": "spotify", "context": {"source": "reauth", "entry_id": "s"}},
        {"flow_id": "f1", "handler": "sonos", "context": {"source": "zeroconf", "title_placeholders": {"name": "Kitchen"}}},
    ],
    "issues": {"issues": [
        {"domain": "hue", "issue_id": "old_firmware", "ignored": False, "severity": "warning"},
        {"domain": "hue", "issue_id": "dull", "ignored": True},
    ]},
    "devices": [
        {"id": "bridge", "name": "Bridge", "config_entries": ["h"]},
        {"id": "lamp", "name": "x", "name_by_user": "Desk Lamp", "via_device_id": "bridge", "config_entries": ["h"]},
        {"id": "plug", "name": "Plug", "config_entries": ["h"]},
    ],
    "entities": [
        {"entity_id": "light.desk", "config_entry_id": "h", "device_id": "lamp"},
        {"entity_id": "switch.plug", "config_entry_id": "h", "device_id": "plug"},
        {"entity_id": "sensor.plug_power", "config_entry_id": "h", "device_id": "plug"},
        {"entity_id": "sensor.unused", "config_entry_id": "h", "device_id": "plug", "disabled_by": "user"},
    ],
}
ENTITIES = [
    {"entity_id": "light.desk", "state": "unavailable", "area_name": "Office", "last_changed": "2026-12-22T10:00:00Z"},
    {"entity_id": "switch.plug", "state": "on"},
    {"entity_id": "sensor.plug_power", "state": "unavailable"},
]


def test_lists_only_what_is_wrong():
    found = summarize(RAW, ENTITIES)
    by_domain = {i["integration"]: i for i in found["with_problems"]}
    assert by_domain.keys() == {"zha", "hue", "spotify"}
    assert "password=[secret]" in by_domain["zha"]["reason"] and "keeps trying" in by_domain["zha"]["state"]
    assert by_domain["spotify"]["needs_sign_in"]
    assert found["discovered_but_not_set_up"] == [{"flow_id": "f1", "integration": "sonos", "name": "Kitchen", "found_by": "zeroconf"}]
    assert [r["problem"] for r in found["repairs"]] == ["old_firmware"]


def test_a_device_is_offline_only_when_nothing_of_it_reports():
    [hue] = [i for i in summarize(RAW, ENTITIES)["with_problems"] if i["integration"] == "hue"]
    assert hue["offline"] == [{
        "device": "Desk Lamp", "area": "Office", "connected_through": "Bridge",
        "entities": ["light.desk"], "since": "2026-12-22T10:00:00Z",
    }]


def test_a_query_also_finds_what_works_or_is_turned_off():
    assert [i["integration"] for i in summarize(RAW, ENTITIES, "desk lamp")["matching"]] == ["hue"]
    [off] = summarize(RAW, ENTITIES, "off one")["matching"]
    assert off["state"] == "turned off by the user"


def test_a_minimal_home_assistant_has_no_repairs():
    assert summarize({**RAW, "issues": None, "flows": None}, [])["repairs"] == []
