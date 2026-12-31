"""One message can't cost more than its limit, whatever the models do."""
from types import SimpleNamespace

import pytest

from backend import claude_client, usage
from backend.budget import Budget, OverLimit
from backend.tests.test_devices import bridge  # noqa: F401
from backend.tests.test_session import FakeStream, text, tool_use
from backend.tests.test_stopping import lamp, reply  # noqa: F401

SONNET, OPUS, HAIKU = "claude-sonnet-5-6", "claude-opus-5-6", "claude-haiku-5-5"


def used(output=0, fresh=0, write=0, read=0):
    return SimpleNamespace(input_tokens=fresh, cache_creation_input_tokens=write,
                           cache_read_input_tokens=read, output_tokens=output)


def stream(stop_reason, *blocks, **counts):
    made = FakeStream(stop_reason, *blocks)
    made.message.usage = used(**counts)
    return made


@pytest.fixture
def asked(reply, monkeypatch):  # noqa: F811
    """Run a reply on Sonnet, whose output is $10 per million tokens, and list each request's max_tokens."""
    def run(*replies, **state):
        allowed = []
        original = Budget.max_tokens

        def max_tokens(self, *args):
            allowed.append(original(self, *args))
            return allowed[-1]

        monkeypatch.setattr(Budget, "max_tokens", max_tokens)
        return *reply(*replies, **state), allowed
    return run


def test_claude_may_write_only_what_is_left(asked, bridge):  # noqa: F811
    _, _, _, allowed = asked(stream("tool_use", lamp(), output=80_000), stream("end_turn", text("Done.")))
    assert allowed[0] == claude_client.EXPERT.max_tokens
    assert 15_000 < allowed[1] < 20_000, "20 cents are left, less the prompt"


def test_ends_before_a_request_it_cannot_pay_and_says_what_was_done(asked, bridge):  # noqa: F811
    said, chat, fake, _ = asked(stream("tool_use", lamp(), output=99_990))
    assert len(fake.requests) == 1
    assert "limit of $1.00 for one message" in said and "go on" in said and "desk" in said.lower()
    assert chat["history"][-1] == {"role": "assistant", "content": [{"type": "text", "text": said}], "cut_short": True}


def test_says_so_when_the_money_runs_out_while_writing(asked, bridge):  # noqa: F811
    said, chat, _, _ = asked(
        stream("tool_use", lamp(), output=80_000),
        stream("max_tokens", text("I'll write"), tool_use("propose_automation", {"name": "half"}, id="b"), output=19_000))
    assert "I'll write\n\nI stopped because" in said
    assert chat["pending_automation"] is None and "half" not in str(chat["history"])


def test_a_long_reply_within_the_limit_is_not_blamed_on_it(asked):
    said, *_ = asked(stream("max_tokens", text("Long"), output=32_000))
    assert said == "Long"


def test_what_was_waiting_for_a_yes_is_dropped(asked, bridge):  # noqa: F811
    unlock = tool_use("control_device", {"entity_ids": ["lock.front"], "service": "unlock"})
    _, chat, _, _ = asked(stream("tool_use", unlock, output=100_000))
    assert "pending_action" not in chat
    bridge.call_service.assert_not_awaited()


def test_all_models_share_one_limit():
    budget = Budget(100)
    budget.max_tokens(HAIKU, 8000, "x")
    budget.add(HAIKU, used(100_000))  # $0.05
    budget.max_tokens(SONNET, 32_000, "x")
    budget.add(SONNET, used(50_000))  # $0.50
    assert 22_000 < budget.max_tokens(OPUS, 32_000, "x") <= 22_500


def test_a_prompt_that_is_cached_is_not_priced_as_new():
    budget, prompt = Budget(100), "x" * 900_000  # 300,000 tokens: $0.75 to write on Sonnet, $0.03 to read
    assert budget.max_tokens(SONNET, 32_000, prompt) < 25_000
    budget.add(SONNET, used(output=1000, write=225_000))
    assert budget.max_tokens(SONNET, 32_000, prompt) == 32_000


def test_no_limit_and_unknown_prices():
    for budget, model in ((Budget(0), SONNET), (Budget(1), "unknown")):
        budget.add(model, used(10_000_000))
        assert budget.max_tokens(model, 32_000, "x") == 32_000
    with pytest.raises(OverLimit):
        Budget(1).max_tokens(SONNET, 32_000, "x")


def test_the_setting(client, member):
    url = "/api/usage/message-limit"
    assert client.get("/api/usage").json()["message_limit"] == 100
    assert client.put(url, json={"cents": 50}).json()["message_limit"] == usage.get_message_limit() == 50
    assert client.put(url, json={"cents": -1}).status_code in (400, 422)
    assert member.put(url, json={"cents": 0}).status_code == 403
