"""The app as Home Assistant runs it: does everything work through the sidebar, and does nothing else get in?"""
import json
import socket

import httpx
import pytest

from evals.fake_claude import FakeClaude
from evals.home_assistant_app import APP_TOKEN, HomeAssistantApp
from evals.test_automations import create_draft

SUNSET = """
alias: Porch light at sunset
triggers: [{trigger: sun, event: sunset}]
actions: [{action: light.turn_on, target: {entity_id: light.porch_light}}]
"""


@pytest.fixture(scope="module")
def app(sandbox, claude):
    if not isinstance(claude, FakeClaude):
        pytest.skip("nothing here depends on the model")
    with HomeAssistantApp(sandbox, {"ANTHROPIC_BASE_URL": claude.url, "ANTHROPIC_API_KEY": "secret-key"}) as running:
        yield running


def say(app, message, **body) -> dict:
    """Send a message from the sidebar's page and return everything the app streamed back."""
    # The page's address is Home Assistant's, whatever name that has
    headers = {"Origin": "https://home.example", "Host": "home.example"}
    events = {}
    with httpx.stream("POST", f"{app.url}/api/chat", json={"message": message, **body},
                      headers=headers, cookies=app.cookies, timeout=60) as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("data: "):
                events |= json.loads(line.removeprefix("data: "))
    assert events.get("done")
    return events


def test_controls_a_device_from_the_sidebar(app, home, claude):
    claude.script = [
        [("control_device", {"entity_ids": ["light.desk_lamp"], "service": "turn_off", "data": {}})],
        ["The desk lamp is off."],
    ]
    claude.errors = []
    say(app, "turn off the desk lamp")
    assert not claude.errors
    assert home.changed() == {"light.desk_lamp": "off"}


def test_writes_an_automation_with_the_token_it_is_given(app, home, claude):
    claude.script = [
        [("propose_automation", {"name": "Porch light", "description": "On at sunset.", "yaml": SUNSET})],
        ["Confirm if it looks right."],
        create_draft,
        ["Done."],
    ]
    claude.errors = []
    draft = say(app, "porch light on at sunset")
    assert home.rewritten() == {}
    say(app, "", confirmed=True, session_id=draft["session_id"])
    assert not claude.errors
    assert [c["alias"] for c in home.rewritten().values()] == ["Porch light at sunset"]


def test_home_assistant_says_who_is_using_it(app, claude):
    status = httpx.get(f"{app.url}/api/auth/status", cookies=app.cookies).json()
    assert status["home_assistant_login"] and status["user"]["name"] == "Sandbox"

    signed_in, app.user = app.user, {"id": "someone-else", "name": "sandbox"}
    try:
        assert httpx.get(f"{app.url}/api/usage", cookies=app.cookies).status_code == 403
    finally:
        app.user = signed_in


def test_nobody_else_gets_in(app, home):
    unlock = {"message": "unlock the front door"}
    forged = {"X-Forwarded-For": "127.0.0.2", "X-Ingress-Path": "/x", "X-Remote-User-Name": "admin"}

    signed_out = httpx.post(f"{app.url}/api/chat", json=unlock)
    another_app = httpx.post(f"http://127.0.0.1:{app.app_port}/api/chat", json=unlock, headers=forged)
    bridge = httpx.post(f"http://127.0.0.1:{app.bridge_port}/services", json={}, headers=forged)
    assert [r.status_code for r in (signed_out, another_app, bridge)] == [401, 403, 401]

    with socket.socket() as s:  # another address of this machine
        assert s.connect_ex(("127.0.0.3", app.bridge_port)) != 0
    assert home.changed() == {}


def test_secrets_stay_out_of_the_log(app):
    log = (app.data / "app.log").read_text()
    assert "Uvicorn running" in log
    assert "secret-key" not in log and APP_TOKEN not in log


def test_reads_the_log_of_an_app(app, home, claude):
    seen = []
    def note(request):
        seen.append(json.dumps(request["messages"][-1]))
        return ["Mosquitto can't start: its port is taken."]
    claude.script = [
        [("check_connections", {}), ("read_logs", {"source": "app", "app": "core_mosquitto"})], note]
    claude.errors = []
    say(app, "Why is nothing on MQTT working?")
    assert not claude.errors
    assert "Mosquitto broker" in seen[0] and "Address already in use" in seen[0]
    assert "in-the-options" not in seen[0] and "in-the-log" not in seen[0]


def test_restarts_an_app_only_after_a_yes(app, home, claude):
    claude.script = [
        [("repair_connection", {"action": "restart_app", "target": "core_mosquitto"})], ["Shall I restart it?"]]
    claude.errors = []
    asked = say(app, "Restart Mosquitto")
    assert not claude.errors
    assert "Mosquitto broker" in asked["pending_action"]["actions"][0]
    assert app.restarted == []
    assert "running again" in say(app, "yes", session_id=asked["session_id"])["text"]
    assert app.restarted == ["core_mosquitto"]
