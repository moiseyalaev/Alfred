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
    ("network_key: [1, 3, 5, 7,\n 9, 11]", "11"),
    (r"""payload '{\"password\": \"hunter2\"}'""", "hunter2"),
    ("password=b'hunter2'", "hunter2"),
    ("password: correct horse battery", "battery"),
    ("password: >-\n  hunter2", "hunter2"),
    ("the password is hunter2", "hunter2"),
    ("--password hunter2", "hunter2"),
    ("Cookie: a=b; sid=hunter2", "hunter2"),
    ("<Password>hunter2</Password>", "hunter2"),
    ("API key: hunter2", "hunter2"),
    ("https://x.io/cb?code=hunter2&a=1", "hunter2"),
    ("https://hooks.slack.com/services/T0/B0/hunter2", "hunter2"),
    ("rtsp://admin:a/hunter2@192.168.1.9/live", "hunter2"),
    ("Setup code: 482-13-977", "482"),
    ("MT:Y.K9042C00KA0648G00", "K9042"),
    ("{'lat': 52.37, 'lng': 4.89}", "4.89"),
    ("from 2001:4860:4860::8888", "4860"),
    ("-----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY-----", "MIIE"),
    ("network_key:\n  - 1\n  - 3\n  - 201\nchannel: 11", "201"),
    ('code: "4821"', "4821"),
    ("alarm code 4821 wrong", "4821"),
    ("key 5A:69:67:42:65:65:41:6C:6C:69:61:6E:63:65:30:39", "30:39"),
    ("('password', 'hunter2')", "hunter2"),
    ("Passwort: hunter2", "hunter2"),
    ("\x1b[31mpassword\x1b[0m: hunter2", "hunter2"),
    ("pass\u200bword: hunter2", "hunter2"),
])
def test_removes_secrets_and_private_details(text, gone):
    assert gone not in redact(text)


@pytest.mark.parametrize("text", [
    "Timeout connecting to 192.168.1.50:8123",
    "homeassistant.components.zha.core.gateway: Failed to connect to /dev/ttyUSB0",
    "Error fetching sensor.living_room_temperature_battery_level_percentage data",
    "Setup of config entry 01JD8Q0V4C4T9R2N1X5K7M3B6H failed",
    "sensor.token_ring_status unavailable",
    "zha 00:12:4b:00:1c:a1:b8:46 not responding",
    "Request failed, status code: 401, error code: ERR_CONNECTION_REFUSED",
    "KeyError: key 'friendly_name' not found",
    "The password is incorrect",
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


def test_a_coloured_label_does_not_hide_its_secret_in_an_error():
    found = logs.summarize_errors([entry(message="\x1b[31mpassword\x1b[0m: hunter2")])
    assert "hunter2" not in str(found)


def test_what_follows_a_secret_list_stays():
    assert redact("network_key:\n  - 1\n  - 3\nchannel: 11").endswith("\nchannel: 11")


@pytest.mark.parametrize("text", ["\n- 1", "5A:", "password',", "token", "1.", "a-", "x@", "eyJa.", "://a", "aB1", "password=", "1.2345,"])
def test_a_line_made_to_be_slow_is_not(text):
    started = time.monotonic()
    redact(text * (2000 // len(text)))
    assert time.monotonic() - started < 0.1
