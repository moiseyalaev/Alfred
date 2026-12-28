"""Stop ends the reply, the paid request and the steps after it, and says what had already happened."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from backend.tests.conftest import OWNER
from backend import claude_client, devices, session, stopping, tools, usage
from backend.claude_client import EXPERT
from backend.stopping import Stop
from backend.tests.test_devices import bridge  # noqa: F401
from backend.tests.test_session import FakeClaude, FakeStream, note, text, tool_use


class SlowStream(FakeStream):
    """Writes its text, then goes on thinking forever."""

    closed = False

    async def __aiter__(self):
        async for event in super().__aiter__():
            yield event
        await asyncio.sleep(3600)

    async def __aexit__(self, *_exc):
        SlowStream.closed = True

    @property
    def current_message_snapshot(self):
        used = SimpleNamespace(input_tokens=1000, cache_creation_input_tokens=0, cache_read_input_tokens=0, output_tokens=1)
        used.model_copy = lambda update: SimpleNamespace(**{**vars(used), **update})
        return SimpleNamespace(content=self.final.content, usage=used)


@pytest.fixture
def reply(monkeypatch):
    """Run a reply, calling `on_event(event, stop)` for each thing the browser gets."""
    monkeypatch.setattr(SlowStream, "closed", False)

    async def run(*replies, on_event=lambda event, stop: None, stop=None, confirmed=False, **state):
        fake = FakeClaude(*replies)
        fake.stream = lambda messages, **kwargs: (
            fake.requests.append(messages), r if isinstance(r := fake.replies.pop(0), FakeStream) else FakeStream(*r))[1]
        monkeypatch.setattr(claude_client, "client", fake)
        chat = {"history": [{"role": "user", "content": "go"}], "pending_automation": None, "user_id": OWNER, **state}
        stop, said = stop or Stop(), ""
        async for line in claude_client.stream_chat(
            chat, {"expert": "prompt"}, "", confirmed=confirmed, role=EXPERT, stop=stop
        ):
            event = json.loads(line.removeprefix("data: "))
            said += event.get("text", "")
            on_event(event, stop)
        return said, chat, fake

    return lambda *a, **k: asyncio.run(asyncio.wait_for(run(*a, **k), 5))


def press_on(key, value=None):
    return lambda event, stop: stop.press() if key in event and value in (None, event[key]) else None


def lamp(entity_id="light.desk", id="toolu_1", **fields):
    return tool_use("control_device", {"entity_ids": [entity_id], "service": "turn_on", **fields}, id=id)


def results(chat):
    return [b["content"] for m in chat["history"] if isinstance(m["content"], list)
            for b in m["content"] if b["type"] == "tool_result"]


def test_stop_keeps_a_note_apart_from_the_text_after_it(reply):
    said, chat, _ = reply(SlowStream("end_turn", note("The sensor drops out."), text("So I")), on_event=press_on("text", "So I"))
    assert said == "The sensor drops out.\n\nSo I\n\nStopped. Nothing in your home was changed."
    assert chat["history"][-1]["content"][0]["text"] == said


def test_stop_ends_the_request_to_claude_and_keeps_what_was_said(reply, monkeypatch):
    recorded = []
    monkeypatch.setattr(usage, "record", lambda role, model, used: recorded.append(used))
    said, chat, fake = reply(SlowStream("end_turn", text("Let me think about it. " * 20)), on_event=press_on("text"))
    assert SlowStream.closed
    assert said.endswith("\n\nStopped. Nothing in your home was changed.")
    assert chat["history"][-1] == {"role": "assistant", "content": [{"type": "text", "text": said}], "cut_short": True}
    assert recorded[0].input_tokens == 1000 and recorded[0].output_tokens > 100, "the stopped part is paid for too"


def test_stop_before_claude_is_asked_costs_nothing(reply):
    stop = Stop()
    stop.press()
    said, _, fake = reply(stop=stop)
    assert fake.requests == [] and said.startswith("Stopped.")


def test_a_change_that_has_begun_is_finished_and_reported_and_the_next_never_starts(reply, bridge, monkeypatch):  # noqa: F811
    pressed = Stop()
    call = bridge.call_service

    async def slow_call(*args):
        pressed.press()
        await asyncio.sleep(0.01)
        return await call(*args)

    monkeypatch.setattr(devices.bridge, "call_service", slow_call)
    said, chat, fake = reply(
        ("tool_use", lamp(id="a"), lamp("switch.fan", id="b", reply="Both are on.")), stop=pressed)
    assert call.await_count == 1 and len(fake.requests) == 1
    assert "had already run" in said and "desk" in said.lower() and "fan" not in said.lower()
    assert json.loads(results(chat)[0])["ok"] and results(chat)[1] == claude_client.NOT_RUN


def test_stop_cancels_a_tool_that_only_reads(reply, monkeypatch):
    pressed, ended = Stop(), []

    async def simulate(*_args):
        pressed.press()
        try:
            await asyncio.sleep(3600)
        finally:
            ended.append(True)

    monkeypatch.setattr(tools.simulator, "run_with_live_home", simulate)
    test = tool_use("test_automation", {"title": "t", "yaml": "alias: x", "scenarios": [{}]})
    said, chat, _ = reply(("tool_use", test), stop=pressed)
    assert ended and results(chat) == [claude_client.NOT_RUN] and "Nothing" in said


def test_a_saved_automation_is_reported(reply, monkeypatch):
    pressed = Stop()
    monkeypatch.setattr(tools.versions, "deploy", AsyncMock(side_effect=lambda *_: pressed.press()))
    draft = {"id": "a1", "name": "Porch", "description": "", "yaml": "alias: Porch"}
    said, chat, _ = reply(("tool_use", tool_use("create_automation", {"automation_id": "a1"})),
                          stop=pressed, confirmed=True, pending_automation=draft)
    assert "Saved to Home Assistant: Porch" in said and chat["pending_automation"] is None


def test_a_failed_save_is_not_called_no_change(reply, monkeypatch):
    pressed = Stop()

    async def deploy(*_args):
        pressed.press()
        raise TimeoutError("no answer")

    monkeypatch.setattr(tools.versions, "deploy", deploy)
    draft = {"id": "a1", "name": "Porch", "description": "", "yaml": "alias: Porch"}
    said, _, _ = reply(("tool_use", tool_use("create_automation", {"automation_id": "a1"})),
                       stop=pressed, confirmed=True, pending_automation=draft)
    assert "Saving Porch failed" in said and "Nothing" not in said


def test_what_was_waiting_for_a_yes_is_dropped(reply, bridge):  # noqa: F811
    unlock = tool_use("control_device", {"entity_ids": ["lock.front"], "service": "unlock"})
    said, chat, _ = reply(("tool_use", unlock), on_event=press_on("pending_action"))
    assert "pending_action" not in chat and "Nothing" in said
    bridge.call_service.assert_not_awaited()


def test_confirmed_calls_that_have_not_begun_are_left_out(monkeypatch):
    stop = Stop()

    async def run(call):
        stop.press()
        return True, f"{call['text']}: done.", []

    monkeypatch.setattr(devices, "_run", run)
    held = {"pending_action": {"id": "x", "created_at": devices.time.time(), "calls": [
        {"text": "Unlock: Front", "domain": "lock"}, {"text": "Open: Garage", "domain": "cover"}]}}
    said = asyncio.run(devices.answer_pending(held, "yes", None, stop))
    assert said == "Unlock: Front: done.\n\nOpen: Garage: stopped before it began."


def test_only_the_person_who_asked_can_stop_it(client, member):
    running = stopping.start(OWNER, "r1")

    def press(device, request_id="r1"):
        return device.post("/api/chat/stop", json={"request_id": request_id}).json()["stopped"]

    assert not press(member) and not press(client, "another") and not running.pressed
    assert press(client) and running.pressed
    del running
    assert not press(client), "a finished reply must not be kept"


def test_reloading_shows_the_stop_as_its_own_paragraph():
    chat = {"history": [{"role": "user", "content": "go"}] + [
        {"role": "assistant", "content": [{"type": "text", "text": t}]} for t in ("Let me look.", "Stopped.")]}
    assert session.visible_messages(chat)[-1]["content"] == "Let me look.\n\nStopped."
