"""The limit on what one message may cost, on the whole app. Only with scripted replies."""
import pytest

from evals.fake_claude import FakeClaude


@pytest.fixture(autouse=True)
def one_cent(claude, sandbox):
    """Every message may cost a cent."""
    if not isinstance(claude, FakeClaude):
        pytest.skip("doesn't depend on what Claude says")
    limit = "/api/usage/message-limit"
    sandbox.app.put(limit, json={"cents": 1}).raise_for_status()
    yield
    sandbox.app.put(limit, json={"cents": 100}).raise_for_status()


# The inexpensive model gets by on a cent. The expert, which diagnose needs, does not.
@pytest.mark.scripted(
    [("control_device", {"entity_ids": ["light.desk_lamp"], "service": "turn_off"})],
    [("diagnose", {"entity_id": "automation.energy_saver"})],
)
def test_ends_before_the_expensive_model_and_says_what_was_done(home, chat, claude):
    reply = chat.say("turn off the desk lamp and find out why it keeps coming on")
    assert "limit of $0.01 for one message" in reply and "Desk Lamp" in reply
    assert home.changed() == {"light.desk_lamp": "off"}
    assert len(claude.script) == 1, "the expert must not have been asked"
    claude.script.clear()
