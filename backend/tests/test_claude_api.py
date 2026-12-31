"""The requests to Claude, and what is made of the answers."""
import json

import httpx
import pytest

from backend import claude_api
from backend.claude_api import Client, ClaudeError
from backend.usage import tokens

KEY = "sk-ant-secret"


def sse(*events) -> bytes:
    return b"".join(f"event: {e['type']}\ndata: {json.dumps(e, ensure_ascii=False)}\n\n".encode() for e in events)


def answer(*events, stop_reason="end_turn", **usage) -> bytes:
    return sse(
        {"type": "message_start", "message": {"id": "msg_1", "content": [], "usage": {
            "input_tokens": 9, "cache_creation_input_tokens": 700, "cache_read_input_tokens": 0, "output_tokens": 1,
            "cache_creation": {"ephemeral_1h_input_tokens": 700, "ephemeral_5m_input_tokens": 0}}}},
        {"type": "ping"},
        *events,
        {"type": "message_delta", "delta": {"stop_reason": stop_reason, "stop_sequence": None},
         "usage": {"output_tokens": 40, **usage}},
        {"type": "message_stop"},
    )


def block(index, start, *deltas):
    return [
        {"type": "content_block_start", "index": index, "content_block": start},
        *({"type": "content_block_delta", "index": index, "delta": d} for d in deltas),
        {"type": "content_block_stop", "index": index},
    ]


HELLO = block(0, {"type": "text", "text": ""}, {"type": "text_delta", "text": "Hel"}, {"type": "text_delta", "text": "lo"})


@pytest.fixture
def claude(monkeypatch):
    """A client whose requests get these answers in turn: bytes, a (status, headers, body) or an exception."""
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(claude_api.asyncio, "sleep", sleep)

    def make(*answers):
        left = list(answers)
        requests = []

        def reply(request):
            requests.append(request)
            now = left.pop(0)
            if isinstance(now, Exception):
                raise now
            status, headers, body = now if isinstance(now, tuple) else (200, {}, now)

            async def in_small_pieces():
                for start in range(0, len(body), 7):
                    yield body[start:start + 7]

            return httpx.Response(status, headers=headers, content=in_small_pieces())

        client = Client(KEY + "\n")
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(reply))
        client.requests, client.waits = requests, waits
        return client

    return make


async def ask(client, **request):
    async with client.stream(**{"model": "m", "messages": [], **request}) as stream:
        events = [e async for e in stream]
    return events, stream.message


async def test_the_request_is_what_the_api_expects(claude):
    client = claude(answer(*HELLO))
    await ask(client, max_tokens=5, extra_headers={"anthropic-beta": "notes"})
    [request] = client.requests
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == KEY and request.headers["anthropic-beta"] == "notes"
    assert request.headers["anthropic-version"] == "2026-10-21"
    assert json.loads(request.content) == {"model": "m", "messages": [], "max_tokens": 5, "stream": True}


async def test_an_answer_arrives_in_pieces_and_adds_up(claude):
    events, message = await ask(claude(answer(
        *block(0, {"type": "thinking", "thinking": "", "signature": ""},
               {"type": "thinking_delta", "thinking": "Hm"}, {"type": "signature_delta", "signature": "abc"}),
        # httpx would take U+2028 for the end of a line
        *block(1, {"type": "text", "text": ""}, {"type": "text_delta", "text": "Grüße\u2028"}, {"type": "text_delta", "text": "🌅"}),
        *block(2, {"type": "tool_use", "id": "t1", "name": "list_existing", "input": {}}),
        *block(3, {"type": "tool_use", "id": "t2", "name": "control_device", "input": {}},
               {"type": "input_json_delta", "partial_json": '{"entity'}, {"type": "input_json_delta", "partial_json": '_ids": ["light.a"]}'}),
        stop_reason="tool_use")))
    assert [getattr(e, "text", getattr(e, "thinking", e.type)) for e in events] == [
        "message_start", "content_block_start", "Hm", "content_block_start", "Grüße\u2028", "🌅", "content_block_start", "content_block_start"]
    thinking, text, no_input, tool = message.content
    assert (thinking.thinking, thinking.signature, text.text) == ("Hm", "abc", "Grüße\u2028🌅")
    assert no_input.input == {} and tool.input == {"entity_ids": ["light.a"]} and tool.id == "t2"
    assert message.stop_reason == "tool_use"
    assert tokens(message.usage) == (9, 700, 0, 40) and message.usage.cache_creation.ephemeral_1h_input_tokens == 700


async def test_later_counts_replace_the_first_ones(claude):
    _, message = await ask(claude(answer(*HELLO, input_tokens=12, cache_read_input_tokens=None)))
    assert tokens(message.usage) == (12, 700, 0, 40)


async def test_a_tool_call_that_was_cut_off_does_not_break_the_reply(claude):
    _, message = await ask(claude(answer(
        *block(0, {"type": "tool_use", "id": "t", "name": "n", "input": {}}, {"type": "input_json_delta", "partial_json": '{"yaml": "ali'}),
        stop_reason="max_tokens")))
    assert message.content[0].input == {} and message.stop_reason == "max_tokens"


async def test_asks_again_when_claude_is_busy_or_out_of_reach(claude):
    busy = json.dumps({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}).encode()
    client = claude((529, {}, busy), (429, {"retry-after": "7"}, b"{}"), httpx.ConnectError("no route"), answer(*HELLO))
    _, message = await ask(client)
    assert message.content[0].text == "Hello" and len(client.requests) == 4
    assert client.waits[0] <= 0.5 and client.waits[1] == 7 and 1.5 <= client.waits[2] <= 2


@pytest.mark.parametrize("status, headers, body, kind, asked", [
    (529, {}, b"busy", "overloaded_error", 5),
    (500, {}, b"<html>", "api_error", 5),
    (500, {"x-should-retry": "false"}, b"<html>", "api_error", 1),
    (401, {}, b'{"type": "error", "error": {"type": "authentication_error", "message": "invalid x-api-key"}}', "authentication_error", 1),
    (400, {}, b'{"type": "error", "error": {"type": "invalid_request_error", "message": "too long"}}', "invalid_request_error", 1),
])
async def test_gives_up_with_the_reason(status, headers, body, kind, asked, claude):
    client = claude(*[(status, headers, body)] * 5)
    with pytest.raises(ClaudeError) as problem:
        await ask(client)
    assert problem.value.kind == kind and len(client.requests) == asked


async def test_a_lost_connection_does_not_give_away_the_key(claude):
    client = claude(*[httpx.LocalProtocolError(f"Illegal header value b'{KEY}'")] * 5)
    with pytest.raises(ClaudeError) as problem:
        await ask(client)
    assert problem.value.kind == claude_api.NO_CONNECTION and KEY not in str(problem.value)


@pytest.mark.parametrize("rest, kind", [
    (sse({"type": "error", "error": {"type": "overloaded_error", "message": "Overloaded"}}), "overloaded_error"),
    (b"", claude_api.NO_CONNECTION),
])
async def test_an_answer_that_breaks_off_is_an_error_and_is_not_asked_for_again(rest, kind, claude):
    client = claude(answer(*HELLO).split(b"event: message_delta")[0] + rest)
    with pytest.raises(ClaudeError) as problem:
        await ask(client)
    assert problem.value.kind == kind and len(client.requests) == 1
