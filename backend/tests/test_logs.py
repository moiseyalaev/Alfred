import logging
import time

import pytest

from backend import logs
from backend.redact import redact


@pytest.mark.parametrize("text,gone", [
    ("password=hunter2", "hunter2"),
    ("{'password': 'hunter two', 'host': 'x'}", "hunter two"),
    ('{"access_token": "abc.def"}', "abc.def"),
    ("client_secret: s3cr3t", "s3cr3t"),
    ("Authorization: Bearer abcdef123456", "abcdef123456"),
    ("sent Bearer abcdef123456 to it", "abcdef123456"),
    ("rtsp://admin:pa55@192.168.1.9/stream", "pa55"),
    ("GET /api/webhook/9f8e7d6c5b", "9f8e7d6c5b"),
    ("GET /local/a.png?authSig=xyz123", "xyz123"),
    ("eyJhbGciOiJI.eyJpc3MiOiJh.c2lnbmF0", "eyJpc3MiOiJh"),
    ("login failed for jane.doe@example.com", "jane.doe"),
    ("at 52.370216, 4.895168", "52.370216"),
    ("latitude=52.37", "52.37"),
    ("key 0123456789abcdef0123456789ABCDEF", "0123456789abcdef"),
    ("using sk-ant-api03-AbCdEf0123456789AbCdEf0123456789", "AbCdEf0123456789"),
    ("Login attempt from 203.0.113.7 or 8.8.8.8", "8.8.8.8"),
    ("https://abcdef123.ui.nabu.casa/x", "abcdef123"),
    ("-----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY-----", "MIIE"),
])
def test_removes_secrets_and_private_details(text, gone):
    assert gone not in redact(text)


@pytest.mark.parametrize("text", [
    "Timeout connecting to 192.168.1.50:8123",
    "homeassistant.components.zha.core.gateway: Failed to connect to /dev/ttyUSB0",
    "Error fetching sensor.living_room_temperature_battery_level_percentage data",
    "Setup of config entry 01JD8Q0V4C4T9R2N1X5K7M3B6H failed",
    "Detected blocking call at /usr/src/homeassistant/homeassistant/components/hue/bridge.py, line 214",
])
def test_keeps_what_helps_to_find_the_cause(text):
    assert redact(text) == text


def entry(name="homeassistant.components.hue", message="Timeout", **more):
    return {"name": name, "message": [message], "level": "ERROR", "source": ["components/hue/x.py", 3],
            "timestamp": 1797900000.0, "first_occurred": 1797890000.0, "exception": "", "count": 1, **more}


def test_errors_are_filtered_and_shortened():
    found = logs.summarize_errors([
        entry(count=7, exception="  File x\n" * 500 + "OSError: no route"),
        entry(name="homeassistant.components.zha", source=["components/zha/x.py", 3]),
    ], "hue timeout")
    [only] = found["entries"]
    assert only["times"] == 7 and only["exception"].endswith("no route") and len(only["exception"]) < 1000


def test_a_long_log_stays_small():
    errors = logs.summarize_errors([entry(message="m" * 5000)] * 50)
    assert len(errors["entries"]) + errors["more_not_shown"] == 50
    lines = logs.summarize_lines([f"{i} " + "w" * 1000 for i in range(5000)])
    assert lines["lines"][-1].startswith("4999 ")
    assert len(str(errors)) < 20000 and len(str(lines)) < 20000


def test_keeps_its_own_latest_lines():
    logs.keep_own()
    logging.getLogger("backend.x").warning("bridge gone, token=abc")
    [line] = logs.summarize_lines(logs.own_lines(), "bridge gone")["lines"]
    assert "[secret]" in line


@pytest.mark.parametrize("text", ["token", "1.", "a-", "x@", "eyJa.", "://a", "aB1", "password=", "1.2345,"])
def test_a_line_made_to_be_slow_is_not(text):
    started = time.monotonic()
    redact(text * (2000 // len(text)))
    assert time.monotonic() - started < 0.2
