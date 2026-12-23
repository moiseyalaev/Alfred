"""Repairs of connections: which there are, what the user is asked, and how they turned out.

Every repair is held until the user says yes, like a lock in `devices.py`, and runs without the
model in between. None of them deletes anything or changes a setting other than on or off.
"""
from __future__ import annotations

import httpx

from . import bridge_client as bridge
from . import connections
from .redact import redact

# This app's own slug ends like this wherever it was installed from
_OWN_SLUG = "automation_assistant"

TOOL = {
    "name": "repair_connection",
    "description": (
        "Repair a connection, after check_connections and read_logs showed what is wrong. "
        "reload_integration: disconnect one integration and connect it again. enable_integration: "
        "turn on one that is turned off. restart_app: restart an app (add-on), also when it is "
        "stopped. restart_home_assistant: only when an integration is stuck or several fail for no "
        "outside reason, as everything stops for a minute or two. pair_zigbee: let new Zigbee devices "
        "join for two minutes, only with the ZHA integration. It never happens right away: the "
        "user sees a Confirm button first. It can't fix a wrong password, an empty battery or a "
        "device without power."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": ["reload_integration", "enable_integration", "restart_app", "restart_home_assistant", "pair_zigbee"],
            },
            "target": {
                "type": "string",
                "description": "The entry_id of the integration or the slug of the app, from check_connections. "
                               "Leave out for restart_home_assistant and pair_zigbee.",
            },
        },
        "required": ["action"],
    },
}


async def prepare(inp: dict) -> dict:
    """The call to hold for the user's yes, or ValueError with what is wrong with it."""
    action, target = inp.get("action"), inp.get("target") or ""
    if action == "restart_home_assistant":
        text, target = "Restart Home Assistant. Automations and devices stop for a minute or two", ""
    elif action == "pair_zigbee":
        if not any(e["domain"] == "zha" and e["state"] == "loaded" for e in (await bridge.get_connections())["entries"]):
            raise ValueError("ZHA isn't running here. With Zigbee2MQTT, pairing is started on its own page")
        text, target = "Let new Zigbee devices join for two minutes", ""
    elif action == "restart_app":
        app = next((a for a in await bridge.get_apps() or [] if a["slug"] == target), None)
        if app is None:
            raise ValueError(f"there is no app {target}. Use a slug from check_connections")
        if target.endswith(_OWN_SLUG):
            raise ValueError("that is this app itself. The user can restart it in Home Assistant under Settings > Apps")
        text = f"Restart the app {app['name']}. What depends on it drops out for a moment"
    elif action in ("reload_integration", "enable_integration"):
        entry = next((e for e in (await bridge.get_connections())["entries"] if e["entry_id"] == target), None)
        if entry is None:
            raise ValueError(f"there is no integration {target}. Use an entry_id from check_connections")
        name = f"{entry['title']} ({entry['domain']})"
        if action == "enable_integration":
            if not entry.get("disabled_by"):
                raise ValueError("that integration is already turned on")
            text = f"Turn on the integration {name}"
        elif entry.get("disabled_by"):
            raise ValueError("that integration is turned off. Use enable_integration")
        elif entry["state"] == "failed_unload":
            raise ValueError("that integration is stuck, so only restart_home_assistant helps")
        else:
            text = f"Reconnect the integration {name}. Its devices drop out for a moment"
    else:
        raise ValueError(f"there is no repair called {action}")
    return {"repair": action, "target": target, "text": text}


async def run(call: dict) -> tuple[bool, str]:
    """Do a held repair. Returns whether it worked and what to tell the user."""
    what = call["text"].split(". ")[0]
    try:
        result = await bridge.repair(call["repair"], call["target"])
    except httpx.TimeoutException:
        return False, f"{what}: no answer yet, so it may still be going on. Ask me to check again in a minute."
    except httpx.HTTPStatusError as e:
        return False, f"{what}: failed. {redact(e.response.text.strip())}"
    except httpx.HTTPError as e:
        return False, f"{what}: could not reach the Home Assistant bridge ({e})."
    state = result["state"]
    if state == "restarting":
        return True, "Home Assistant is restarting. Give it a minute or two, then ask me to check the connections again."
    if state == "pairing":
        return True, "New Zigbee devices can join for the next two minutes. Put yours in pairing mode now, close to the hub."
    if state in ("loaded", "started"):
        return True, f"{what}: done, it is running again."
    # Not Home Assistant's reason: a device can write it, and this reply stays in the chat the model gets
    return False, f"{what}: that didn't fix it ({connections.STATES.get(state, state)}). Ask me why, and I'll look at the log."
