"""Sessions survive a backend restart, and the confirm gate survives with them."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from anthropic.types import TextBlock, ToolUseBlock

from backend.tests.conftest import OWNER
from backend import claude_client, main, session, tools
from backend import replies

PROPOSAL = {"name": "Porch", "description": "Porch light at sunset", "yaml": "alias: Porch 🌅\n"}


def restart():
    """Drop everything held in memory, as a new backend process would."""
    session.sessions.clear()
    replies._newest.clear()


def text(value):
    return TextBlock(type="text", text=value)


def tool_use(name, inp, id="toolu_1"):
    return ToolUseBlock(type="tool_use", id=id, name=name, input=inp)


USAGE = SimpleNamespace(
    input_tokens=100, cache_creation_input_tokens=None, cache_read_input_tokens=5000, output_tokens=40
)


class FakeClaude:
    """Plays scripted replies, built from real SDK blocks, through the streaming interface."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []
        self.kwargs = []
        self.messages = self

    def stream(self, *, messages, **kwargs):
        self.requests.append(json.loads(json.dumps(messages)))
        self.kwargs.append(kwargs)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return FakeStream(*reply)


class FakeStream:
    def __init__(self, stop_reason, *blocks):
        self.final = SimpleNamespace(type="message", stop_reason=stop_reason, content=list(blocks), usage=USAGE)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False

    async def __aiter__(self):
        for block in self.final.content:
            yield SimpleNamespace(type="content_block_start", content_block=block)
            if block.type == "text":
                yield SimpleNamespace(type="text", text=block.text)

    async def get_final_message(self):
        return self.final


@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setattr(main, "get_entities", AsyncMock(return_value=([], True)))

    def script(*replies):
        fake = FakeClaude(*replies)
        monkeypatch.setattr(claude_client, "client", fake)
        return fake

    return script


@pytest.fixture
def write_automation(monkeypatch):
    write = AsyncMock()
    monkeypatch.setattr(tools.bridge, "write_automation", write)
    monkeypatch.setattr(tools.bridge, "get_automation_config", AsyncMock(return_value={"alias": "Porch"}))
    return write


def chat(client, message="", **body):
    resp = client.post("/api/chat", json={"message": message, **body})
    assert resp.status_code == 200
    first = resp.text.splitlines()[0]
    return json.loads(first.removeprefix("data: "))["session_id"]


def propose(client, claude):
    claude(
        ("tool_use", tool_use("hand_off", {"brief": "Porch light at sunset"}, id="toolu_0")),
        ("tool_use", text("Drafting. "), tool_use("propose_automation", PROPOSAL)),
        ("end_turn", text("Confirm if it looks right.")),
    )
    return chat(client, "porch light at sunset")


def test_reply_says_what_it_is_working_on(client, claude):
    claude(
        ("tool_use", tool_use("hand_off", {"brief": "Porch light"}, id="toolu_0")),
        ("tool_use", text("Drafting."), tool_use("propose_automation", PROPOSAL)),
        ("end_turn", text("Done.")),
    )
    lines = client.post("/api/chat", json={"message": "porch light at sunset"}).text.splitlines()
    events = [json.loads(line.removeprefix("data: ")) for line in lines if line]
    steps = [e.get("working") or e.get("text") or "draft" for e in events if e.keys() & {"working", "text", "automation"}]
    assert steps == [
        "hand_off", "thinking",
        "Drafting.", "propose_automation", "draft", "thinking",
        "\n\n", "Done.",
    ]


def test_save_and_reload_after_restart():
    sid, sess = session.get_or_create(None, OWNER)
    sess["history"].append({"role": "user", "content": "hi"})
    sess["pending_automation"] = {"id": "a1", **PROPOSAL}
    session.save(sid)

    restart()
    reloaded_id, reloaded = session.get_or_create(sid, OWNER)
    assert reloaded_id == sid
    assert reloaded is not sess
    assert reloaded == sess


def test_unknown_session_gets_a_new_id():
    sid, sess = session.get_or_create("never-seen", OWNER)
    assert sid != "never-seen"
    assert sess == {"history": [], "pending_automation": None, "user_id": OWNER}


def test_clear_removes_saved_session_and_late_save_does_not_restore_it():
    sid, _ = session.get_or_create(None, OWNER)
    session.save(sid)
    session.clear(sid, OWNER)
    session.save(sid)  # a reply that was still streaming
    restart()
    assert session.get(sid, OWNER) is None


def test_streamed_reply_and_tool_calls_survive_restart(client, claude):
    sid = propose(client, claude)
    before = session.sessions[sid]

    restart()
    after = session.get(sid, OWNER)
    assert after == before
    assert after["pending_automation"]["yaml"] == PROPOSAL["yaml"]
    assert [m["role"] for m in after["history"]] == ["user", "assistant", "user", "assistant", "user", "assistant"]

    # The restored history, tool blocks included, is what Claude receives next.
    restart()
    fake = claude(("end_turn", text("Sure.")))
    assert chat(client, "make it 11pm", session_id=sid, edited_yaml="alias: Edited\n") == sid
    *earlier, newest = fake.requests[0]
    assert earlier[-1]["content"][-1].pop("cache_control")
    assert earlier == before["history"]
    context, message = newest["content"]
    assert message["text"] == "make it 11pm"
    assert "alias: Edited" in context["text"]

    restart()
    assert session.get(sid, OWNER)["pending_automation"]["yaml"] == "alias: Edited\n"


def test_failure_after_a_tool_call_keeps_the_draft_and_a_valid_history(client, claude):
    claude(
        ("tool_use", tool_use("hand_off", {"brief": "Porch light"}, id="toolu_0")),
        ("tool_use", tool_use("propose_automation", PROPOSAL)),
        RuntimeError("API down"),
    )
    sid = chat(client, "porch light at sunset")
    assert client.get(f"/api/session/{sid}").json()["reply"]["events"][-2:] == [{"error": replies.FAILED}, {"done": True}]
    restart()
    saved = session.get(sid, OWNER)
    assert saved["pending_automation"]["name"] == "Porch"
    assert saved["history"][3]["content"][0]["type"] == "tool_use"
    assert saved["history"][4]["content"][0]["type"] == "tool_result"


def test_tool_call_cut_off_by_token_limit_is_not_saved(client, claude):
    claude(("max_tokens", text("Here is"), tool_use("propose_automation", {})))
    sid = chat(client, "porch light at sunset")
    restart()
    assert session.get(sid, OWNER)["history"][-1]["content"] == [{"type": "text", "text": "Here is"}]


def test_restored_draft_still_needs_confirmation(client, claude, write_automation):
    sid = propose(client, claude)
    restart()
    draft_id = session.get(sid, OWNER)["pending_automation"]["id"]
    create = tool_use("create_automation", {"automation_id": draft_id}, id="toolu_2")

    fake = claude(("tool_use", create), ("end_turn", text("Please confirm.")))
    chat(client, "yes, deploy it", session_id=sid)
    write_automation.assert_not_awaited()
    assert "not confirmed" in fake.requests[1][-1]["content"][0]["content"]
    restart()
    assert session.get(sid, OWNER)["pending_automation"]["id"] == draft_id

    claude(("tool_use", create), ("end_turn", text("Done.")))
    chat(client, session_id=sid, confirmed=True)
    write_automation.assert_awaited_once_with(draft_id, PROPOSAL["yaml"])
    restart()
    assert session.get(sid, OWNER)["pending_automation"] is None

    # An earlier confirmation does not carry over to a later request.
    session.get(sid, OWNER)["pending_automation"] = {"id": draft_id, "kind": "automation", **PROPOSAL}
    session.save(sid)
    restart()
    claude(("tool_use", create), ("end_turn", text("Please confirm.")))
    chat(client, "again", session_id=sid)
    write_automation.assert_awaited_once()


def test_restore_endpoint_returns_what_the_browser_showed(client, claude, write_automation):
    sid = propose(client, claude)
    claude(("end_turn", text("Written.")))
    chat(client, session_id=sid, confirmed=True)
    restart()

    body = client.get(f"/api/session/{sid}").json()
    assert body["messages"] == [
        {"role": "user", "content": "porch light at sunset"},
        {"role": "assistant", "content": "Drafting. \n\nConfirm if it looks right."},
        {"role": "assistant", "content": "Written."},  # the injected confirm message is hidden
    ]
    assert body["automation"]["name"] == "Porch"


def test_delete_endpoint_forgets_the_session(client, claude):
    sid = propose(client, claude)
    restart()
    assert client.delete(f"/api/session/{sid}").status_code == 204
    assert client.get(f"/api/session/{sid}").status_code == 404
