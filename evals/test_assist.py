"""Talking to Alfred through Home Assistant's voice assistant, as with a phone's power button.

The questions take the real way: Home Assistant's own Assist, the integration in custom_components,
the bridge and the app.
"""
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
