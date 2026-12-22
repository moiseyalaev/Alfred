"""Anthropic SDK wrapper — agentic loop with tool use and SSE streaming."""
from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable

import anthropic

from .config import settings
from . import devices
from . import tools as tool_module

client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)


def _block_to_dict(block) -> dict:
    """Serialize a content block to only the fields the API accepts on replay."""
    if block.type == "text":
        return {"type": "text", "text": block.text}
    if block.type == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return {"type": block.type}

MODEL = "claude-sonnet-4-6"
MAX_TOKENS = 16000  # propose_solutions carries up to three complete automations
CONTEXT_DOMAINS = (
    "light,switch,climate,cover,automation,media_player,scene,script,input_boolean,"
    "fan,lock,alarm_control_panel,humidifier,water_heater,vacuum,lawn_mower,valve,siren,"
    "input_number,input_select,input_button"
)


async def stream_chat(
    session: dict,
    system_prompt: str,
    confirmed: bool = False,
    save: Callable[[], None] = lambda: None,
) -> AsyncIterator[str]:
    """
    Run the agentic loop: stream text, dispatch tool calls, loop until end_turn.
    Yields SSE data lines. Calls save() after every change to
    the session. A tool call joins the history only together with its result, because
    the API rejects a history that has one without the other.
    """
    messages = [{k: v for k, v in m.items() if k != "hidden"} for m in session["history"]]

    said_something = False

    while True:
        async with client.messages.stream(
            model=MODEL,
            max_tokens=MAX_TOKENS,
            system=system_prompt,
            messages=messages,
            tools=tool_module.TOOLS,
        ) as stream:
            new_step = True
            async for text in stream.text_stream:
                if new_step and said_something:
                    # Text before and after a tool call would otherwise run together
                    yield f"data: {json.dumps({'text': chr(10) * 2})}\n\n"
                new_step, said_something = False, True
                yield f"data: {json.dumps({'text': text})}\n\n"

            final = await stream.get_final_message()

        # Serialize content to dicts for storage and replay.
        # Only include fields the API accepts — model_dump() adds internal fields that cause 400s.
        content_dicts = [_block_to_dict(b) for b in final.content]

        if final.stop_reason != "tool_use":
            # A reply cut off at max_tokens can hold a tool call that will never run.
            content_dicts = [b for b in content_dicts if b["type"] != "tool_use"]
            if content_dicts:
                session["history"].append({"role": "assistant", "content": content_dicts})
                save()
            break

        # Dispatch all tool calls in this turn
        tool_results = []
        for block in final.content:
            if block.type != "tool_use":
                continue

            solutions_before = session.get("solutions")
            result_str = await tool_module.dispatch(block, session, confirmed)
            save()

            # Notify frontend when an automation or script is proposed
            if block.name in tool_module.DRAFT_TOOLS and session.get("pending_automation"):
                yield f"data: {json.dumps({'automation': session['pending_automation']})}\n\n"
            if session.get("solutions") is not solutions_before:
                yield f"data: {json.dumps({'solutions': session['solutions']})}\n\n"
            if tests := session.pop("tests", None):
                yield f"data: {json.dumps({'tests': tests})}\n\n"

            for event in devices.drain_events(session):
                yield f"data: {json.dumps(event)}\n\n"

            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_str,
            })

        step = [
            {"role": "assistant", "content": content_dicts},
            {"role": "user", "content": tool_results},
        ]
        messages.extend(step)
        session["history"].extend(step)
        save()
