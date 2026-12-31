"""What a device should report once it has done what it was told, and whether it did.

The bridge waits for it, and `devices._run` says so when it doesn't come. On its way counts too:
blinds and locks take a while, and say at once that they are moving.
"""
from __future__ import annotations

from typing import Any, Optional

# Some report late: a room of Hue lights more than a second after its lamps, a lock on a battery
# or a TV several seconds. bridge_client.call_service gives the bridge that much longer.
_SWITCH_SECONDS, _SLOW_SECONDS = 5, 10

_OFF = {"states": ["off"]}
_ON = {"states": ["on"]}
_OPEN = {"states": ["open", "opening"]}
_CLOSED = {"states": ["closed", "closing"]}
_NOT_RUNNING = ["off", "standby", "unavailable", "unknown"]  # many TVs can't be reached once they are off

_ON_OFF = dict.fromkeys(("light", "switch", "input_boolean", "fan", "siren", "humidifier", "automation"),
                        {"turn_on": _ON, "turn_off": _OFF})
_SLOW: dict[str, dict[str, dict]] = {
    "lock": {"lock": {"states": ["locked", "locking"]},
             "unlock": {"states": ["unlocked", "unlocking", "open", "opening"]},
             "open": {"states": ["open", "opening", "unlocked", "unlocking"]}},  # a latch falls shut again
    "cover": {"open_cover": _OPEN, "close_cover": _CLOSED},
    "valve": {"open_valve": _OPEN, "close_valve": _CLOSED},
    "climate": {"turn_on": {"not_states": _NOT_RUNNING}, "turn_off": _OFF},
    "media_player": {"turn_on": {"not_states": _NOT_RUNNING}, "turn_off": {"states": _NOT_RUNNING},
                     "media_play": {"states": ["playing", "buffering"]}, "media_pause": {"not_states": ["playing", "buffering"]}},
    "alarm_control_panel": {
        **{f"alarm_arm_{how}": {"states": [f"armed_{how}", "arming", "pending"]} for how in ("home", "away", "night", "vacation")},
        "alarm_disarm": {"states": ["disarmed"]}},
    "vacuum": {"start": {"states": ["cleaning"]}, "return_to_base": {"states": ["returning", "docked"]}},
    "lawn_mower": {"start_mowing": {"states": ["mowing"]}, "dock": {"states": ["returning", "docked"]}},
}


def _number(value: Any) -> Optional[float]:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def after(domain: str, service: str, data: dict) -> Optional[dict]:
    """What to wait for, as `ha.Expectation` in the bridge reads it. None if there is no telling."""
    if service == "set_temperature" and (degrees := _number(data.get("temperature"))) is not None:
        # A thermostat may round it to its own steps
        return {"attribute": "temperature", "value": degrees, "within": 1, "seconds": _SLOW_SECONDS}
    if domain == "climate" and service == "set_hvac_mode":
        return {"states": [data.get("hvac_mode")], "seconds": _SLOW_SECONDS}
    if found := _ON_OFF.get(domain, {}).get(service):
        percent = _number(data.get("brightness_pct")) if service == "turn_on" else None
        bright = {"attribute": "brightness", "value": percent * 2.55, "within": 3, "loose": True} if percent else {}
        return {**found, **bright, "seconds": _SWITCH_SECONDS}
    if found := _SLOW.get(domain, {}).get(service):
        return {**found, "seconds": _SLOW_SECONDS}
    return None


def what_is_wrong(expected: Optional[dict], entity: dict) -> Optional[str]:
    """What the device reports instead, or None if it followed or there is no telling."""
    if not expected:
        return None
    state = entity["state"]
    if state not in expected.get("states", [state]) or state in expected.get("not_states", []):
        return f"still reports {state.replace('_', ' ')}"
    # Not for brightness, which is loose: a group reports the average of its lamps
    if expected.get("attribute") and not expected.get("loose"):
        now = _number((entity.get("attributes") or {}).get(expected["attribute"]))
        if now is not None and abs(now - expected["value"]) > expected["within"]:
            return f"is still set to {now:g}°"
    return None
