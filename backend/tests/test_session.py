"""Sessions survive a backend restart, and the confirm gate survives with them."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from anthropic.types import TextBlock, ThinkingBlock, ToolUseBlock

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


def note(value):
    return ThinkingBlock(type="thinking", thinking=value, signature="s")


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
            if block.type == "thinking":
                yield SimpleNamespace(type="thinking", thinking=block.thinking)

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


def test_what_claude_writes_between_steps_is_shown_and_kept(client, claude):
    look = tool_use("list_existing", {}, id="toolu_1")
    fake = claude(
        ("tool_use", tool_use("hand_off", {"brief": "Porch light"}, id="toolu_0")),
        ("tool_use", note(""), note("I'll look at your automations first."), look),
        ("end_turn", note(""), text("There is none for the porch.")),
        ("end_turn", text("You're welcome.")),
    )
    lines = client.post("/api/chat", json={"message": "is my porch light automated?"}).text.splitlines()
    events = [json.loads(line.removeprefix("data: ")) for line in lines if line]
    assert [e.get("working") or e.get("text") for e in events if e.keys() & {"working", "text"}] == [
        "hand_off", "thinking", "I'll look at your automations first.", "list_existing", "thinking",
        "\n\n", "There is none for the porch.",
    ]
    shown = "I'll look at your automations first.\n\nThere is none for the porch."
    sid = events[0]["session_id"]
    replies.forget(sid)  # the page has shown it, so a reload gets the history
    assert client.get(f"/api/session/{sid}").json()["messages"][-1]["content"] == shown

    # Within the reply Claude gets its blocks back as they were, and later only what the user saw
    assert [b["type"] for b in fake.requests[2][-2]["content"]] == ["thinking", "thinking", "tool_use"]
    chat(client, "thanks", session_id=sid)
    assert "thinking" not in {b["type"] for m in fake.requests[3] if isinstance(m["content"], list) for b in m["content"]}
    assert "I'll look at your automations first." in json.dumps(fake.requests[3])


def test_asks_for_the_notes_only_where_claude_hides_them(client, claude):
    fake = claude(
        ("tool_use", tool_use("hand_off", {"brief": "Porch light"})),
        ("end_turn", text("Done.")),
    )
    chat(client, "porch light at sunset")
    small, expert = fake.kwargs
    assert "thinking" not in small and "extra_headers" not in small  # Haiku would refuse the request
    assert expert["thinking"]["display"] == "updates" and "anthropic-beta" in expert["extra_headers"]


def test_confirm_says_which_draft(client, claude, write_automation):
    """Several solutions may have been offered, and the one that was opened is not in the chat."""
    sid, sess = session.get_or_create(None, OWNER)
    sess["pending_automation"] = {"id": "porch_1", "kind": "automation", "is_existing": True, **PROPOSAL}
    session.save(sid)
    fake = claude(("end_turn", text("Saved.")))
    chat(client, session_id=sid, confirmed=True)
    assert "the automation with id porch_1" in json.dumps(fake.requests[0][-1])


def test_save_and_reload_after_restart():
    sid, sess = session.get_or_create(None, OWNER)
    sess["history"] += [{"role": "user", "content": "hi"}, {"role": "assistant", "content": [{"type": "text", "text": "Hello."}]}]
    sess["pending_automation"] = {"id": "a1", **PROPOSAL}
    session.save(sid)

    restart()
    reloaded_id, reloaded = session.get_or_create(sid, OWNER)
    assert reloaded_id == sid
    assert reloaded is not sess
    assert reloaded == sess


def test_a_reply_that_ended_with_the_backend_says_so(client, claude):
    sid, sess = session.get_or_create(None, OWNER)
    sess["history"].append({"role": "user", "content": "hi"})
    session.save(sid)

    assert client.get(f"/api/session/{sid}").json()["messages"][-1]["role"] == "user", "it may still be running"
    restart()
    assert client.get(f"/api/session/{sid}").json()["messages"][-1] == {"role": "assistant", "content": session.CUT_OFF}
    fake = claude(("end_turn", text("I'll go on.")))
    chat(client, session_id=sid, message="go on")
    assert session.CUT_OFF in json.dumps(fake.requests[0])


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
    saved = client.post("/api/chat", json={"message": "", "session_id": sid, "confirmed": True}).text
    write_automation.assert_awaited_once_with(draft_id, PROPOSAL["yaml"])
    assert json.dumps({"saved_draft": draft_id}) in saved, "the page must close the draft"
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
