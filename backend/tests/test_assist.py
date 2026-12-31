"""Alfred inside Home Assistant's voice assistant: who gets an answer, and what a spoken yes can't do."""
import asyncio
from unittest.mock import AsyncMock

import pytest

from backend import assist, auth, devices, questions, session, users
from backend.main import _reply_aloud
from backend.stopping import Stop
from backend.tests.conftest import OWNER
from backend.tests.test_home import HOME, bridge  # noqa: F401
from backend.tests.test_session import claude, text, tool_use  # noqa: F401

HA_USER = "ha-owner"


@pytest.fixture(autouse=True)
def nothing_said_before(monkeypatch):
    monkeypatch.setattr(assist, "_conversations", {})
    monkeypatch.setattr(questions, "_waiting", {})


@pytest.fixture
def linked(client, bridge, monkeypatch):  # noqa: F811
    """The owner's browser, with their account linked to a Home Assistant user."""
    users.update(OWNER, ha_user_id=HA_USER)
    monkeypatch.setattr(devices.bridge, "understand", AsyncMock(return_value=None))
    return client


def say(message, user_id=HA_USER, conversation="one", reply=_reply_aloud):
    return asyncio.run(assist.answer(
        {"id": "q", "text": message, "conversation_id": conversation, "user_id": user_id}, reply))


def control(entity_id, service, **more):
    return tool_use("control_device", {"entity_ids": [entity_id], "service": service, **more})


def test_does_what_was_said(linked, bridge, claude):  # noqa: F811
    fake = claude(("tool_use", control("light.desk", "turn_on", reply="It's on.")))
    assert say("make it lighter") == "It's on."
    bridge.assert_awaited_once()
    assert "read aloud" in fake.requests[0][-1]["content"][0]["text"]


@pytest.mark.parametrize("user_id", [None, "", "a-stranger"])
def test_answers_nobody_it_does_not_know(linked, bridge, claude, user_id):  # noqa: F811
    fake = claude()
    with pytest.raises(auth.Refused):
        say("lights on", user_id=user_id)
    assert not fake.requests
    bridge.assert_not_awaited()


def test_on_home_assistant_only_administrators_get_an_answer(linked, claude, monkeypatch):  # noqa: F811
    monkeypatch.setattr(auth.settings, "trusted_peer", "172.30.32.2")
    person = {"id": HA_USER, "name": "Olivia", "is_active": True, "is_admin": False}
    monkeypatch.setattr(auth.bridge, "get_ha_users", AsyncMock(return_value=[person]))
    with pytest.raises(auth.Refused):
        say("hello")
    person["is_admin"] = True
    claude(("end_turn", text("Hello.")))
    assert say("hello") == "Hello."


def test_a_member_stays_a_member(linked, member, bridge, claude):  # noqa: F811
    users.update(member.user_id, ha_user_id="ha-mia")
    claude(("tool_use", control("lock.front", "unlock")), ("end_turn", text("Only an admin can do that.")))
    say("open the door", user_id="ha-mia")
    bridge.assert_not_awaited()
    assert questions.for_home(member.user_id) is None


def test_a_lock_waits_for_the_home_screen_and_not_for_a_spoken_yes(linked, bridge, claude):  # noqa: F811
    fake = claude(
        ("tool_use", control("lock.front", "unlock")), ("end_turn", text("Please confirm it in Alfred.")),
        ("end_turn", text("You have to press Confirm.")),
    )
    say("unlock the front door")
    assert "spoken yes doesn't count" in fake.requests[1][-1]["content"][0]["content"]
    say("yes")
    bridge.assert_not_awaited()

    asking = linked.get("/api/home").json()["asking"]
    assert asking["text"] == "Unlock: Front door"
    assert linked.post("/api/confirm", json={"id": asking["id"]}).json() == {"problem": None}
    bridge.assert_awaited_once()
    assert bridge.await_args.args[:4] == ("lock", "unlock", ["lock.front"], {})
    assert linked.get("/api/home").json()["asking"] is None


def test_no_on_the_home_screen_drops_it(linked, bridge, claude):  # noqa: F811
    claude(("tool_use", control("lock.front", "unlock")), ("end_turn", text("Confirm it in Alfred.")))
    say("unlock the front door")
    asking = linked.get("/api/home").json()["asking"]
    linked.post("/api/confirm", json={"id": asking["id"], "approve": False})
    assert linked.get("/api/home").json()["asking"] is None
    assert linked.post("/api/confirm", json={"id": asking["id"]}).status_code == 409
    bridge.assert_not_awaited()


def test_several_things_are_confirmed_together(linked, bridge, claude):  # noqa: F811
    claude(("tool_use", control("lock.front", "unlock"), control("lock.front", "lock")), ("end_turn", text("Confirm.")))
    say("unlock and lock the door")
    asking = linked.get("/api/home").json()["asking"]
    assert asking["text"] == "Unlock: Front door; Lock: Front door"
    linked.post("/api/confirm", json={"id": asking["id"]})
    assert [c.args[1] for c in bridge.await_args_list] == ["unlock", "lock"]


def test_what_a_page_asked_itself_is_not_asked_twice(linked, bridge, claude):  # noqa: F811
    linked.post("/api/devices", json={"entity_ids": ["lock.front"], "service": "unlock"})
    assert linked.get("/api/home").json()["asking"] is None


def test_never_reaches_the_expensive_models(linked, claude):  # noqa: F811
    fake = claude(("tool_use", tool_use("hand_off", {"brief": "Why"})), ("end_turn", text("Ask me in the Alfred app.")))
    assert say("use Opus: why did the light come on") == "Ask me in the Alfred app."
    assert len({k["model"] for k in fake.kwargs}) == 1
    assert "haiku" in fake.kwargs[0]["model"]


def test_a_conversation_goes_on_but_belongs_to_one_person(linked, member, claude):  # noqa: F811
    users.update(member.user_id, ha_user_id="ha-mia")
    fake = claude(*[("end_turn", text("Hi."))] * 3)
    say("my cat is called Tom")
    say("what is my cat called")
    say("what is the cat called", user_id="ha-mia")
    assert ["Tom" in str(request) for request in fake.requests] == [True, True, False]
    assert not session.sessions  # and nothing is kept in the saved chats


def test_markdown_is_not_read_out():
    async def reply(*_):
        return "**Two** lights:\n- `Desk`\n- [Shelf](https://example.com)"
    assert assist._speakable(asyncio.run(reply())) == "Two lights:\nDesk\nShelf"


def test_gives_up_in_time_to_say_so(linked, monkeypatch):
    monkeypatch.setattr(assist, "ANSWER_SECONDS", 0.01)

    async def slow(_session, _message, _user, stop: Stop):
        await stop._event.wait()
        return "Stopped."
    assert say("hello", reply=slow) == "Stopped."


def test_connects_again_and_survives_a_failure(monkeypatch):
    """The bridge hangs up after each question here, and the first reply fails."""
    asked, answers = [], []

    async def assist_questions():
        asked.append(1)
        yield {"id": str(len(asked)), "text": "hi", "conversation_id": "c", "user_id": "u"}

    async def answer(question, _reply):
        if question["id"] == "1":
            raise RuntimeError
        return "Which lamp?"

    async def answer_assist(question_id, text, expects_reply):
        answers.append((question_id, text, expects_reply))

    monkeypatch.setattr(assist, "_RETRY_SECONDS", (0.01, 0.01))
    monkeypatch.setattr(assist, "answer", answer)
    monkeypatch.setattr(assist.bridge, "assist_questions", assist_questions)
    monkeypatch.setattr(assist.bridge, "answer_assist", answer_assist)

    async def run():
        task = asyncio.create_task(assist.listen_forever(None))
        while len(answers) < 2:
            await asyncio.sleep(0.01)
        task.cancel()
    asyncio.run(asyncio.wait_for(run(), 5))
    assert answers[:2] == [("1", assist.FAILED, False), ("2", "Which lamp?", True)]
