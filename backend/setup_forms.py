"""Home Assistant's own forms for connecting things, shown as a card in the chat.

Claude only picks which form to open. What the user fills in, such as a password, goes from the
browser to Home Assistant and is never in the chat, in our database or in a log. Forms with
parts this card can't show are finished in Home Assistant.
"""
from __future__ import annotations

import difflib
import json
import re
from typing import Any, Optional

import httpx

from . import bridge_client as bridge

TOOL = {
    "name": "open_setup_form",
    "description": (
        "Show the user the form to connect something, as a card in the chat: set up an integration, "
        "finish one that Home Assistant discovered, sign in again, change the address or settings of "
        "one that supports it, or fix an open repair. The user fills it in; you never see the answers. "
        "Call it once and end your turn."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "kind": {
                "type": "string",
                "enum": ["add", "discovered", "sign_in", "reconfigure", "repair"],
                "description": (
                    "add: a new integration. discovered: from discovered_but_not_set_up. sign_in: "
                    "needs_sign_in is true. reconfigure: can_be_reconfigured is true. repair: a repair with an issue_id"
                ),
            },
            "integration": {
                "type": "string",
                "description": "Its domain, e.g. hue, mqtt or shelly. If you don't know it, try the name with "
                               "underscores: if that is wrong, you get similar names back",
            },
            "id": {
                "type": "string",
                "description": "From check_connections: the flow_id for discovered, the entry_id for sign_in and "
                               "reconfigure, the issue_id for repair. Leave out for add.",
            },
        },
        "required": ["kind", "integration"],
    },
}

_SECRET = re.compile(r"passw|secret|token|api_?key|\bpin\b|code|psk|private", re.IGNORECASE)
_SUCCESS = re.compile(r"successful|^already_configured$")
_PLACEHOLDER = re.compile(r"\{(\w+)\}")
_PLAIN = {"string": "text", "integer": "number", "float": "number", "boolean": "boolean",
          "select": "select", "multi_select": "multi"}


class SetupError(Exception):
    """Something to tell the user about the form."""


async def open_form(inp: dict, session: dict) -> str:
    """Handle the tool call: check that there is such a form, and put its card in the chat."""
    try:
        return await _open_form(inp["kind"], inp["integration"], inp.get("id") or "", session)
    except httpx.HTTPError as e:
        return f"Could not look that up in Home Assistant: {type(e).__name__}. Nothing was shown."


async def _open_form(kind: str, domain: str, target: str, session: dict) -> str:
    name = domain.replace("_", " ").title()
    if kind == "add":
        known = await bridge.get_setup_handlers()
        if domain not in known:
            close = difflib.get_close_matches(domain, known, 5) + [k for k in known if domain in k][:5]
            return (f"Home Assistant has no form for '{domain}'. "
                    + (f"Similar: {', '.join(dict.fromkeys(close))}." if close else "Tell the user."))
    else:
        raw = await bridge.get_connections()
        found: Optional[dict] = None
        if kind == "discovered":
            found = next((f for f in raw.get("flows") or [] if f["flow_id"] == target), None)
            name = ((found or {}).get("context", {}).get("title_placeholders") or {}).get("name") or name
        elif kind == "repair":
            issues = (raw.get("issues") or {}).get("issues") or []
            found = next((i for i in issues if (i["domain"], i["issue_id"]) == (domain, target) and i["is_fixable"]), None)
        else:
            found = next((e for e in raw["entries"] if e["entry_id"] == target), None)
            name = (found or {}).get("title") or name
            if found and kind == "sign_in" and not _sign_in_flow(raw, target):
                return "That integration isn't waiting for a new sign-in. Nothing was shown."
            if found and kind == "reconfigure" and not found.get("supports_reconfigure"):
                return ("That integration's settings can't be changed with a form. Nothing was shown. The user can "
                        "look under Configure in Home Assistant, or remove and add it again there.")
        if found is None or found.get("handler", found.get("domain")) != domain:
            return f"There is no such form: {kind} {domain} {target}. Use the ids from check_connections."
    session.setdefault("device_events", []).append(
        {"setup": {"kind": kind, "integration": domain, "id": target, "name": name}})
    return ("The user now sees a card with the form. Say in one sentence what they need at hand. You won't see "
            "what they fill in or how it went: check_connections shows that later.")


def _sign_in_flow(raw: dict, entry_id: str) -> Optional[str]:
    return next((f["flow_id"] for f in raw.get("flows") or []
                 if f["context"].get("source") == "reauth" and f["context"].get("entry_id") == entry_id), None)


async def start(kind: str, integration: str, target: str) -> dict:
    """Open the form when the user presses Start."""
    if kind == "add":
        step = await bridge.start_setup("config", {"handler": integration})
    elif kind == "reconfigure":
        step = await bridge.start_setup("config", {"handler": integration, "entry_id": target})
    elif kind == "repair":
        step = await bridge.start_setup("repair", {"handler": integration, "issue_id": target})
    else:
        if kind == "sign_in":
            target = _sign_in_flow(await bridge.get_connections(), target) or ""
        if not target:
            raise SetupError("Home Assistant no longer asks for this.")
        step = await _step("GET", "config", target)
    flow = "repair" if kind == "repair" else "config"
    # Ours to throw away. Home Assistant would forget a discovered device until it restarts.
    return await _show(step, flow, integration, ours=kind in ("add", "reconfigure", "repair"))


async def _step(method: str, flow: str, flow_id: str, values: Optional[dict] = None) -> httpx.Response:
    # Both come from the browser and become part of an address on the bridge
    if flow not in ("config", "repair") or not re.fullmatch(r"[A-Za-z0-9]+", flow_id):
        raise SetupError("There is no such form.")
    return await bridge.setup_step(method, flow, flow_id, values)


async def answer(flow: str, flow_id: str, integration: str, values: dict) -> dict:
    try:
        json.dumps(values, ensure_ascii=False, allow_nan=False).encode()
    except ValueError:  # NaN, or half of a character
        raise SetupError("The form holds something Home Assistant can't read. Check what you filled in.") from None
    return await _show(await _step("POST", flow, flow_id, values), flow, integration)


async def look(flow: str, flow_id: str, integration: str) -> dict:
    return await _show(await _step("GET", flow, flow_id), flow, integration)


async def cancel(flow: str, flow_id: str) -> None:
    await _step("DELETE", flow, flow_id)


async def _show(response, flow: str, integration: str, ours: bool = False) -> dict:
    try:
        step = response.json()
    except ValueError:
        step = {}
    if response.status_code == 404:
        raise SetupError("This form has expired. Ask me to open it again.")
    if response.status_code != 200 or not isinstance(step, dict):
        errors = step.get("errors") if isinstance(step, dict) else None
        detail = "; ".join(f"{k}: {v}" for k, v in errors.items()) if isinstance(errors, dict) else None
        raise SetupError(detail or (isinstance(step, dict) and step.get("message")) or "Home Assistant refused this.")
    try:
        texts = await bridge.get_translations(integration, "issues" if flow == "repair" else "config")
    except httpx.HTTPError:
        texts = {}  # the fields' own names will do
    shown = describe(step, texts, flow, integration)
    if shown["status"] == "elsewhere" and ours:
        await cancel(flow, step["flow_id"])
    return {**shown, "flow": flow, "flow_id": step.get("flow_id"), "ours": ours}


def describe(step: dict, texts: dict[str, str], flow: str, integration: str) -> dict:
    """One step of a form in terms of what the card can show."""
    placeholders = step.get("description_placeholders") or {}
    step_id = step.get("step_id")

    def text(path: str) -> Optional[str]:
        if flow == "config":
            found = texts.get(f"component.{integration}.config.{path}")
        else:  # below the issue, whose name isn't in the step
            found = next((v for k, v in texts.items() if k.endswith(f".fix_flow.{path}")), None)
        return found and _PLACEHOLDER.sub(lambda m: str(placeholders.get(m[1], m[0])), found)

    kind = step.get("type")
    if kind == "create_entry":
        if flow == "repair":
            return {"status": "done", "title": "Fixed."}
        entry = step.get("result")
        return {"status": "done", "title": f"{step.get('title') or 'It'} is connected.",
                "entry_id": entry.get("entry_id") if isinstance(entry, dict) else None}
    if kind == "abort":
        reason = step.get("reason") or ""
        return {"status": "done" if _SUCCESS.search(reason) else "stopped",
                "title": text(f"abort.{reason}") or reason.replace("_", " ").capitalize()}

    shown: dict[str, Any] = {
        "title": text(f"step.{step_id}.title"),
        "description": text(f"step.{step_id}.description"),
    }
    if kind == "menu":
        options = step.get("menu_options") or []
        names = options if isinstance(options, dict) else {
            o: text(f"step.{step_id}.menu_options.{o}") or o.replace("_", " ").capitalize() for o in options}
        return {**shown, "status": "menu", "options": [{"value": k, "label": v} for k, v in names.items()]}
    if kind in ("progress", "progress_done"):
        waiting = text(f"progress.{step.get('progress_action')}")
        return {**shown, "status": "wait", "description": waiting or shown["description"] or "Waiting for the device."}
    if kind == "form":
        fields = [_field(f, text, step_id) for f in step.get("data_schema") or [] if f.get("type") != "constant"]
        if None not in fields:
            errors = step.get("errors") or {}
            for field in fields:
                if code := errors.get(field["name"]):
                    field["error"] = text(f"error.{code}") or str(code).replace("_", " ")
            base = errors.get("base")
            return {**shown, "status": "form", "fields": fields,
                    "error": base and (text(f"error.{base}") or str(base).replace("_", " ").capitalize())}
    # A sign-in on another website, or a field such as a map
    page = "repairs" if flow == "repair" else "integrations"
    return {"status": "elsewhere", "title": "Home Assistant has to do this one itself",
            "link": f"https://my.home-assistant.io/redirect/{page}/"}


def _options(options: Any) -> list[dict]:
    pairs = options.items() if isinstance(options, dict) else options or []
    found = []
    for o in pairs:
        if isinstance(o, dict):
            found.append({"value": o["value"], "label": str(o.get("label") or o["value"])})
        elif isinstance(o, (list, tuple)):
            found.append({"value": o[0], "label": str(o[1])})
        else:
            found.append({"value": o, "label": str(o)})
    return found


def _field(raw: dict, text, step_id: str) -> Optional[dict]:
    """A form field, or None if the card has no such input."""
    name, kind, options = raw["name"], _PLAIN.get(raw.get("type", "")), _options(raw.get("options"))
    limits = raw
    if selector := raw.get("selector"):
        [(kind_name, limits)] = selector.items()
        limits = limits or {}
        kind = {"text": "text", "number": "number", "boolean": "boolean", "select": "select"}.get(kind_name)
        if limits.get("multiple") and kind == "text":
            return None
        if kind == "select":
            options, kind = _options(limits.get("options")), "multi" if limits.get("multiple") else "select"
            if limits.get("custom_value"):
                return None
        if kind == "text" and limits.get("type") == "password":
            kind = "password"
    if kind is None:
        return None
    if kind == "text" and _SECRET.search(name):
        kind = "password"
    value = (raw.get("description") or {}).get("suggested_value", raw.get("default"))
    return {
        "name": name,
        "label": text(f"step.{step_id}.data.{name}") or name.replace("_", " ").capitalize(),
        "help": text(f"step.{step_id}.data_description.{name}"),
        "type": kind,
        "required": bool(raw.get("required")),
        "options": options,
        "min": limits.get("min", limits.get("valueMin")),
        "max": limits.get("max", limits.get("valueMax")),
        "whole": raw.get("type") == "integer",
        # Never send a saved password back to the browser
        "value": None if kind == "password" else value,
    }
