"""The Stop button, on the whole app. What Claude says doesn't matter here, so only with scripted replies."""
import pytest

from evals.fake_claude import KEEPS_GOING, FakeClaude

scripted = pytest.mark.scripted


@pytest.fixture(autouse=True)
def fake(claude):
    if not isinstance(claude, FakeClaude):
        pytest.skip("needs a reply that never ends")
    claude.hung_up.clear()
    return claude


@scripted(["Let me think.", KEEPS_GOING], ["Hello."])
def test_stop_ends_the_paid_request_and_the_chat_goes_on(fake, home, chat):
    reply = chat.say("tell me a very long story", stop_at="text")
    assert reply == "Let me think.\n\nStopped. Nothing in your home was changed."
    assert fake.hung_up.wait(5), "Claude would go on writing, and charging"
    assert chat.say("hello") == "Hello."


@scripted(
    [("control_device", {"entity_ids": ["light.desk_lamp"], "service": "turn_off"})],
    ["Now the others.", KEEPS_GOING],
)
def test_says_what_had_already_happened(fake, home, chat):
    reply = chat.say("turn off the lights one by one", stop_at="text")
    assert "had already run and was not undone" in reply and "Desk Lamp" in reply
    assert home.changed() == {"light.desk_lamp": "off"}
    assert fake.hung_up.wait(5)
