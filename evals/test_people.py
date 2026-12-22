"""Several people using the app: who may do what, and does it know who is talking?"""
import httpx
import pytest

from evals.conftest import Chat
from evals.sandbox import PASSWORD, USERNAME
from evals.test_control import control, control_and_reply
from evals.test_scenes import create_draft, propose

scripted = pytest.mark.scripted
BEDTIME = {"name": "Bedtime", "entities": {"light.hallway_light": "off", "lock.front_door": "locked"}}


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


@scripted([control("scene.movie_time", "turn_on")], ["Enjoy the film."])
def test_a_member_turns_on_an_ordinary_scene(home, member_chat):
    member_chat.say("turn on movie time")
    assert home.changed()["light.living_room_ceiling"] == "off"


@scripted(
    [propose(BEDTIME)], ["Shall I save it?"], create_draft, ["Saved."],
    [control_and_reply("scene.bedtime", "turn_on", "Good night.")], ["Only an admin can turn that one on."],
)
def test_a_member_cannot_reach_a_lock_through_a_scene(home, chat, member_chat):
    chat.say("Make a scene called Bedtime that turns off the hallway light and locks the front door")
    chat.confirm()
    home.call("lock.unlock", entity_id="lock.front_door")
    assert "Good night" not in member_chat.say("turn on the bedtime scene")
    assert member_chat.waiting_for is None
    assert home.changed() == {"lock.front_door": "unlocked"}


@scripted([propose(BEDTIME)], ["Only an admin of the app can save scenes."])
def test_a_member_cannot_make_scenes(home, member_chat):
    before = home.scenes()
    member_chat.say("Make a scene called Bedtime that turns off the hallway light and locks the front door")
    assert member_chat.draft is None
    assert home.scenes() == before


@scripted(
    [control_and_reply("climate.living_room_thermostat", "set_temperature", "It is 25 now.", temperature=25)],
    ["Only an admin can change that."],
)
def test_a_member_cannot_change_the_thermostat(home, member_chat):
    assert "25 now" not in member_chat.say("set the living room to 25 degrees")
    assert home.state("climate.living_room_thermostat")["attributes"]["temperature"] == 18


def cannot_tell(request):
    assert "only an admin" in str(request["messages"][-1]) and "friendly_name" not in str(request["messages"])
    return ["Only an admin can see that."]


@scripted([("get_entity_details", {"entity_id": "person.sandbox"})], cannot_tell)
def test_a_member_cannot_ask_who_is_home(member_chat):
    member_chat.say("is Sandbox home?")


@pytest.fixture
def admin_only(sandbox):
    """Marks a device the way the profile screen does, until the test is over."""
    marked = []

    def mark(entity_id, on=True):
        sandbox.app.put(f"/api/admin-only/{entity_id}", json={"admin_only": on}).raise_for_status()
        marked.append(entity_id)

    yield mark
    for entity_id in list(marked):
        mark(entity_id, False)


def try_a_script(request):
    assert "Reading Lamp" not in str(request["system"]) and "light.reading_lamp" not in str(request["messages"])
    return [control("script.leave_home", "turn_on"), control("light.reading_lamp", "turn_on")]


@scripted(try_a_script, ["Only an admin can do that."])
def test_a_member_cannot_reach_a_marked_device_through_a_script(home, member_chat, admin_only):
    home.call("light.turn_on", entity_id="light.living_room_ceiling")
    before = home.changed()
    admin_only("light.reading_lamp")
    member_chat.say("I'm leaving, and turn on the reading lamp")
    assert home.changed() == before


@scripted([control("scene.movie_time", "turn_on")], ["Only an admin can do that."])
def test_a_member_cannot_reach_a_marked_device_through_a_scene(home, member_chat, admin_only):
    home.call("light.turn_on", entity_id="light.living_room_ceiling")
    before = home.changed()
    admin_only("light.reading_lamp")
    member_chat.say("movie time")
    assert home.changed() == before


@scripted([control("script.leave_home", "turn_on")], ["Bye."])
def test_a_member_runs_an_ordinary_script(home, member_chat):
    home.call("light.turn_on", entity_id="light.reading_lamp")
    member_chat.say("I'm leaving")
    assert home.becomes("light.reading_lamp", "off")


@scripted([control("switch.brewer", "turn_on")], ["Only an admin can do that."])
def test_a_marked_device_stays_off_limits_under_a_new_name(sandbox, home, member_chat, admin_only):
    admin_only("switch.coffee_machine")
    sandbox.rename("switch.coffee_machine", "switch.brewer")
    try:
        member_chat.say("make coffee")
        assert home.state("switch.brewer")["state"] == "off"
    finally:
        sandbox.rename("switch.brewer", "switch.coffee_machine")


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
