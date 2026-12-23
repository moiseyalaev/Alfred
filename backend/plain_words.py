"""Automations in plain words, without Claude: what starts them, what they check, what they do.

Home Assistant accepts the same thing in several spellings and integrations add their own
triggers, so whatever isn't known here is named by its type instead of guessed at.
"""
from __future__ import annotations

import re
from typing import Any

from .redact import redact

MAX_LINES = 8

_ENTITY_ID = re.compile(r"\b([a-z_]+)\.([a-z0-9_]+)\b")
_DAYS = {"mon": "Monday", "tue": "Tuesday", "wed": "Wednesday", "thu": "Thursday", "fri": "Friday",
         "sat": "Saturday", "sun": "Sunday"}
_WEEKDAYS, _WEEKEND = {"mon", "tue", "wed", "thu", "fri"}, {"sat", "sun"}

# "on" and "off" mean something else for each kind of sensor
_STATES = {
    "motion": ("sees movement", "stops seeing movement"),
    "occupancy": ("sees someone", "sees nobody"),
    "presence": ("sees someone", "sees nobody"),
    "door": ("opens", "closes"),
    "garage_door": ("opens", "closes"),
    "window": ("opens", "closes"),
    "opening": ("opens", "closes"),
    "moisture": ("gets wet", "is dry"),
    "smoke": ("detects smoke", "stops detecting smoke"),
    "vibration": ("vibrates", "stops vibrating"),
}
_SERVICES = {
    "turn_on": "Turn on", "turn_off": "Turn off", "toggle": "Switch", "open_cover": "Open", "close_cover": "Close",
    "open_valve": "Open", "close_valve": "Close", "lock": "Lock", "unlock": "Unlock", "press": "Press",
    "media_play": "Play", "media_pause": "Pause", "media_stop": "Stop", "start": "Start", "return_to_base": "Send back",
}


def as_list(value: Any) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]


def triggers(config: dict) -> list:
    return as_list(config.get("triggers", config.get("trigger")))


def conditions(config: dict) -> list:
    return as_list(config.get("conditions", config.get("condition")))


def actions(config: dict) -> list:
    return as_list(config.get("actions", config.get("action", config.get("sequence"))))


def _state_name(value: Any) -> str:
    # YAML reads an unquoted `on` as true
    return {True: "on", False: "off"}[value] if isinstance(value, bool) else str(value)


def _upper(text: str) -> str:
    return text[:1].upper() + text[1:]


def _join(parts: list[str], word: str = "and") -> str:
    parts = list(dict.fromkeys(parts))
    if len(parts) > 4:
        parts = [*parts[:3], f"{len(parts) - 3} more"]
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} {word} {parts[-1]}" if parts else ""


_SECRET_WORDS = {"code", "codes", "pin", "pins", "password", "passwords", "passcode", "passphrase", "secret", "token", "key", "keypad"}


def _is_template(value: Any) -> bool:
    return isinstance(value, str) and ("{{" in value or "{%" in value)


def _value(value: Any) -> str:
    return "something calculated" if _is_template(value) else str(value)


def _words(name: str) -> str:
    if _is_template(name):
        return "something calculated"
    # Before the dots go, or an address is no longer recognized as one
    return redact(name).replace("_", " ").replace(".", " ")


def _duration(value: Any) -> str:
    """`00:05:00`, 300 or {minutes: 5} as "5 minutes"."""
    if isinstance(value, dict):
        parts = [(value.get(unit), unit) for unit in ("days", "hours", "minutes", "seconds")]
    elif isinstance(value, (int, float)) or isinstance(value, str) and value.isdigit():
        seconds = int(value)
        parts = [(seconds // 3600, "hours"), (seconds % 3600 // 60, "minutes"), (seconds % 60, "seconds")]
    elif isinstance(value, str) and re.fullmatch(r"\d+:\d+(:\d+)?", value):
        numbers = [*map(int, value.split(":")), 0][:3]
        parts = list(zip(numbers, ("hours", "minutes", "seconds"), strict=True))
    else:
        return "a calculated time"
    if any(isinstance(n, str) and not n.isdigit() for n, _ in parts):
        return "a calculated time"
    said = [f"{int(n)} {unit[:-1] if int(n) == 1 else unit}" for n, unit in parts if n and int(n)]
    return _join(said) or "0 seconds"


def _clock(value: Any) -> str:
    """HA reads an unquoted 07:00:00 in YAML as seconds in some spellings."""
    if _is_template(value):
        return "a calculated time"
    if isinstance(value, int):
        value = f"{value // 3600:02}:{value % 3600 // 60:02}"
    return re.sub(r"^(\d+:\d+):00$", r"\1", str(value))


class Describer:
    """`names`: what people call an entity, a device or an area, by its id. `classes`: device classes."""

    def __init__(self, names: dict[str, str], classes: dict[str, str]):
        self._names, self._classes = names, classes

    def describe(self, config: dict) -> dict[str, list[str]]:
        """Lines for `when` (any of them), `only_if` (all of them) and `then` (in order)."""
        if blueprint := config.get("use_blueprint"):
            path = str(blueprint.get("path", "")).rsplit("/", 1)[-1].removesuffix(".yaml")
            return {"when": [f"As the blueprint “{_words(path)}” says"], "only_if": [], "then": []}
        parts = {
            "when": [self._trigger(t) for t in triggers(config)],
            "only_if": [self._condition(c) for c in conditions(config)],
            "then": self._actions(actions(config)),
        }
        return {part: [_upper(line) for line in self._shorten(lines)] for part, lines in parts.items()}

    @staticmethod
    def _shorten(lines: list[str]) -> list[str]:
        return lines if len(lines) <= MAX_LINES else [*lines[:MAX_LINES], f"and {len(lines) - MAX_LINES} more"]

    # ── Names ──────────────────────────────────────────────────────────────

    def name(self, some_id: Any) -> str:
        text = str(some_id)
        if known := self._names.get(text):
            return known
        if "{{" in text or "{%" in text:
            return "something calculated"
        if match := _ENTITY_ID.fullmatch(text):
            return f"“{_words(match[2])}”"
        return "a device that is gone" if re.fullmatch(r"[0-9a-f]{32}", text) else _words(text)

    def _who(self, ids: Any, word: str = "or") -> str:
        ids = [part.strip() for i in as_list(ids) for part in str(i).split(",")]
        return _join([self.name(i) for i in ids], word) or "something"

    def _is_secret(self, step: dict) -> bool:
        """Whether the value of what this looks at, such as a keypad's code, must not be shown."""
        text = " ".join(f"{i} {self._names.get(str(i), '')}" for i in [*as_list(step.get("entity_id")), step.get("attribute")])
        return bool(set(re.findall(r"[a-z]+", text.lower())) & _SECRET_WORDS)

    def _target(self, step: dict) -> str:
        data = step.get("data") or step.get("service_data") or {}
        target = step.get("target") or {}
        if not isinstance(data, dict) or not isinstance(target, dict):
            return "something calculated"
        found = [self.name(part.strip()) if part != "all" else "everything"
                 for key in ("entity_id", "device_id", "area_id", "floor_id", "label_id")
                 for source in (step, data, target)
                 for i in as_list(source.get(key)) for part in str(i).split(",")]
        return _join(found)

    # ── Triggers ───────────────────────────────────────────────────────────

    def _trigger(self, trigger: Any) -> str:
        if not isinstance(trigger, dict):
            return "something else"
        if alias := trigger.get("alias"):
            return str(alias)
        if nested := trigger.get("triggers"):
            return _join([self._trigger(t) for t in as_list(nested)], "or")
        kind = str(trigger.get("trigger") or trigger.get("platform") or "")
        said = getattr(self, f"_on_{kind}", lambda _: None)(trigger) or self._other(kind, trigger)
        return f"{said} for {_duration(trigger['for'])}" if trigger.get("for") else said

    def _other(self, kind: str, step: dict) -> str:
        """Such as `light.turned_on` or whatever an integration adds."""
        what = _words(kind) or "something else"
        target = self._target(step)
        return f"{target}: {what}" if target else what

    def _on_state(self, t: dict) -> str:
        ids = [str(i) for i in as_list(t.get("entity_id"))]
        who = self._who(ids)
        if t.get("attribute"):
            return f"{who}: {_words(str(t['attribute']))} changes"
        to, was = t.get("to"), t.get("from")
        to = _state_name(to) if isinstance(to, bool) else to
        classes = {self._classes.get(i) for i in ids}
        said = _STATES.get(classes.pop()) if len(classes) == 1 else None
        if said and to in ("on", "off"):
            return f"{who} {said[to == 'off']}"
        if self._is_secret(t) and not (to is None and was is None):
            return f"{who} becomes a certain value"
        if to is not None:
            return f"{who} turns {to}" if to in ("on", "off") else f"{who} becomes {self._state(to)}"
        return f"{who} is no longer {self._state(was)}" if was is not None else f"{who} changes"

    @staticmethod
    def _state(value: Any) -> str:
        return _join([_words(_state_name(v)) for v in as_list(value)], "or")

    def _on_numeric_state(self, t: dict) -> str:
        return f"{self._who(t.get('entity_id'))} goes {self._limits(t)}"

    def _limits(self, step: dict) -> str:
        def limit(value: Any) -> str:
            return self.name(value) if isinstance(value, str) and _ENTITY_ID.fullmatch(value) else _value(value)
        if self._is_secret(step):
            return "past a certain value"
        above, below = step.get("above"), step.get("below")
        if above is not None and below is not None:
            return f"between {limit(above)} and {limit(below)}"
        return f"above {limit(above)}" if above is not None else f"below {limit(below)}"

    def _on_time(self, t: dict) -> str:
        times = [i.get("entity_id") if isinstance(i, dict) else i for i in as_list(t.get("at"))]
        said = [self.name(i) if isinstance(i, str) and _ENTITY_ID.fullmatch(i) else _clock(i) for i in times]
        return f"it is {_join(said, 'or')}{self._on_days(t)}"

    @staticmethod
    def _on_days(step: dict) -> str:
        days = [d for d in as_list(step.get("weekday")) if d in _DAYS]
        if not days:
            return ""
        if set(days) == _WEEKDAYS:
            return " on a weekday"
        if set(days) == _WEEKEND:
            return " at the weekend"
        return f" on {_join([_DAYS[d] for d in days], 'or') if len(days) <= 4 else 'some days'}"

    def _on_time_pattern(self, t: dict) -> str:
        for unit in ("seconds", "minutes", "hours"):
            if (every := str(t.get(unit, ""))).startswith("/"):
                return f"every {every[1:]} {unit}"
        return "at a fixed rhythm"

    def _on_sun(self, t: dict) -> str:
        offset = str(t.get("offset") or "")
        when = "before " if offset.startswith("-") else "after "
        return f"{_duration(offset.lstrip('+-'))} {when}{t.get('event')}" if offset.strip("0:") else f"at {t.get('event')}"

    def _on_zone(self, t: dict) -> str:
        return f"{self._who(t.get('entity_id'))} {'leaves' if t.get('event') == 'leave' else 'arrives at'} {self.name(t.get('zone'))}"

    def _on_homeassistant(self, t: dict) -> str:
        return f"Home Assistant {'stops' if t.get('event') == 'shutdown' else 'starts'}"

    def _on_event(self, t: dict) -> str:
        return f"the event “{_words(self._state(t.get('event_type')))}” happens"

    def _on_template(self, _: dict) -> str:
        return "a calculation comes true"

    def _on_webhook(self, _: dict) -> str:
        return "another service calls it"

    def _on_mqtt(self, t: dict) -> str:
        return f"a message arrives on {t.get('topic')}"

    def _on_tag(self, _: dict) -> str:
        return "a tag is scanned"

    def _on_calendar(self, t: dict) -> str:
        return f"an event {'ends' if t.get('event') == 'end' else 'starts'} in {self._who(t.get('entity_id'))}"

    def _on_conversation(self, t: dict) -> str:
        return f"someone says “{_join([str(c) for c in as_list(t.get('command'))], 'or')}”"

    def _on_device(self, t: dict) -> str:
        what = " ".join(_words(str(t[k])) for k in ("type", "subtype") if t.get(k))
        return f"{self.name(t.get('device_id'))}: {what or 'something happens'}"

    # ── Conditions ─────────────────────────────────────────────────────────

    def _condition(self, condition: Any) -> str:
        if isinstance(condition, str):
            return "a calculation is true"
        if not isinstance(condition, dict):
            return "something else"
        if alias := condition.get("alias"):
            return str(alias)
        for kind in ("and", "or", "not"):
            if kind in condition or condition.get("condition") == kind:
                inside = [self._condition(c) for c in as_list(condition.get(kind, condition.get("conditions")))]
                return f"not: {_join(inside, 'or')}" if kind == "not" else _join(inside, kind)
        kind = str(condition.get("condition") or "")
        return getattr(self, f"_if_{kind}", lambda _: None)(condition) or self._other(kind, condition)

    def _if_state(self, c: dict) -> str:
        lasting = f" for {_duration(c['for'])}" if c.get("for") else ""
        what = f"{_words(str(c['attribute']))} of " if c.get("attribute") else ""
        state = "a certain value" if self._is_secret(c) else self._state(c.get("state"))
        return f"{what}{self._who(c.get('entity_id'), 'or' if c.get('match') == 'any' else 'and')} is {state}{lasting}"

    def _if_numeric_state(self, c: dict) -> str:
        return f"{self._who(c.get('entity_id'), 'and')} is {self._limits(c)}"

    def _if_time(self, c: dict) -> str:
        after, before = c.get("after"), c.get("before")
        said = (f"it is between {_clock(after)} and {_clock(before)}" if after and before
                else f"it is after {_clock(after)}" if after else f"it is before {_clock(before)}" if before else "")
        days = self._on_days(c)
        if said or not days:
            return f"{said}{days}" or "a certain time"
        return f"it is {'the weekend' if 'weekend' in days else days.removeprefix(' on ')}"

    def _if_sun(self, c: dict) -> str:
        return " and ".join(f"it is {word} {c[word]}" for word in ("after", "before") if c.get(word))

    def _if_zone(self, c: dict) -> str:
        return f"{self._who(c.get('entity_id'), 'and')} is at {self._who(c.get('zone'))}"

    def _if_template(self, _: dict) -> str:
        return "a calculation is true"

    def _if_trigger(self, c: dict) -> str:
        return f"it was started by {self._state(c.get('id'))}"

    def _if_device(self, c: dict) -> str:
        return f"{self.name(c.get('device_id'))}: {_words(str(c.get('type', '')))}"

    # ── Actions ────────────────────────────────────────────────────────────

    def _actions(self, steps: Any) -> list[str]:
        return [said for step in as_list(steps) if (said := self._action(step))]

    def _inside(self, steps: Any) -> str:
        said = self._actions(steps)
        return ", then ".join(s[:1].lower() + s[1:] for s in said[:3]) + (" and more" if len(said) > 3 else "") or "nothing"

    def _action(self, step: Any) -> str:
        if not isinstance(step, dict):
            return "a check: a calculation is true"
        if alias := step.get("alias"):
            return str(alias)
        if "variables" in step:
            return ""
        if call := step.get("action") or step.get("service"):
            return self._call(str(call), step)
        if "delay" in step:
            return f"wait {_duration(step['delay'])}"
        if "wait_template" in step:
            return "wait until a calculation is true"
        if "wait_for_trigger" in step:
            return f"wait until {_join([self._trigger(t) for t in as_list(step['wait_for_trigger'])], 'or')}"
        if "choose" in step:
            options = [f"if {_join([self._condition(c) for c in as_list(o.get('conditions'))])}: {self._inside(o.get('sequence'))}"
                       for o in as_list(step["choose"]) if isinstance(o, dict)]
            return "; ".join(options[:3]) + ("; and more" if len(options) > 3 else "")
        if "if" in step:
            otherwise = f"; otherwise {self._inside(step['else'])}" if step.get("else") else ""
            return f"if {_join([self._condition(c) for c in as_list(step['if'])])}: {self._inside(step.get('then'))}{otherwise}"
        if "repeat" in step:
            return f"repeat: {self._inside((step['repeat'] or {}).get('sequence'))}"
        if "parallel" in step or "sequence" in step:
            return self._inside(step.get("parallel", step.get("sequence")))
        if "scene" in step:
            return f"turn on the scene {self.name(step['scene'])}"
        if "event" in step:
            return f"send the event “{_words(str(step['event']))}”"
        if "stop" in step:
            return "stop"
        if "condition" in step or {"and", "or", "not"} & step.keys():
            return f"go on only if {self._condition(step)}"
        if "device_id" in step:
            return f"{_words(str(step.get('type', 'use')))} {self.name(step['device_id'])}"
        return "something else"

    def _call(self, call: str, step: dict) -> str:
        if _is_template(call):
            return "do something calculated"
        domain, _, service = call.partition(".")
        data = step.get("data") or step.get("service_data") or {}
        data = data if isinstance(data, dict) else {}
        target = self._target(step)
        if domain == "notify" or service == "send_message":
            return f"send a message to {target or _words(service)}"
        if domain == "script" and service not in ("turn_on", "turn_off", "toggle"):
            return f"run {self.name(call)}"
        if domain == "script" and service == "turn_on" and target:
            return f"run {target}"
        if domain == "scene" and service == "turn_on" and target:
            return f"turn on the scene {target}"
        if service == "set_temperature" and target:
            degrees = data.get("temperature")
            return f"set {target} to a calculated temperature" if _is_template(degrees) else f"set {target} to {degrees}°"
        said = f"{_SERVICES.get(service, _words(service))} {target}".strip() if target else f"{_words(domain)}: {_words(service)}"
        if (level := data.get("brightness_pct")) is not None:
            said += " at a calculated level" if _is_template(level) else f" at {level}%"
        return said
