"""Opening another part of Home Assistant while Alfred is busy, on the whole app. Only with scripted replies."""
import threading

import pytest

from evals.fake_claude import KEEPS_GOING, FakeClaude

scripted = pytest.mark.scripted
away = threading.Event()


@pytest.fixture(autouse=True)
def fake(claude):
    if not isinstance(claude, FakeClaude):
        pytest.skip("needs a reply that waits for the test")
    claude.hung_up.clear()
    away.clear()
    yield claude
    away.set()


@scripted(
    ["One moment.", away, ("control_device", {"entity_ids": ["light.desk_lamp"], "service": "turn_off"})],
    ["The desk lamp is off."],
)
def test_goes_on_while_the_page_is_closed(fake, home, chat):
    chat.say("turn off the desk lamp, slowly", leave_at="text")
    messages, reply = chat.come_back()
    assert [m["role"] for m in messages] == ["user"] and {"text": "One moment."} in reply["events"]
    assert not fake.hung_up.is_set() and home.changed() == {}

    away.set()
    events = chat.rest_of(reply)
    assert home.changed() == {"light.desk_lamp": "off"} and events[-1] == {"done": True}
    assert any("device_action" in e for e in events) and {"text": "The desk lamp is off."} in events


@scripted(["Let me think.", KEEPS_GOING], ["Hello."])
def test_a_new_message_ends_the_reply_that_was_left(fake, home, chat):
    chat.say("tell me a very long story", leave_at="text")
    assert chat.say("hello") == "Hello."
    assert fake.hung_up.wait(5), "both replies would write to the same chat"
    assert [m["content"] for m in chat.come_back()[0]][1].endswith("Stopped. Nothing in your home was changed.")
