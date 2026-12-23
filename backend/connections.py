"""Works out from Home Assistant's registries which integrations and devices are not connected."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Optional

from .logs import NOTE
from .redact import redact

MAX_INTEGRATIONS = 40
MAX_DEVICES = 30
MAX_ENTITIES = 5
MAX_REPAIRS = 20

# Home Assistant's config entry states, spelled out so the model doesn't have to guess
STATES = {
    "loaded": "running",
    "setup_error": "failed to start, and Home Assistant won't try again by itself",
    "setup_retry": "can't connect; Home Assistant keeps trying",
    "migration_error": "its settings could not be converted to this version of Home Assistant",
    "setup_in_progress": "starting",
    "unload_in_progress": "stopping",
    "not_loaded": "not running",
    "failed_unload": "stuck: only a restart of Home Assistant helps",
}
# How a waiting setup started, when it was not the user
_NEEDS_SIGN_IN = "reauth"
_NOT_DISCOVERED = {"reauth", "reconfigure", "user", "import", "ignore"}


def is_broken(entry: dict) -> bool:
    """Whether an integration that should be running isn't."""
    return not entry.get("disabled_by") and entry.get("source") != "ignore" and entry["state"] != "loaded"


def _text(value: Any) -> Optional[str]:
    return redact(str(value))[:300] if value else None


def _filled(**fields) -> dict:
    return {k: v for k, v in fields.items() if v not in (None, [], "", 0)}


def _device_name(device: dict) -> Optional[str]:
    return _text(device.get("name_by_user") or device.get("name"))


def _offline_devices(raw: dict, states: dict[str, dict], areas: dict[str, str]) -> dict[Optional[str], list[dict]]:
    """By integration entry: devices of which every entity is unavailable, then loose entities."""
    devices = {d["id"]: d for d in raw.get("devices") or []}
    members: dict[tuple, list[dict]] = defaultdict(list)
    for entity in raw.get("entities") or []:
        if not entity.get("disabled_by") and entity["entity_id"] in states and entity.get("config_entry_id"):
            members[entity["config_entry_id"], entity.get("device_id")].append(states[entity["entity_id"]])

    found: dict[Optional[str], list[dict]] = defaultdict(list)
    for (entry_id, device_id), entities in members.items():
        gone = [e for e in entities if e["state"] == "unavailable"]
        if not gone or device_id and len(gone) < len(entities):
            continue  # a device that still reports something is connected
        device = devices.get(device_id) or {}
        hub = devices.get(device.get("via_device_id")) or {}
        found[entry_id].append(_filled(
            device=_device_name(device),
            area=next((areas[e["entity_id"]] for e in gone if areas.get(e["entity_id"])), None),
            connected_through=_device_name(hub),
            entities=[e["entity_id"] for e in gone[:MAX_ENTITIES]],
            more_entities=max(0, len(gone) - MAX_ENTITIES),
            since=max((e.get("last_changed") or "" for e in gone), default=None),
            # Home Assistant only remembers it; the integration no longer reports it
            no_longer_provided=all((e.get("attributes") or {}).get("restored") for e in gone) or None,
        ))
    return found


def summarize(raw: dict, entities: list[dict], query: str = "", apps: Optional[list[dict]] = None) -> dict:
    """What is broken, or with a query everything about the integrations that match it."""
    states = {e["entity_id"]: e for e in entities}
    offline = _offline_devices(raw, states, {e["entity_id"]: e.get("area_name") for e in entities})
    waiting = raw.get("flows") or []
    sign_in = {f["context"].get("entry_id") for f in waiting if f["context"].get("source") == _NEEDS_SIGN_IN}
    device_names: dict[str, list[str]] = defaultdict(list)
    for device in raw.get("devices") or []:
        for entry_id in device.get("config_entries") or []:
            device_names[entry_id].append(_device_name(device) or "")

    words = query.lower().replace("_", " ").split()

    def matches(*texts) -> bool:
        text = " ".join(str(t) for t in texts if t).lower().replace("_", " ")
        return all(w in text for w in words)

    entries = [e for e in raw["entries"] if e.get("source") != "ignore"]
    if words:
        chosen = [e for e in entries if matches(e["domain"], e.get("title"), *device_names[e["entry_id"]])]
    else:
        chosen = [e for e in entries if is_broken(e) or e["entry_id"] in sign_in or offline.get(e["entry_id"])]
    chosen.sort(key=lambda e: (not is_broken(e), e["domain"]))

    budget = MAX_DEVICES
    integrations = []
    for e in chosen[:MAX_INTEGRATIONS]:
        gone = offline.get(e["entry_id"], [])
        integrations.append(_filled(
            entry_id=e["entry_id"],
            integration=e["domain"],
            title=_text(e.get("title")),
            state="turned off by the user" if e.get("disabled_by") else STATES.get(e["state"], e["state"]),
            reason=_text(e.get("reason")),
            can_be_reconfigured=e.get("supports_reconfigure") or None,
            needs_sign_in=e["entry_id"] in sign_in or None,
            devices=len(device_names[e["entry_id"]]),
            offline=gone[:budget],
            more_offline=max(0, len(gone) - budget),
        ))
        budget = max(0, budget - len(gone))

    discovered = [
        _filled(
            flow_id=f["flow_id"],
            integration=f["handler"],
            name=_text((f["context"].get("title_placeholders") or {}).get("name")),
            found_by=f["context"].get("source"),
        )
        for f in waiting if f["context"].get("source") not in _NOT_DISCOVERED
    ]
    issues = [i for i in ((raw.get("issues") or {}).get("issues") or []) if not i.get("ignored")]
    repairs = [
        _filled(
            integration=i["domain"],
            issue_id=i["issue_id"] if i.get("is_fixable") else None,
            problem=i.get("translation_key") or i["issue_id"],
            details=_text(i.get("translation_placeholders")),
            severity=i.get("severity"),
            learn_more=_text(i.get("learn_more_url")),
        )
        for i in issues
    ]
    if words:
        discovered = [d for d in discovered if matches(*d.values())]
        repairs = [r for r in repairs if matches(*r.values())]
        apps = apps and [a for a in apps if matches(a["slug"], a["name"])]
    return {
        "note": NOTE,
        "integrations_set_up": len(entries),
        "matching" if words else "with_problems": integrations,
        "more_not_shown": max(0, len(chosen) - MAX_INTEGRATIONS),
        "discovered_but_not_set_up": discovered[:MAX_DEVICES],
        "repairs": repairs[:MAX_REPAIRS],
        # Everything installed next to Home Assistant, since a hub's server is often one of them
        **({} if apps is None else {"apps": [_filled(**{**a, "name": _text(a["name"])}) for a in apps]}),
    }
