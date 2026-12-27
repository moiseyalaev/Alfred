"""A reply goes on without the page, and a page that comes back gets all of it."""
import asyncio
import json

import pytest

from backend import replies, session
from backend.stopping import Stop
from backend.tests.conftest import OWNER

DONE = {"done": True}


def line(**event):
    return f"data: {json.dumps(event)}\n\n"


def read(lines):
    return [json.loads(x.removeprefix("data: ")) for x in lines]


def run(test):
    asyncio.run(asyncio.wait_for(test, 5))


def test_goes_on_after_the_page_is_gone_and_can_be_picked_up_again():
    async def test():
        more = asyncio.Event()

        async def lines():
            yield line(text="one")
            await more.wait()
            yield line(text="two")

        reply = replies.start("s", {"history": [1]}, lines(), Stop(), "r")
        page = reply.follow()
        assert read([await anext(page)]) == [{"text": "one"}]
        await page.aclose()

        seen = reply.events
        back = asyncio.create_task(_all(reply.follow(len(seen))))
        await asyncio.sleep(0)
        more.set()
        assert seen + read(await back) == [{"text": "one"}, {"text": "two"}, DONE]
        assert replies.newest("s", "r") is reply and replies.newest("s", "other") is None

    run(test())


async def _all(lines):
    return [x async for x in lines]


def test_a_failure_is_said_and_still_ends_the_reply():
    async def test():
        async def lines():
            yield line(text="one")
            raise RuntimeError("secret detail")

        reply = replies.start("s", {"history": []}, lines(), Stop(), None)
        assert read(await _all(reply.follow())) == [{"text": "one"}, {"error": replies.FAILED}, DONE]

    run(test())


def test_the_next_message_waits_for_the_running_reply_to_end():
    async def test():
        stop, ended = Stop(), []

        async def lines():
            while not stop.pressed:
                await asyncio.sleep(0)
            yield line(text="Stopped.")
            ended.append(True)

        replies.start("s", {"history": []}, lines(), stop, "r")
        await replies.make_way("s")
        assert ended and replies.newest("s") is None

    run(test())


@pytest.fixture
def finished():
    """A chat with a finished reply that no page has shown."""
    async def test():
        async def lines():
            yield line(solutions={"id": "x"})
            yield line(text="Pick one.")

        sid, chat = session.get_or_create(None, OWNER)
        chat["history"] += [{"role": "user", "content": "fix it"}]
        reply = replies.start(sid, chat, lines(), Stop(), "r")
        await reply.task
        chat["history"] += [{"role": "assistant", "content": [{"type": "text", "text": "Pick one."}]}]
        return sid

    return asyncio.run(test())


def test_a_page_gets_the_cards_until_one_has_shown_them(client, finished):
    url = f"/api/session/{finished}"
    for _ in range(2):  # a page may be closed again before it shows anything
        body = client.get(url).json()
        assert body["messages"] == [{"role": "user", "content": "fix it"}], "the reply must not show twice"
        assert body["reply"] == {"id": "r", "events": [{"solutions": {"id": "x"}}, {"text": "Pick one."}, DONE]}
    assert read(client.get(f"{url}/reply/r?after=2").text.split("\n\n")[:-1]) == [DONE]

    assert client.delete(f"{url}/reply/r").status_code == 204
    body = client.get(url).json()
    assert body["reply"] is None and body["messages"][-1]["content"] == "Pick one."
    assert client.get(f"{url}/reply/r").status_code == 404


def test_a_reply_belongs_to_the_person_who_asked(client, member, finished):
    url = f"/api/session/{finished}"
    assert member.get(url).status_code == member.get(f"{url}/reply/r").status_code == 404
    member.delete(f"{url}/reply/r")
    member.delete(url)
    assert client.get(url).json()["reply"]["id"] == "r"


def test_clearing_the_chat_ends_its_reply(client):
    sid, _ = session.get_or_create(None, OWNER)
    stop = Stop()

    async def begin():
        async def lines():
            yield line(text="one")
        await replies.start(sid, session.sessions[sid], lines(), stop, "r").task

    asyncio.run(begin())
    client.delete(f"/api/session/{sid}")
    assert stop.pressed and replies.newest(sid) is None
