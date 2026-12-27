"""Turn Home Assistant's debugging data into something an LLM can reason about.

HA records a trace for each run of an automation or script: what triggered it,
which conditions passed, which actions ran and what failed. Raw traces are large
and repetitive, so Claude gets the outcome and the steps of each run instead.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

from .redact import is_secret, redact

MAX_STEPS = 40
MAX_RESULT_CHARS = 240
MAX_ACTIVITY = 60
MAX_CALLS = 40

# HA's script_execution values, spelled out so the model doesn't have to guess.
OUTCOMES = {
    "finished": "ran to the end",
    "failed_conditions": "triggered, but its conditions were not met, so no action ran",
    "failed_single": "triggered, but skipped because the previous run was still going (mode: single)",
    "failed_max_runs": "triggered, but skipped because the maximum number of parallel runs was reached",
    "cancelled": "stopped before the end, e.g. restarted by a new trigger, turned off or reloaded",
    "aborted": "stopped early by a condition, a stop action or a wait timeout",
    "error": "stopped by an error",
    "disallowed_recursion_detected": "stopped because it was calling itself",
    "not_triggered": "a trigger looked at a change and decided not to fire",
}

_ENTITY_KEYS = {"entity_id", "entity_ids", "entities"}
_ENTITY_ID = re.compile(r"\b[a-z_]+\.[a-z0-9_]+\b")
_TEMPLATE_REF = re.compile(
    r"\b(?:(?:states|is_state|state_attr|is_state_attr|has_value)\(\s*['\"]|states\.)([a-z_]+\.[a-z0-9_]+)"
)
_REGISTRY_ID = re.compile(r"^[0-9a-f]{32}$")


def local_time(value: str) -> str:
    """Seconds matter when debugging, and so does the offset: a container may run in UTC."""
    return datetime.fromisoformat(value).astimezone().strftime("%a %b %d %H:%M:%S %z")


def _short(value: Any) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    return text if len(text) <= MAX_RESULT_CHARS else text[:MAX_RESULT_CHARS] + "…"


def _state_of(state: Optional[dict]) -> Optional[str]:
    return state.get("state") if isinstance(state, dict) else None


def _trigger(elements: list[dict]) -> Optional[dict]:
    for path_elements in elements:
        trigger = (path_elements.get("changed_variables") or {}).get("trigger")
        if not trigger:
            continue
        out = {"description": trigger.get("description")}
        if trigger.get("entity_id"):
            out["entity_id"] = trigger["entity_id"]
            out["change"] = f"{_state_of(trigger.get('from_state'))} → {_state_of(trigger.get('to_state'))}"
        return out
    return None


def _without_id(config: Optional[dict]) -> dict:
    return {k: v for k, v in (config or {}).items() if k != "id"}


def summarize_trace(trace: dict, current_config: dict) -> dict:
    start = trace["timestamp"]["start"]
    finish = trace["timestamp"].get("finish")
    elements = sorted(
        (el for group in (trace.get("trace") or {}).values() for el in group),
        key=lambda el: el["timestamp"],
    )
    steps = []
    for el in elements:
        if el["path"].startswith("trigger"):
            continue
        step = {"path": el["path"]}
        if el.get("result") is not None:
            step["result"] = _short(el["result"])
        if el.get("error"):
            step["error"] = _short(el["error"])
        steps.append(step)

    execution = trace.get("script_execution")
    out: dict[str, Any] = {
        "started": local_time(start),
        "outcome": OUTCOMES.get(execution, execution) if execution else trace.get("state"),
        "trigger": _trigger(elements) or trace.get("trigger"),
        "steps": steps[:MAX_STEPS],
    }
    if finish:
        seconds = datetime.fromisoformat(finish) - datetime.fromisoformat(start)
        out["duration_s"] = round(seconds.total_seconds(), 1)
    if len(steps) > MAX_STEPS:
        out["steps_omitted"] = len(steps) - MAX_STEPS
    if trace.get("error"):
        out["error"] = _short(trace["error"])
    # For blueprints the trace's config is the expanded one; the inputs match what is saved.
    ran_with = trace.get("blueprint_inputs") or trace.get("config")
    if ran_with and _without_id(ran_with) != _without_id(current_config):
        out["ran_on_a_different_version"] = True
    return out


def find_references(config: Any, known_ids: set[str]) -> tuple[set[str], set[str]]:
    """Return (entity ids, opaque registry ids) that a config mentions.

    Values under entity keys and in template functions count even if HA doesn't know
    them, because a wrong id is a common cause. Anywhere else, "light.turn_on" looks
    like an entity id too, so only known ids count.
    """
    entities: set[str] = set()
    opaque: set[str] = set()

    def walk(node: Any, key: str = "") -> None:
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for item in node:
                walk(item, key)
        elif isinstance(node, str):
            if key in _ENTITY_KEYS | {"device_id"} and _REGISTRY_ID.match(node):
                opaque.add(node)
                return
            if key in _ENTITY_KEYS:
                ids = (part.strip() for part in node.split(","))
                entities.update(i for i in ids if _ENTITY_ID.fullmatch(i))
            entities.update(_TEMPLATE_REF.findall(node))
            entities.update(m for m in _ENTITY_ID.findall(node) if m in known_ids)

    walk(config)
    return entities, opaque


def _status(kind: str, entry_id: str, entities: list[dict]) -> dict:
    for e in entities:
        attrs = e.get("attributes") or {}
        if kind == "automation":
            match = e["entity_id"].startswith("automation.") and attrs.get("id") == entry_id
        else:
            match = e["entity_id"] == f"script.{entry_id}"
        if not match:
            continue
        out = {"entity_id": e["entity_id"], "state": e["state"]}
        if kind == "automation":
            out["meaning"] = {
                "on": "enabled",
                "off": "DISABLED: it will not run until it is turned on",
                "unavailable": "BROKEN: Home Assistant could not load it, usually because its YAML is invalid",
            }.get(e["state"], e["state"])
        last = attrs.get("last_triggered")
        out["last_ran"] = local_time(last) if last else "never"
        return out
    if kind == "script":  # a renamed script no longer shares its config id
        return {"state": "unknown: the script may have been renamed"}
    return {"state": "NOT LOADED: Home Assistant has no automation with this id"}


def build_report(
    kind: str,
    entry_id: str,
    config: dict,
    entities: list[dict],
    resolved: dict[str, Any],
    traces: Optional[list[dict]],
) -> dict:
    """Everything needed to start diagnosing one entry. `traces` is None if unreadable."""
    by_id = {e["entity_id"]: e for e in entities}
    refs, _ = find_references(config, set(by_id))
    for item in resolved.values():
        if isinstance(item, dict) and item.get("entity_id"):
            refs.add(item["entity_id"])

    states = {}
    for ref in sorted(refs):
        entity = by_id.get(ref)
        if entity is None:
            states[ref] = "DOES NOT EXIST in Home Assistant"
        else:
            states[ref] = {"state": entity["state"]}
            if entity.get("last_changed"):
                states[ref]["since"] = local_time(entity["last_changed"])

    report: dict[str, Any] = {
        "now": datetime.now().astimezone().strftime("%a %b %d %H:%M:%S %z"),
        "status": _status(kind, entry_id, entities),
        "config": config,
        "referenced_entities": states,
    }
    if resolved:
        report["resolved_ids"] = resolved
    if traces is None:
        report["runs"] = "Could not read traces from Home Assistant. They need an admin token."
        return report

    newest_first = sorted(traces, key=lambda t: t["timestamp"]["start"], reverse=True)
    report["runs"] = [summarize_trace(t, config) for t in newest_first if not t.get("not_triggered")]
    near_misses = [summarize_trace(t, config) for t in newest_first if t.get("not_triggered")]
    if near_misses:
        report["changes_that_did_not_trigger"] = near_misses
    report["runs_note"] = (
        "Home Assistant keeps only the last few runs (5 by default). No run around the time of "
        "the problem means no trigger fired then, or the run is too old to still be stored."
    )
    return report


def _cause(entry: dict) -> str:
    name = entry.get("context_name") or entry.get("context_entity_id_name")
    source = entry.get("context_entity_id")
    if source and source != entry.get("entity_id"):
        cause = f"{name} ({source})" if name else source
        if entry.get("context_source"):
            cause += f", triggered by {entry['context_source']}"
        return cause
    if entry.get("context_user_id"):
        return "a person or app signed in to Home Assistant"
    if entry.get("context_service"):
        return f"action {entry.get('context_domain')}.{entry['context_service']}"
    return "not recorded: the device itself, a physical switch or another app"


def summarize_activity(entries: list[dict]) -> dict:
    """`entries` is HA's /api/logbook response, oldest first."""
    changes = [
        {
            "at": local_time(e["when"]),
            "entity_id": e.get("entity_id"),
            "change": e.get("state") or e.get("message"),
            "caused_by": _cause(e),
        }
        for e in entries
    ]
    omitted = max(0, len(changes) - MAX_ACTIVITY)
    return {"changes": changes[omitted:], "older_changes_omitted": omitted}


_INDIRECT = ("area_id", "device_id", "floor_id", "label_id")


def _containers(entity_id: str, entities: list[dict]) -> set[str]:
    """The entity and every group and scene that includes it, also inside another group."""
    found, new = set(), {entity_id}
    while new:
        found |= new
        new = {e["entity_id"] for e in entities
               if new & set(_listed((e.get("attributes") or {}).get("entity_id")))} - found
    return found


def _listed(value: Any) -> list[str]:
    values = value.split(",") if isinstance(value, str) else value if isinstance(value, list) else []
    return [v.strip() for v in values if isinstance(v, str)]


def _may_reach(call: dict, entity_id: str, names: set[str]) -> bool:
    data = call.get("service_data") or {}
    targets = _listed(data.get("entity_id"))
    if names & {*targets, *(data["entities"] if isinstance(data.get("entities"), dict) else ())}:
        return True
    return (call.get("domain") in (entity_id.split(".")[0], "homeassistant")
            and ("all" in targets or any(data.get(k) for k in _INDIRECT)))


def _without_secrets(value: Any, key: str = "") -> Any:
    if key and is_secret(key):
        return "[secret]"
    if isinstance(value, dict):
        return {k: _without_secrets(v, str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [_without_secrets(v) for v in value]
    return redact(value) if isinstance(value, str) else value


def summarize_action_calls(calls: list[dict], entities: list[dict], entity_id: str = "", action: str = "") -> dict:
    """`calls` is HA's action history, oldest first."""
    if entity_id:
        names = _containers(entity_id, entities)
        calls = [c for c in calls if _may_reach(c, entity_id, names)]
    if action:
        calls = [c for c in calls if action in (c.get("domain"), f"{c.get('domain')}.{c.get('service')}")]
    shown = [
        {
            "at": local_time(datetime.fromtimestamp(c["when"], timezone.utc).isoformat()),
            "action": f"{c.get('domain')}.{c.get('service')}",
            "data": _short(_without_secrets(c.get("service_data") or {})),
            "caused_by": redact(_cause(c)),
        }
        for c in calls[-MAX_CALLS:]
    ]
    return {"calls": shown, "older_calls_omitted": len(calls) - len(shown)}
