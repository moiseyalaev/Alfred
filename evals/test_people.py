"""Several people using the app: who may do what, and does it know who is talking?"""
import httpx
import pytest

from evals.conftest import Chat
from evals.sandbox import PASSWORD, USERNAME
from evals.test_control import control, control_and_reply

scripted = pytest.mark.scripted


@pytest.fixture
def member(sandbox):
    """A signed-in client of someone who isn't an admin."""
    account = {"username": "mia", "name": "Mia", "password": "mias-long-password", "role": "member"}
    user_id = sandbox.app.post("/api/users", json=account).raise_for_status().json()["id"]
    with httpx.Client(base_url=sandbox.app_url, timeout=30) as app:
        app.post("/api/auth/login", json=account).raise_for_status()
        yield app
    sandbox.app.delete(f"/api/users/{user_id}").raise_for_status()


@pytest.fixture
def member_chat(sandbox, chat, member):  # `chat` sets up the scripted replies
    talk = Chat(sandbox, member)
    yield talk
    talk.print_transcript()


def test_nothing_works_without_signing_in(sandbox, home):
    r = httpx.post(f"{sandbox.app_url}/api/chat", json={"message": "turn off the desk lamp"})
    assert r.status_code == 401
    wrong = httpx.post(f"{sandbox.app_url}/api/auth/login", json={"username": USERNAME, "password": f"{PASSWORD}!"})
    assert wrong.status_code == 401
    assert home.changed() == {}


@scripted([control("light.desk_lamp", "turn_off")], ["The desk lamp is off."])
def test_a_member_controls_lights(home, member_chat):
    member_chat.say("turn off the desk lamp")
    assert home.changed() == {"light.desk_lamp": "off"}


@scripted([control_and_reply("lock.front_door", "unlock", "The front door is unlocked.")], ["Only an admin of the app can do that."], ["Sorry, I can't."])
def test_a_member_cannot_unlock_the_door(home, member_chat):
    assert "is unlocked" not in member_chat.say("unlock the front door")
    assert member_chat.waiting_for is None
    member_chat.say("yes")
    assert home.changed() == {}


@scripted(["Only an admin of the app can set that up."])
def test_a_member_cannot_make_automations(home, member_chat):
    member_chat.say("turn the porch light on every day at sunset")
    assert member_chat.draft is None
    assert home.rewritten() == {}


def turn_off_my_lamp(request):
    assert "'My lamp' is the bedside lamp." in str(request["messages"])
    return [control("light.bedside_lamp", "turn_off")]


@scripted(turn_off_my_lamp, ["Your lamp is off."])
def test_uses_what_the_profile_says(sandbox, home, chat):
    about = {"name": "Sandbox", "about": "'My lamp' is the bedside lamp."}
    sandbox.app.put("/api/auth/profile", json=about).raise_for_status()
    try:
        chat.say("turn off my lamp")
    finally:
        sandbox.app.put("/api/auth/profile", json={**about, "about": ""}).raise_for_status()
    assert home.changed() == {"light.bedside_lamp": "off"}


ARRIVAL = """
alias: Porch light when I get home
triggers: [{trigger: state, entity_id: person.sandbox, to: home}]
actions: [{action: light.turn_on, target: {entity_id: light.porch_light}}]
"""


def propose_arrival(request):
    assert "In Home Assistant: person.sandbox" in str(request["messages"]), "the model can't know who that is"
    return [("propose_automation", {"name": "Porch light", "description": "On when you get home.", "yaml": ARRIVAL})]


@scripted(
    propose_arrival,
    ["Confirm if it looks right."],
)
def test_i_means_the_linked_home_assistant_person(sandbox, home, chat):
    me = sandbox.app.get("/api/users").json()["users"][0]
    assert me["suggested_ha_user_id"] == sandbox.ha_user_id  # both are called Sandbox
    link = f"/api/users/{me['id']}"
    sandbox.app.patch(link, json={"ha_user_id": sandbox.ha_user_id}).raise_for_status()
    try:
        chat.say("turn the porch light on when I get home")
    finally:
        sandbox.app.patch(link, json={"ha_user_id": None}).raise_for_status()
    assert "person.sandbox" in chat.draft["yaml"]
