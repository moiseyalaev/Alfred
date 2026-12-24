"""Talking to Alfred through Home Assistant's voice assistant, as with a phone's power button.

The questions take the real way: Home Assistant's own Assist, the integration in custom_components,
the bridge and the app.
"""
import json

import httpx
import pytest

from evals.fake_claude import FakeClaude
from evals.home_assistant_app import HomeAssistantApp
from evals.sandbox import wait_until


def ask(sandbox, text, conversation_id=None) -> dict:
    """Say something to Assist, signed in as the sandbox's Home Assistant user."""
    question = {"text": text, "language": "en", "agent_id": "conversation.alfred"}
    if conversation_id:
        question["conversation_id"] = conversation_id
    r = sandbox.ha.post("/api/conversation/process", timeout=90, json=question)
    r.raise_for_status()
    answer = r.json()
    return {**answer, "speech": answer["response"]["speech"]["plain"]["speech"]}


@pytest.fixture(scope="module")
def assist(sandbox):
    """Alfred as an agent in Assist, added while the app was already running."""
    sandbox.add_alfred_to_assist()
    wait_until(lambda: "isn't connected" not in ask(sandbox, "hello")["speech"], 20, "Alfred to connect to Assist")
    return sandbox


@pytest.fixture
def linked(assist):
    """The app's admin, linked to the Home Assistant user who is speaking."""
    user_id = assist.app.get("/api/auth/status").json()["user"]["id"]

    def link(ha_user_id):
        assist.app.patch(f"/api/users/{user_id}", json={"ha_user_id": ha_user_id}).raise_for_status()

    link(assist.ha_user_id)
    yield assist
    link(None)


def asking(app: httpx.Client) -> dict | None:
    return app.get("/api/home").json()["asking"]


def test_does_not_answer_strangers(assist, home):
    assert "don't know you" in ask(assist, "turn off the desk lamp")["speech"]
    assert home.changed() == {}


@pytest.mark.scripted(
    [("control_device", {"entity_ids": ["light.desk_lamp"], "service": "turn_off", "data": {}, "reply": "It's off."})])
def test_controls_a_device(linked, home, chat):
    answer = ask(linked, "it's too bright at my desk")
    assert home.changed() == {"light.desk_lamp": "off"}
    assert answer["speech"] and not answer["continue_conversation"]


def test_a_plain_command_needs_no_model(request, linked, home):
    if request.config.getoption("--live"):
        pytest.skip("nothing here depends on the model")
    linked.share_with_assist(["light.desk_lamp"])
    try:
        linked.wait_for_bridge()
        assert ask(linked, "turn off the desk lamp")["speech"] == "Turned off Desk Lamp."
    finally:
        linked.share_with_assist(["light.desk_lamp"], False)
    assert home.changed() == {"light.desk_lamp": "off"}


@pytest.mark.scripted(["Which lamp do you mean?"], [
    ("control_device", {"entity_ids": ["light.reading_lamp"], "service": "turn_off", "data": {}, "reply": "Done."})])
def test_keeps_listening_after_a_question(linked, home, chat):
    first = ask(linked, "turn off the lamp")
    assert first["continue_conversation"]
    ask(linked, "the reading lamp", first["conversation_id"])
    assert home.changed() == {"light.reading_lamp": "off"}


UNLOCK = [("control_device", {"entity_ids": ["lock.front_door"], "service": "unlock", "data": {}})]


@pytest.mark.scripted(UNLOCK, ["Please press Confirm in Alfred."], UNLOCK, ["Please press Confirm in Alfred."])
def test_a_spoken_yes_does_not_open_the_door(linked, home, chat):
    first = ask(linked, "unlock the front door")
    ask(linked, "yes", first["conversation_id"])
    assert home.changed() == {}
    linked.app.post("/api/confirm", json={"id": asking(linked.app)["id"]}).raise_for_status()
    assert home.changed() == {"lock.front_door": "unlocked"}


def add_automation(sandbox, automation_id, alias, action) -> str:
    entity_id = sandbox.add_automation(automation_id, {
        "alias": alias, "triggers": [{"trigger": "time", "at": "03:00:00"}], "actions": [action]})
    sandbox.wait_for_bridge()
    return entity_id


def needs_confirm(sandbox, words) -> None:
    """The home screen asks about it, says that a voice did, and Confirm does it."""
    question = asking(sandbox.app)
    assert words in question["text"] and question["by_voice_at"]
    sandbox.app.post("/api/confirm", json={"id": question["id"]}).raise_for_status()


def ask_and_look(sandbox, claude, text, tool_calls) -> tuple[str, str]:
    """What the model was sent before and after it asked for these tools."""
    if not isinstance(claude, FakeClaude):
        pytest.skip("looks at what the model is sent")
    seen = []

    def turn(blocks):
        return lambda request: seen.append(json.dumps(request)) or blocks

    claude.errors = []
    claude.script = [turn(tool_calls), turn(["Look in the Alfred app."])]
    ask(sandbox, text)
    assert not claude.errors
    before, after = seen
    return before, after


def test_a_locked_phone_does_not_tell_a_code(linked, home, claude):
    add_automation(linked, "leave_alarm", "Leave alarm", {
        "action": "alarm_control_panel.alarm_disarm", "target": {"entity_id": "alarm_control_panel.x"},
        "data": {"code": "739155"}})
    before, after = ask_and_look(linked, claude, "what code does my leave alarm automation use", [
        ("read_existing", {"kind": "automation", "id": "leave_alarm"})])
    assert "read_existing" not in before and "automation.leave_alarm" not in before
    assert "739155" not in after and "You don't have read_existing" in after


def test_a_locked_phone_does_not_tell_who_is_home(linked, home, claude):
    linked.ha.post("/api/states/person.kid", json={"state": "home", "attributes": {"friendly_name": "Kid"}})
    linked.wait_for_bridge()
    before, after = ask_and_look(linked, claude, "is anyone in the house", [
        ("get_history", {"entity_ids": ["person.kid"], "hours": 24})])
    assert "person.kid" not in before
    assert "only an admin of this app may see it" in after


@pytest.mark.scripted([("control_device", {"entity_ids": ["automation.burglar_warning"], "service": "turn_off"})], ["Confirm it."])
def test_a_locked_phone_does_not_turn_off_a_warning(request, linked, home, chat):
    if request.config.getoption("--live"):
        pytest.skip("the real model isn't told about automations here")
    warning = add_automation(linked, "burglar", "Burglar warning", {
        "action": "notify.persistent_notification", "data": {"message": "Someone is in the house"}})
    ask(linked, "stop warning me about burglars")
    assert linked.state(warning)["state"] == "on"
    needs_confirm(linked, "Burglar warning")
    assert home.becomes(warning, "off")


@pytest.mark.scripted([("control_device", {"entity_ids": ["light.reading_lamp"], "service": "turn_off"})], ["Confirm it."])
@pytest.mark.parametrize("words", ["make it darker where I read", "turn off the reading lamp"])  # the second needs no model
def test_a_locked_phone_respects_the_admin_only_mark(request, linked, home, claude, chat, words):
    if request.config.getoption("--live"):
        pytest.skip("the real model isn't told about this lamp here")
    without_model = words.startswith("turn off")
    linked.app.put("/api/admin-only/light.reading_lamp", json={"admin_only": True}).raise_for_status()
    if without_model:
        claude.script = []
        linked.share_with_assist(["light.reading_lamp"])
    try:
        ask(linked, words)
        assert home.changed() == {}
        needs_confirm(linked, "Reading Lamp")
    finally:
        linked.share_with_assist(["light.reading_lamp"], False)
        linked.app.put("/api/admin-only/light.reading_lamp", json={"admin_only": False}).raise_for_status()
    assert home.changed() == {"light.reading_lamp": "off"}


@pytest.mark.scripted([("hand_off", {"brief": "porch light at sunset"})], ["Ask me that in the Alfred app."])
def test_building_stays_in_the_app(linked, home, chat):
    ask(linked, "turn on the porch light every day at sunset")
    assert home.rewritten() == {} and home.changed() == {}


def test_the_copy_on_home_assistant_answers_first(assist, home, claude):
    if not isinstance(claude, FakeClaude):
        pytest.skip("nothing here depends on the model")
    with HomeAssistantApp(assist, {"ANTHROPIC_BASE_URL": claude.url, "ANTHROPIC_API_KEY": "fake"}) as app:
        wait_until(lambda: "listening" in (app.data / "app.log").read_text(), 20, "the app to connect to Assist")
        claude.script, claude.errors = [UNLOCK, ["Please press Confirm in Alfred."]], []
        ask(assist, "unlock the front door")
        assert not claude.errors
        with httpx.Client(base_url=app.url, cookies=app.cookies, timeout=30) as sidebar:
            assert asking(assist.app) is None
            sidebar.post("api/confirm", json={"id": sidebar.get("api/home").json()["asking"]["id"]}).raise_for_status()
    assert home.changed() == {"lock.front_door": "unlocked"}
    # The other copy takes over again
    assert "don't know you" in ask(assist, "hello")["speech"]
