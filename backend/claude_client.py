"""Anthropic SDK wrapper — agentic loop with model routing, tool use and SSE streaming.

Every message starts with the inexpensive chat model. It controls devices and answers
questions itself, and calls hand_off for building or debugging. The rest of that reply then
comes from the expert model, which can call get_help for what it can't solve. The user can also
ask for the strongest model by name. The chat model has no tools to draft or diagnose with, so this
does not depend on it following its prompt.

People who aren't admins get a third role: the chat model, without hand_off or anything else
that reads or changes automations.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

import anthropic

from .budget import Budget, OverLimit
from .config import settings
from . import devices
from . import tools as tool_module
from . import spending_alert, usage
from .stopping import Stop, Stopped

log = logging.getLogger(__name__)

# While Claude answers, something arrives every few seconds, so a long silence is a lost connection.
# A request that is refused because Claude is busy is tried again, with a growing wait.
client = anthropic.AsyncAnthropic(
    api_key=settings.anthropic_api_key, timeout=anthropic.Timeout(120, connect=15), max_retries=4)

CONTEXT_DOMAINS = (
    "light,switch,climate,cover,automation,media_player,scene,script,input_boolean,"
    "fan,lock,alarm_control_panel,humidifier,water_heater,vacuum,lawn_mower,valve,siren,"
    "input_number,input_select,input_button"
)


@dataclass(frozen=True)
class Role:
    """One of the models, with everything about its requests that must not vary."""

    name: str
    model: str
    effort: str
    max_tokens: int  # includes thinking
    tools: list[dict]
    prompt_cache: dict  # how long Claude keeps the system prompt ready to use

    @property
    def tool_names(self) -> set[str]:
        return {t["name"] for t in self.tools}


CACHE = {"type": "ephemeral"}  # 5 minutes
# Costs 2x instead of 1.25x to store, which is little at the chat model's price
CACHE_FOR_AN_HOUR = {"type": "ephemeral", "ttl": "1h"}

# Commands come minutes apart, and each should find the description of the home still cached
CHAT = Role("chat", settings.chat_model, "low", 8000, tool_module.CHAT_TOOLS, CACHE_FOR_AN_HOUR)
MEMBER = Role("member", settings.chat_model, "low", 8000, tool_module.MEMBER_TOOLS, CACHE_FOR_AN_HOUR)
# An admin who talks through Assist, which opens on a locked phone: a member's tools, and no hand-off
SPOKEN = Role("spoken", settings.chat_model, "low", 8000, tool_module.MEMBER_TOOLS, CACHE_FOR_AN_HOUR)
# propose_solutions carries up to three complete automations
HARD = Role("hard", settings.hard_model, "medium", 32000, tool_module.HARD_TOOLS, CACHE)
# With one model for both, there is nobody to get help from
EXPERT = Role("expert", settings.expert_model, "medium", 32000,
              tool_module.HARD_TOOLS if settings.expert_model == settings.hard_model else tool_module.EXPERT_TOOLS, CACHE)

# These hide what they write between two steps ("The sensor drops out every night, so I'll check its
# battery") unless a request asks for it, and refuse to be asked without the header.
_HIDE_NOTES = ("claude-fable-5", "claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-5", "claude-sonnet-5-6")
_SHOW_NOTES = {
    "thinking": {"type": "adaptive", "display": "updates"},
    "extra_headers": {"anthropic-beta": "thinking-display-updates-2026-08-18"},
}

# The strongest model stays on the case for a while, for "that didn't help" and the like
HARD_FOR_SECONDS = 30 * 60

REFUSED = "Sorry, I can't help with that request."
NOT_RUN = "Not run: the user pressed Stop."


def asks_for_hard_model(message: str) -> bool:
    """Whether the user asks for the strongest model by its name, as in "use Opus for this"."""
    family = settings.hard_model.removeprefix("claude-").split("-")[0]
    return bool(re.search(
        rf"(?<!don't )(?<!not )(?<!never )\b(use|using|with|ask|let|try|get|have|bring in|switch to) (claude )?{re.escape(family)}\b",
        message.replace("’", "'"), re.IGNORECASE))


def _block_to_dict(block) -> dict:
    """Serialize a content block to only the fields the API accepts on replay."""
    if block.type == "text":
        return {"type": "text", "text": block.text}
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    if block.type == "thinking":
        return {"type": "thinking", "thinking": block.thinking, "signature": block.signature}
    if block.type == "redacted_thinking":
        return {"type": "redacted_thinking", "data": block.data}
    return {"type": block.type}


def _without_thinking(content: list[dict]) -> list[dict]:
    return [b for b in content if b["type"] not in ("thinking", "redacted_thinking")]


def _to_save(content: list[dict]) -> list[dict]:
    """Without the thinking, but with the notes the user saw. Those come as thinking that has a text."""
    return _without_thinking([
        {"type": "text", "text": b["thinking"]} if b["type"] == "thinking" and b["thinking"].strip() else b
        for b in content
    ])


def _as_blocks(content: str | list[dict]) -> list[dict]:
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def _unfinished(history: list[dict]) -> list[bool]:
    """For each message, whether its reply was cut short: then nothing was said yet about what was read."""
    found: list[bool] = []
    for m in reversed(history):
        is_from_user = isinstance(m["content"], str) and m["role"] == "user"
        found.append(not is_from_user and (m.get("cut_short", False) or bool(found) and found[-1]))
    return found[::-1]


def _without_old_results(content: str | list[dict], outside: set[str], keep_long: bool) -> str | list[dict]:
    """The content of an earlier message without the results of these tool calls, and without long ones."""
    if isinstance(content, str):
        return content
    longest = float("inf") if keep_long else tool_module.MAX_OLD_RESULT
    return [{**b, "content": tool_module.OUTSIDE_TEXT_GONE}
            if b["type"] == "tool_result" and (b["tool_use_id"] in outside or len(b["content"]) > longest)
            else b for b in content]


def _build_messages(history: list[dict], turn_context: str) -> list[dict]:
    """The saved chat plus the live context, which goes in the newest user message only.

    The cache marker sits just before that message: up to there the next request is the same. So
    whatever is left out has to depend only on the reply it is in, never on how long ago that was.
    """
    outside = {b["id"] for m in history if m["role"] == "assistant" for b in _as_blocks(m["content"])
               if b["type"] == "tool_use" and b["name"] in tool_module.OUTSIDE_TEXT_TOOLS}
    messages = [{"role": m["role"], "content": _without_old_results(m["content"], outside, is_unfinished)}
                for m, is_unfinished in zip(history, _unfinished(history))]
    newest = messages[-1]
    messages[-1] = {
        "role": "user",
        "content": [{"type": "text", "text": turn_context}, *_as_blocks(newest["content"])],
    }
    if len(messages) > 1:
        *start, last = _as_blocks(messages[-2]["content"])
        messages[-2] = {**messages[-2], "content": [*start, {**last, "cache_control": CACHE}]}
    return messages


def _newest_words(history: list[dict]) -> str:
    """What the user just said."""
    content = history[-1]["content"]
    return content if isinstance(content, str) else ""


def _working_on(what: str) -> str:
    """Tells the browser what to show while there is no text: a tool's name, or "thinking"."""
    return f"data: {json.dumps({'working': what})}\n\n"


async def _ask(role: Role, prompt: str, messages: list[dict], budget: Budget) -> AsyncIterator:
    """One request to Claude: the events of its stream, and last the complete message.

    Raises OverLimit if the budget doesn't allow it, or ran out while Claude was writing.
    """
    max_tokens = budget.max_tokens(role.model, role.max_tokens, prompt, role.tools, messages)
    asked_at = time.monotonic()
    async with client.messages.stream(
        model=role.model,
        max_tokens=max_tokens,
        system=[{"type": "text", "text": prompt, "cache_control": role.prompt_cache}],
        messages=messages,
        tools=role.tools,
        output_config={"effort": role.effort},
        cache_control=CACHE,  # the end of the request, for the next step of this loop
        **(_SHOW_NOTES if role.model.startswith(_HIDE_NOTES) else {}),
    ) as stream:
        has_started = False
        try:
            async for event in stream:
                has_started = True
                yield event
            final = await stream.get_final_message()
        except (asyncio.CancelledError, GeneratorExit):
            if has_started:
                _record_unfinished(role, stream.current_message_snapshot)
            raise
    log.info("timing: %s took %.2fs", role.name, time.monotonic() - asked_at)
    _record(role, final.usage)
    budget.add(role.model, final.usage)
    if final.stop_reason == "max_tokens" and max_tokens < role.max_tokens:
        raise OverLimit
    yield final


def _record(role: Role, used) -> None:
    if passed := usage.record(role.name, role.model, used):
        spending_alert.send_soon(passed)


def _record_unfinished(role: Role, message) -> None:
    """Claude counts the output only at the end, so go by its length: about 4 characters per token."""
    written = len(json.dumps([_block_to_dict(b) for b in message.content], default=str)) // 4
    output = max(message.usage.output_tokens, written)
    _record(role, message.usage.model_copy(update={"output_tokens": output}))


def _over_limit(budget: Budget) -> str:
    return (f"I stopped because going on would pass the limit of ${budget.limit:.2f} for one message. "
            "Say “go on” and I’ll continue, with the same limit again.")


def _what_ran(why: str, changes: list[str]) -> str:
    """The end of a reply that was cut short. It stays in the chat, so the model knows as well."""
    if not changes:
        return f"{why} Nothing in your home was changed."
    return f"{why} This had already run and was not undone:\n\n" + "\n".join(f"- {c}" for c in changes)


async def stream_chat(
    session: dict,
    prompts: dict[str, str],
    turn_context: str,
    confirmed: bool = False,
    save: Callable[[], None] = lambda: None,
    role: Role = CHAT,
    stop: Stop | None = None,
) -> AsyncIterator[str]:
    """
    Run the agentic loop: stream text, dispatch tool calls, loop until end_turn.
    `prompts` holds the system prompt of each role, by name. `role` answers first.
    Yields SSE data lines. Calls save() after every change to
    the session. A tool call joins the history only together with its result, because
    the API rejects a history that has one without the other.

    `stop` ends the request to Claude, or a tool that only reads, at once. A change to the home
    that has begun is finished, so that the reply can say what happened; no other one starts.
    The limit on what one message may cost ends the reply in the same way.
    """
    stop = stop or Stop()
    budget = Budget(usage.get_message_limit())
    messages = _build_messages(session["history"], turn_context)
    is_admin = role is not MEMBER
    if is_admin and role is not SPOKEN and asks_for_hard_model(_newest_words(session["history"])):
        session["hard_until"] = time.time() + HARD_FOR_SECONDS
        role = HARD
    said_something = False
    changes: list[str] = []  # made to the home during this reply
    read_outside_text = False
    # Confirm covers the draft the user was looking at, not one the model makes during this reply
    approved = session.get("pending_automation") if confirmed else None

    while True:
        step_text = ""
        is_new_block = True
        try:
            async for event in stop.each(_ask(role, prompts[role.name], messages, budget)):
                final = event  # the last one is the complete message
                if event.type == "content_block_start":
                    is_new_block = True
                    if event.content_block.type == "tool_use":
                        # Said now, because writing the input (a whole automation) can take longest
                        yield _working_on(event.content_block.name)
                # Thinking is empty, except for the notes between steps
                words = event.text if event.type == "text" else event.thinking if event.type == "thinking" else ""
                if not words:
                    continue
                if is_new_block and said_something:
                    # Text before and after a tool call would otherwise run together
                    yield f"data: {json.dumps({'text': chr(10) * 2})}\n\n"
                    step_text += "\n\n" if step_text else ""
                is_new_block = False
                step_text += words
                said_something = True
                yield f"data: {json.dumps({'text': words})}\n\n"
        except (Stopped, OverLimit) as end:
            note = _what_ran("Stopped." if isinstance(end, Stopped) else _over_limit(budget), changes)
            text = f"{step_text}\n\n{note}" if step_text else note
            session["history"].append(
                {"role": "assistant", "content": [{"type": "text", "text": text}], "cut_short": True})
            session.pop("pending_action", None)  # a later "yes" must not run what was just stopped
            save()
            yield f"data: {json.dumps({'text': chr(10) * 2 + note if said_something else note})}\n\n"
            break

        answered_at = time.monotonic()
        # Serialize content to dicts for storage and replay.
        # Only include fields the API accepts — model_dump() adds internal fields that cause 400s.
        content_dicts = [_block_to_dict(b) for b in final.content]
        # Thinking has to be replayed within this loop, but it is only valid after exactly the
        # same request, so it is never saved.
        saved_dicts = _to_save(content_dicts)

        if final.stop_reason != "tool_use":
            # A reply cut off at max_tokens can hold a tool call that will never run.
            saved_dicts = [b for b in saved_dicts if b["type"] != "tool_use"]
            if final.stop_reason == "refusal" and not saved_dicts:
                saved_dicts = [{"type": "text", "text": REFUSED}]
                yield f"data: {json.dumps({'text': REFUSED})}\n\n"
            if saved_dicts:
                session["history"].append({"role": "assistant", "content": saved_dicts})
                save()
            break

        # Dispatch all tool calls in this turn
        next_role = role
        tool_results = []
        for block in final.content:
            if block.type != "tool_use":
                continue

            solutions_before = session.get("solutions")
            draft_before = session.get("pending_automation")
            if stop.pressed:
                result_str = NOT_RUN
            elif block.name not in role.tool_names:
                # It can see the other model's calls in the history and try the same
                result_str = f"You don't have {block.name}." + (" Call hand_off if it is needed." if "hand_off" in role.tool_names else "")
            elif block.name == "hand_off":
                next_role = HARD if session.get("hard_until", 0) > time.time() else EXPERT
                result_str = "Handed off to the specialist, who continues from here."
            elif block.name == "get_help":
                next_role = HARD
                session["hard_until"] = time.time() + HARD_FOR_SECONDS
                result_str = "The stronger model continues from here."
            else:
                work = tool_module.dispatch(
                    block, session,
                    confirmed=approved is not None and session.get("pending_automation") is approved,
                    is_admin=is_admin,
                    read_outside_text=read_outside_text,
                )
                try:
                    result_str = await (work if block.name in tool_module.CHANGES_HOME else stop.until(work))
                except Stopped:
                    result_str = NOT_RUN
                read_outside_text = read_outside_text or block.name in tool_module.OUTSIDE_TEXT_TOOLS
            save()

            # Notify frontend when an automation or script is proposed
            if block.name in tool_module.DRAFT_TOOLS and session.get("pending_automation"):
                yield f"data: {json.dumps({'automation': session['pending_automation']})}\n\n"
            if session.get("solutions") is not solutions_before:
                yield f"data: {json.dumps({'solutions': session['solutions']})}\n\n"
            if tests := session.pop("tests", None):
                yield f"data: {json.dumps({'tests': tests})}\n\n"

            if block.name in tool_module.CREATE_TOOLS and draft_before and not session.get("pending_automation"):
                changes.append(f"Saved to Home Assistant: {draft_before['name']}")
                yield f"data: {json.dumps({'saved_draft': draft_before['id']})}\n\n"  # so that the page closes it
            elif block.name in tool_module.CREATE_TOOLS and result_str.startswith("Error writing"):
                changes.append(f"Saving {draft_before['name']} failed, so check it in Home Assistant")
            for event in devices.drain_events(session):
                if "device_action" in event:
                    changes.append(event["device_action"]["text"])
                yield f"data: {json.dumps(event)}\n\n"

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_str,
            })

        calls = [b for b in saved_dicts if b["type"] == "tool_use"]
        log.info("timing: %s took %.2fs", ", ".join(c["name"] for c in calls), time.monotonic() - answered_at)
        results = {"role": "user", "content": tool_results}
        messages.extend([{"role": "assistant", "content": content_dicts}, results])
        session["history"].extend([{"role": "assistant", "content": saved_dicts}, results])
        save()

        if reply := devices.finished_reply(calls, [r["content"] for r in tool_results]):
            session["history"].append({"role": "assistant", "content": [{"type": "text", "text": reply}]})
            save()
            yield f"data: {json.dumps({'text': chr(10) * 2 + reply if said_something else reply})}\n\n"
            break

        if next_role is not role:
            # The chat model's thinking is tied to its own prompt and tools
            messages = [
                {**m, "content": _without_thinking(m["content"])} if m["role"] == "assistant" else m
                for m in messages
            ]
            role = next_role
        yield _working_on("thinking")
