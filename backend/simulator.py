"""Runs an automation against made-up scenarios on Home Assistant's own engine.

The engine lives in simulator/ with its own virtual environment, because it needs the
whole of Home Assistant and a newer Python than the backend. Each call is a separate
process that only gets the job file: no HA token, no API key, no network.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import stat
import tempfile
from pathlib import Path
from typing import Optional

from extras import FIRST_TO_GO

from . import bridge_client as bridge
from .config import settings
from .diagnose import find_references

log = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parent.parent
_RUNNER = _ROOT / "simulator" / "run_scenarios.py"

MAX_SCENARIOS = 8
TIMEOUT_SECONDS = 90
DEFAULT_HOME = {"latitude": 0.0, "longitude": 0.0, "elevation": 0, "time_zone": "UTC"}

_lock = asyncio.Lock()  # a run uses a few hundred MB, so one at a time


class SimulatorError(Exception):
    """The scenarios could not be run. The message is fit to show the user."""


def _python() -> Path:
    return _ROOT / settings.simulator_python  # an absolute path replaces _ROOT


def is_installed() -> bool:
    return _python().is_file()


def _read_results(path: Path) -> list[dict]:
    """The runner owns the folder, and we may be root: a link there could lead to any file, and a pipe would hang."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return []
    with open(descriptor, encoding="utf-8") as file:
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            return []
        return [json.loads(line) for line in file]


async def run(
    config: dict,
    scenarios: list[dict],
    kind: str = "automation",
    states: Optional[dict] = None,
    entity_ids: Optional[dict] = None,
    home: Optional[dict] = None,
) -> list[dict]:
    """Play each scenario in a fresh simulated home and return one result per scenario.

    Needs nothing but its arguments, so it works without a bridge or Home Assistant.

    states: {entity_id: {"state", "attributes"}}, what the home looks like at the start.
    entity_ids: {registry id: entity id}, for device triggers, conditions and actions.
    A scenario is {"name", "steps", "expect", "states"?, "start"?}; see the
    test_automation tool for the details. A result is {"name", "passed", "error",
    "problems", "events": [{"at", "kind", "text"}], "ha_version"}.
    """
    if not is_installed():
        raise SimulatorError(
            "The simulator isn't installed. On Home Assistant, turn on 'Simulated test runs' in this app's "
            "configuration. Elsewhere, run `just install-simulator` once. Then try again."
        )
    if not 1 <= len(scenarios) <= MAX_SCENARIOS:
        raise SimulatorError(f"Give between 1 and {MAX_SCENARIOS} scenarios.")

    job = {
        "config": config, "kind": kind, "scenarios": scenarios, "states": states or {},
        "entity_ids": entity_ids or {}, "home": home or DEFAULT_HOME,
    }
    async with _lock:
        with tempfile.TemporaryDirectory(prefix="ha-sim-") as tmp:
            job_file, result_file = Path(tmp, "job.json"), Path(tmp, "results.jsonl")
            job_file.write_text(json.dumps(job, default=str))
            user = {}
            if (uid := settings.helper_uid) is not None:
                os.chown(tmp, uid, uid)
                user = {"user": uid, "group": uid, "extra_groups": []}
            process = await asyncio.create_subprocess_exec(
                *FIRST_TO_GO, str(_python()), "-m", "pytest", str(_RUNNER), "-q", "-c", os.devnull, "--rootdir", tmp,
                "-p", "no:cacheprovider", "--asyncio-mode=auto",
                cwd=tmp,
                env={
                    "PATH": os.environ.get("PATH", ""), "HOME": tmp, "PYTHONDONTWRITEBYTECODE": "1",
                    "SIM_INPUT": str(job_file), "SIM_OUTPUT": str(result_file),
                },
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                **user,
            )
            try:
                output, _ = await asyncio.wait_for(process.communicate(), TIMEOUT_SECONDS)
            except asyncio.TimeoutError:
                raise SimulatorError(f"The simulation took longer than {TIMEOUT_SECONDS} seconds.") from None
            finally:
                if process.returncode is None:
                    process.kill()
                    await process.wait()
            results = _read_results(result_file)
    if process.returncode == -signal.SIGKILL:
        raise SimulatorError("There wasn't enough free memory on this device for the simulation.")
    if len(results) != len(scenarios):
        log.error("simulator failed:\n%s", output.decode(errors="replace")[-4000:])
        raise SimulatorError("The simulator stopped unexpectedly. The backend log has the details.")
    return results


async def run_with_live_home(config: dict, scenarios: list[dict], kind: str = "automation") -> list[dict]:
    """Like run(), starting from the real home's current states. Only reads from it."""
    entities, _ = await bridge.get_entities()
    states = {
        e["entity_id"]: {"state": e["state"], "attributes": e.get("attributes") or {}}
        for e in entities if not e["entity_id"].startswith("automation.")
    }
    entity_ids = {}
    for opaque in find_references(config, set())[1]:
        try:
            entity_ids[opaque] = (await bridge.resolve_id(opaque)).get("entity_id")
        except Exception as exc:
            log.warning("simulator: could not resolve %s: %s", opaque, exc)
    return await run(config, scenarios, kind, states, entity_ids, await bridge.get_home())
