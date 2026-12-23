"""Play scenarios against one automation on Home Assistant's own engine.

Runs in its own virtual environment, started by backend/simulator.py. It is a pytest
file because the Home Assistant test harness is a pytest plugin: that gives each
scenario a fresh, empty Home Assistant, a clock that can be moved, and blocked network
access. Every service call is intercepted, so nothing here can reach a real device.

Reads the job from $SIM_INPUT and writes one result per scenario to $SIM_OUTPUT.
"""
import asyncio
import importlib
import json
import os
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import homeassistant.util.dt as dt_util
import pytest
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import ServiceRegistry, callback
from homeassistant.helpers import event as ha_event
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_fire_time_changed_exact

JOB = json.loads(Path(os.environ["SIM_INPUT"]).read_text())
OUTPUT = Path(os.environ["SIM_OUTPUT"])

# Home Assistant fires time triggers a random 0.05-0.5 s late, to spread the load. Near 0.5
# the times shown would round up to the next second, so always use the shortest.
ha_event.RANDOM_MICROSECOND_MAX = ha_event.RANDOM_MICROSECOND_MIN

START_EVENT = "simulator_start"
MAX_EVENTS = 200
MAX_CLOCK_STEPS = 5000


class CannotSimulate(Exception):
    """The automation uses something the simulator would get wrong."""


# ── Preparing the config ─────────────────────────────────────────────────────


def as_list(value):
    return value if isinstance(value, list) else [] if value is None else [value]


def device_state(node, module, on_name, off_name):
    """The on/off state a device trigger or condition stands for."""
    domain, kind = node.get("domain"), node.get("type")
    on, off = {on_name.lower()}, {off_name.lower()}
    if domain == "binary_sensor":
        mod = importlib.import_module(f"homeassistant.components.binary_sensor.{module}")
        on, off = set(getattr(mod, on_name)), set(getattr(mod, off_name))
    if kind in on:
        return "on"
    if kind in off:
        return "off"
    raise CannotSimulate(f"The device {module.split('_')[1]} '{domain}: {kind}' can't be simulated.")


def entity_for(node):
    ref = node.get("entity_id")
    entity_id = ref if ref and "." in ref else JOB["entity_ids"].get(ref)
    if not entity_id:
        raise CannotSimulate(f"Could not find which entity the device entry '{node.get('type')}' refers to.")
    return entity_id


def replace_device_nodes(node):
    """Turn device triggers, conditions and actions into the entity form they stand for.

    Device entries need the real device registry, which a simulated home doesn't have.
    """
    if isinstance(node, list):
        return [replace_device_nodes(item) for item in node]
    if not isinstance(node, dict):
        return node
    keep = {k: node[k] for k in ("for", "id", "enabled", "alias") if k in node}
    if "device_id" in node and "device" in (node.get("trigger"), node.get("platform")):
        state = device_state(node, "device_trigger", "TURNED_ON", "TURNED_OFF")
        other = "off" if state == "on" else "on"
        return {"trigger": "state", "entity_id": entity_for(node), "from": other, "to": state, **keep}
    if node.get("condition") == "device":
        state = device_state(node, "device_condition", "IS_ON", "IS_OFF")
        return {"condition": "state", "entity_id": entity_for(node), "state": state, **keep}
    if "device_id" in node and "type" in node and "domain" in node:
        if node["type"] not in ("turn_on", "turn_off", "toggle"):
            raise CannotSimulate(f"The device action '{node['domain']}: {node['type']}' can't be simulated.")
        keep.pop("for", None)
        return {"action": f"{node['domain']}.{node['type']}", "target": {"entity_id": entity_for(node)}, **keep}
    return {k: replace_device_nodes(v) for k, v in node.items()}


def prepare(config, kind):
    config = replace_device_nodes(config)
    if "use_blueprint" in config:
        raise CannotSimulate("Automations made from a blueprint can't be simulated.")
    if kind == "script":  # run the script once, at the start
        config = {
            **{k: v for k, v in config.items() if k in ("alias", "mode", "max", "variables")},
            "triggers": [{"trigger": "event", "event_type": START_EVENT}],
            "actions": config.get("sequence", []),
        }
    return {**config, "id": "simulated", "initial_state": True, "trace": {"stored_traces": 100}}


def triggers_of(config):
    return as_list(config.get("triggers", config.get("trigger")))


# ── Running one scenario ─────────────────────────────────────────────────────


class Run:
    def __init__(self, hass, freezer, scenario):
        self.hass, self.freezer, self.scenario = hass, freezer, scenario
        self.start = None
        self.events = []
        self.calls = []

    def seconds_at(self, moment):
        """Whole seconds since the start, rounded down.

        Home Assistant fires time triggers up to half a second late, on purpose and at
        random, so rounding to the nearest second would sometimes report one too many.
        """
        return int((moment - self.start).total_seconds())

    def log(self, kind, text, context=None):
        if len(self.events) < MAX_EVENTS:
            seconds = self.seconds_at(dt_util.utcnow()) if self.start else 0
            self.events.append({"at": seconds, "kind": kind, "text": text, "context": context})

    async def intercept(self, _registry, domain, service, service_data=None, blocking=False,
                        context=None, target=None, return_response=False):
        data = {**(service_data or {}), **(target or {})}
        entities = as_list(data.pop("entity_id", None))
        call = {"action": f"{domain}.{service}", "entity_ids": entities, "data": data}
        self.calls.append(call)
        details = "".join(f", {k}: {v}" for k, v in data.items())
        self.log("action", " ".join(filter(None, [call["action"], ", ".join(entities)])) + details,
                 context=context.id if context else None)
        for entity_id in entities:
            old = self.hass.states.get(entity_id)
            state = {"turn_on": "on", "turn_off": "off"}.get(service)
            if service == "toggle" and old:
                state = "off" if old.state == "on" else "on"
            if state and old and old.state in ("on", "off"):
                self.hass.states.async_set(entity_id, state, old.attributes, context=context)
        return {} if return_response else None

    async def settle(self):
        """Let everything that can run now run.

        async_block_till_done() would also wait for an automation sitting in a delay,
        which can't finish until the clock moves.
        """
        idle = 0
        while idle < 5:
            await asyncio.sleep(0)
            idle = 0 if self.hass.loop._ready else idle + 1

    async def advance(self, seconds):
        """Move the clock, stopping at every timer on the way so they fire in order."""
        target = dt_util.utcnow() + timedelta(seconds=seconds)
        loop = self.hass.loop
        for _ in range(MAX_CLOCK_STEPS):
            now = dt_util.utcnow()
            if now >= target:
                return
            due = [h.when() for h in loop._scheduled if not h.cancelled()]
            gap = max(min(due) - loop.time(), 0) + 0.01 if due else seconds
            step = min(timedelta(seconds=gap), target - now)
            self.freezer.tick(step)
            async_fire_time_changed_exact(self.hass, dt_util.utcnow())
            await self.settle()
        raise CannotSimulate("This automation sets too many timers to simulate.")

    async def play(self):
        hass, scenario = self.hass, self.scenario
        home = JOB["home"]
        await hass.config.async_update(**home)
        if scenario.get("start"):
            local = dt_util.parse_datetime(scenario["start"])
            if local is None:
                raise CannotSimulate(f"'{scenario['start']}' is not a date and time.")
            self.freezer.move_to(local.replace(tzinfo=local.tzinfo or dt_util.get_default_time_zone()))

        for entity_id, state in {**JOB["states"], **scenario.get("states", {})}.items():
            known = JOB["states"].get(entity_id, {})
            if not isinstance(state, dict):
                state = {"state": state, "attributes": known.get("attributes", {})}
            hass.states.async_set(entity_id, str(state["state"]), state.get("attributes"))

        config = prepare(JOB["config"], JOB["kind"])
        # The sun entity and triggers such as "light.turned_on" come from integrations.
        needed = {"sun"} | {
            str(t.get("trigger", t.get("platform"))).split(".")[0]
            for t in triggers_of(config) if isinstance(t, dict) and "." in str(t.get("trigger", t.get("platform")))
        }
        for domain in sorted(needed):
            await async_setup_component(hass, domain, {})
        await async_setup_component(hass, "automation", {"automation": [config]})
        await hass.async_block_till_done()

        automation = next(iter(hass.states.async_all("automation")), None)
        if automation is None or automation.state == "unavailable":
            raise CannotSimulate("Home Assistant rejected this configuration.")

        @callback
        def triggered(event):
            source = event.data.get("source") or ""
            self.log("triggered", "Script started" if JOB["kind"] == "script" else f"Triggered by {source}")
            # Some triggers run the first action before announcing themselves.
            run_id = event.context.id
            first = next((i for i, e in enumerate(self.events) if e.get("context") == run_id), None)
            if first is not None:
                self.events.insert(first, self.events.pop())

        hass.bus.async_listen("automation_triggered", triggered)
        self.start = dt_util.utcnow()

        with patch.object(ServiceRegistry, "async_call", lambda reg, *a, **k: self.intercept(reg, *a, **k)):
            if JOB["kind"] == "script":
                hass.bus.async_fire(START_EVENT)
                await self.settle()
            for step in scenario["steps"]:
                if step.get("wait_seconds"):
                    await self.advance(float(step["wait_seconds"]))
                for entity_id, state in (step.get("set") or {}).items():
                    old = hass.states.get(entity_id)
                    self.log("change", f"{entity_id} becomes {state}")
                    hass.states.async_set(entity_id, str(state), old.attributes if old else None)
                await self.settle()
            self.add_traces()
            # Still waiting on something? Say so rather than look finished.
            state = hass.states.get(automation.entity_id)
            if state.attributes.get("current"):
                self.log("note", "Still running when the scenario ended")

    def add_traces(self):
        """Runs that stopped early leave no other sign, so read them from the traces."""
        for bucket in self.hass.data.get("trace", {}).values():
            for trace in bucket.runs.values():
                info = trace.as_extended_dict()
                at = dt_util.parse_datetime(str(info["timestamp"]["start"]))
                seconds = self.seconds_at(at)
                result = info.get("script_execution")
                if result == "failed_conditions":
                    text = f"Triggered by {info.get('trigger')}, but a condition stopped it"
                    if failed := failed_conditions(info):
                        text += f" ({failed})"
                    self.events.append({"at": seconds, "kind": "stopped", "text": text})
                if info.get("error"):
                    self.events.append({"at": seconds, "kind": "error", "text": info["error"]})
        self.events.sort(key=lambda e: e["at"])


def failed_conditions(info):
    """Name the top-level conditions that came out false."""
    failed = []
    conditions = as_list(info["config"].get("conditions", info["config"].get("condition")))
    for path, steps in info["trace"].items():
        match = re.fullmatch(r"condition/(\d+)", path)
        if match and any((s.get("result") or {}).get("result") is False for s in steps):
            node = conditions[int(match[1])] if int(match[1]) < len(conditions) else None
            text = node.get("alias") or ", ".join(
                f"{k}: {v}" for k, v in node.items() if k not in ("enabled", "id")
            ) if isinstance(node, dict) else str(node)
            failed.append(text)
    return "; ".join(failed)


# ── Checking what happened ───────────────────────────────────────────────────


def compare(expected, calls):
    """Mismatches between the expected actions and the calls made, ignoring order.

    One call can reach several devices, so each device counts for itself: it makes no difference
    whether two lights are switched off together or one by one.
    """
    left = [{"action": c["action"], "entities": set(c["entity_ids"]), "expected": False} for c in calls]
    wanted = [(w["action"], e) for w in expected for e in as_list(w.get("entity_id")) or [None]]
    problems = []
    for action, entity in sorted(wanted, key=lambda w: w[1] is None):  # those that take any call come last
        hit = next((c for c in left if c["action"] == action
                    and (entity in c["entities"] if entity else not c["expected"])), None)
        if hit:
            hit["expected"] = True
            hit["entities"].discard(entity)
        else:
            problems.append(f"Expected {action} {entity or ''}".strip() + ", but it didn't happen")
    problems += [f"Didn't expect {c['action']} {', '.join(sorted(c['entities']))}".strip() + ", but it happened"
                 for c in left if not c["expected"]]
    return problems


@pytest.fixture(scope="session", autouse=True)
def mock_bluetooth_adapters():
    """Replace the harness's own, which breaks on newer Bluetooth libraries; none are used."""


@pytest.fixture
def expected_lingering_timers():
    return True  # a scenario may end while the automation is still waiting


@pytest.fixture
def expected_lingering_tasks():
    return True


@pytest.mark.parametrize("index", range(len(JOB["scenarios"])))
async def test_scenario(hass, freezer, caplog, index):
    scenario = JOB["scenarios"][index]
    run = Run(hass, freezer, scenario)
    result = {"name": scenario["name"], "ha_version": HA_VERSION, "error": None}
    try:
        try:
            await run.play()
        except CannotSimulate as exc:
            logged = [r.getMessage() for r in caplog.records
                      if r.levelname == "ERROR" and "automation" in r.name]
            result["error"] = logged[0] if logged and run.start is None else str(exc)
    except Exception as exc:  # report it for this scenario; the others still run
        result["error"] = f"{type(exc).__name__}: {exc}"
    result["events"] = [{k: e[k] for k in ("at", "kind", "text")} for e in run.events]
    result["problems"] = [] if result["error"] else compare(scenario["expect"], run.calls)
    result["passed"] = not result["error"] and not result["problems"]
    with OUTPUT.open("a") as out:
        out.write(json.dumps(result, default=str) + "\n")
