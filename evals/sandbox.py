"""Run the whole app against a real Home Assistant with virtual devices.

`python -m evals.sandbox` starts it for you to try by hand; the evals start it themselves.
It gets its own Home Assistant, databases and ports, and never reads HA_URL or HA_TOKEN,
so it can't reach your real home.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
import yaml
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parent.parent
HOME = Path(__file__).resolve().parent / "home"
HA_VERSION = "2026.12.3"

AREAS = {
    "Office": ["light.desk_lamp", "binary_sensor.desk_occupancy", "sensor.desk_illuminance"],
    "Bedroom": ["light.bedside_lamp", "cover.bedroom_blinds"],
    "Living room": [
        "light.living_room_ceiling", "light.reading_lamp", "switch.living_room_heater",
        "climate.living_room_thermostat", "binary_sensor.living_room_motion",
        "binary_sensor.tv_playing", "sensor.living_room_temperature",
    ],
    "Hallway": ["light.hallway_light", "binary_sensor.hallway_motion", "lock.front_door"],
    "Kitchen": ["switch.coffee_machine"],
    "Outside": ["light.porch_light", "light.shed_lamp", "cover.garage_door"],
}

# Every case starts from here.
DEVICES = {
    "light.desk_lamp": "on",
    "light.bedside_lamp": "on",
    "light.living_room_ceiling": "on",
    "light.reading_lamp": "on",
    "light.hallway_light": "off",
    "light.porch_light": "off",
    "switch.coffee_machine": "off",
    "switch.living_room_heater": "off",
    "lock.front_door": "locked",
    "cover.garage_door": "closed",
    "cover.bedroom_blinds": "closed",
}
SENSORS = {
    "binary_sensor.desk_occupancy": "off",
    "binary_sensor.hallway_motion": "off",
    "binary_sensor.living_room_motion": "off",
    "binary_sensor.tv_playing": "off",
    "sensor.desk_illuminance": "20",
    "sensor.living_room_temperature": "19",
}
SERVICE_FOR = {
    "on": "turn_on", "off": "turn_off", "locked": "lock", "closed": "close_cover",
}


# For signing in to the app
USERNAME = "sandbox"
PASSWORD = "sandbox-password"


def wait_until(check, timeout: float, what: str, interval: float = 0.2):
    """Return check()'s first truthy result, or raise after `timeout` seconds."""
    deadline = time.monotonic() + timeout
    while True:
        result = check()
        if result:
            return result
        if time.monotonic() > deadline:
            raise TimeoutError(f"timed out after {timeout:.0f}s waiting for {what}")
        time.sleep(interval)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Sandbox:
    """The running stack. Use as a context manager."""

    def __init__(self, app_port: int | None = None, backend_env: dict[str, str] | None = None,
                 every_device: bool = False):
        self.app_url = f"http://localhost:{app_port or _free_port()}"
        self.ha_url = f"http://127.0.0.1:{_free_port()}"
        self.bridge_url = f"http://127.0.0.1:{_free_port()}"
        self._backend_env = backend_env or {}
        self._every_device = every_device  # one more of each kind; see home/custom_components/virtual_devices
        self._processes: list[subprocess.Popen] = []

    def __enter__(self) -> Sandbox:
        self.dir = Path(tempfile.mkdtemp(prefix="ha-sandbox-"))
        try:
            self._start()
        except BaseException:
            for log in sorted(self.dir.glob("*.log")):
                print(f"--- {log.name}\n{log.read_text()[-3000:]}", file=sys.stderr)
            self.__exit__()
            raise
        return self

    def __exit__(self, *_) -> None:
        for process in reversed(self._processes):
            process.terminate()
        for process in self._processes:
            try:
                process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                process.kill()
        shutil.rmtree(self.dir, ignore_errors=True)

    def _spawn(self, name: str, command: list[str], env: dict[str, str]) -> None:
        with open(self.dir / f"{name}.log", "w") as log:
            self._processes.append(subprocess.Popen(
                command, cwd=ROOT, env={**os.environ, **env}, stdout=log, stderr=subprocess.STDOUT
            ))

    def _wait_http(self, url: str, timeout: float, ready=lambda r: r.status_code < 500):
        def check():
            if any(p.poll() is not None for p in self._processes):
                raise RuntimeError("a sandbox process stopped while starting")
            try:
                return ready(httpx.get(url, timeout=5))
            except httpx.HTTPError:
                return False
        wait_until(check, timeout, url)

    def _start(self) -> None:
        config = self.dir / "ha"
        shutil.copytree(HOME, config)
        shutil.copytree(ROOT / "custom_components/alfred", config / "custom_components/alfred")
        if self._every_device:
            with open(config / "configuration.yaml", "a") as file:
                file.write("""
virtual_devices:
light:
  - {platform: group, name: Test Room, unique_id: test_room, entities: [light.test_lamp, light.test_spotlight]}
""")
        self._spawn(
            "home-assistant",
            ["uvx", "--python", "3.14", "--from", f"homeassistant=={HA_VERSION}", "hass", "-c", str(config)],
            {"SANDBOX_HA_PORT": self.ha_url.rsplit(":", 1)[1]},
        )
        # The first start downloads Home Assistant.
        self._wait_http(f"{self.ha_url}/api/onboarding", 300, lambda r: r.status_code == 200)
        token = self._token = self._onboard()
        self.ha = httpx.Client(base_url=self.ha_url, headers={"Authorization": f"Bearer {token}"}, timeout=30)
        # Automations ignore triggers until Home Assistant has fully started.
        wait_until(lambda: self.ha.get("/api/config").json()["state"] == "RUNNING", 60, "Home Assistant to start")
        # A new port is on trial: without this, Home Assistant restarts itself after 5 minutes
        self._websocket(token, [{"type": "http/config/promote"}])
        # Assist knows no devices until a test shares them, so that the other tests reach the model
        self._websocket(token, [{
            "type": "homeassistant/expose_new_entities/set", "assistant": "conversation", "expose_new": False}])
        self.share_with_assist(list(self.states()), False)
        self._assign_areas(token)
        self.reset()

        # The same key as backend/bridge_client.py, which can't be imported without the app's settings
        key = hmac.new(token.encode(), b"ha-bridge", hashlib.sha256).hexdigest()
        self.bridge = httpx.Client(
            base_url=self.bridge_url, headers={"Authorization": f"Bearer {key}"}, timeout=10)
        self._spawn("app", [sys.executable, str(ROOT / "launch.py")], {
            "HA_URL": self.ha_url,
            "HA_TOKEN": token,
            "BRIDGE_PORT": self.bridge_url.rsplit(":", 1)[1],
            "APP_HOST": "127.0.0.1",
            "APP_PORT": self.app_url.rsplit(":", 1)[1],
            "SESSION_DB_PATH": str(self.dir / "sessions.db"),
            "VERSION_DB_PATH": str(self.dir / "versions.db"),
            "VERSION_SYNC_SECONDS": "0",
            **self._backend_env,
        })
        self._wait_http(f"{self.bridge_url}/health", 30, lambda r: r.json().get("registry_status") == "ok")
        self._wait_http(f"{self.app_url}/health", 30)
        self.ha_user_id = self._websocket(token, [{"type": "auth/current_user"}])[0]["id"]
        self.app = self._create_account()

    def _onboard(self) -> str:
        """Create the owner account and return an access token for it."""
        client_id = f"{self.ha_url}/"
        r = httpx.post(f"{self.ha_url}/api/onboarding/users", timeout=30, json={
            "client_id": client_id, "name": "Sandbox", "username": "sandbox",
            "password": "sandbox", "language": "en",
        })
        r.raise_for_status()
        r = httpx.post(f"{self.ha_url}/auth/token", timeout=30, data={
            "client_id": client_id, "grant_type": "authorization_code", "code": r.json()["auth_code"],
        })
        r.raise_for_status()
        # This one expires after 30 minutes, so swap it for one that lasts.
        return self._websocket(r.json()["access_token"], [{
            "type": "auth/long_lived_access_token", "client_name": "sandbox", "lifespan": 1,
        }])[0]

    def _create_account(self) -> httpx.Client:
        """Set the app up as a new user does, and return a client signed in as its first admin."""
        # The app closes idle connections after 5 seconds. Let go of them first, or a test uses one that is just closing
        app = httpx.Client(base_url=self.app_url, timeout=30, limits=httpx.Limits(keepalive_expiry=2))
        assert app.get("/api/auth/status").json()["needs_setup"]
        code = re.search(r"in the app: (\w+)", (self.dir / "app.log").read_text())[1]
        app.post("/api/auth/setup", json={
            "code": code, "username": USERNAME, "name": "Sandbox", "password": PASSWORD,
        }).raise_for_status()
        return app

    def _websocket(self, token: str, commands: list[dict]) -> list:
        results = []
        with connect(f"{self.ha_url.replace('http', 'ws')}/api/websocket") as ws:
            ws.recv()
            ws.send(json.dumps({"type": "auth", "access_token": token}))
            ws.recv()
            for number, command in enumerate(commands, 1):
                ws.send(json.dumps({"id": number, **command}))
                answer = json.loads(ws.recv())
                if not answer.get("success"):
                    raise RuntimeError(f"{command} failed: {answer}")
                results.append(answer["result"])
        return results

    def _assign_areas(self, token: str) -> None:
        # A new Home Assistant already has a few areas, such as Kitchen.
        existing = {a["name"].lower(): a["area_id"] for a in
                    self._websocket(token, [{"type": "config/area_registry/list"}])[0]}
        for name, entity_ids in AREAS.items():
            area_id = existing.get(name.lower()) or self._websocket(
                token, [{"type": "config/area_registry/create", "name": name}])[0]["area_id"]
            self._websocket(token, [
                {"type": "config/entity_registry/update", "entity_id": e, "area_id": area_id} for e in entity_ids
            ])
        self._rooms = self.organized()

    def organized(self) -> dict:
        """The rooms and floors, and each entity's own room, name and whether it is hidden."""
        areas, floors, devices, entities = self._websocket(self._token, [
            {"type": f"config/{kind}_registry/list"} for kind in ("area", "floor", "device", "entity")])
        rooms = {a["area_id"]: a["name"] for a in areas}
        floor_names = {f["floor_id"]: f["name"] for f in floors}
        return {
            "rooms": {a["name"]: floor_names.get(a["floor_id"]) for a in areas},
            "floors": sorted(floor_names.values()),
            "devices": {d["name_by_user"] or d["name"]: rooms.get(d["area_id"]) for d in devices},
            "entities": {e["entity_id"]: (rooms.get(e["area_id"]), e["name"], bool(e["hidden_by"])) for e in entities},
        }

    def _reset_rooms(self) -> None:
        now, before = self.organized(), self._rooms
        entities = {e: old for e, old in before["entities"].items() if now["entities"].get(e, old) != old}
        if not entities and all(now[part] == before[part] for part in ("rooms", "floors")):
            return
        areas, floors = self._websocket(self._token, [
            {"type": "config/area_registry/list"}, {"type": "config/floor_registry/list"}])
        ids = {a["name"]: a["area_id"] for a in areas}
        for name in before["rooms"].keys() - ids.keys():
            ids[name] = self._websocket(self._token, [{"type": "config/area_registry/create", "name": name}])[0]["area_id"]
        self._websocket(self._token, [
            *({"type": "config/entity_registry/update", "entity_id": e, "area_id": ids.get(room), "name": name,
               "hidden_by": "user" if hidden else None} for e, (room, name, hidden) in entities.items()),
            *({"type": "config/area_registry/delete", "area_id": i} for name, i in ids.items() if name not in before["rooms"]),
            *({"type": "config/floor_registry/delete", "floor_id": f["floor_id"]} for f in floors),
        ])
        # A room that was removed comes back with another id, and its devices were in it
        self._websocket(self._token, [
            {"type": "config/entity_registry/update", "entity_id": e, "area_id": ids[room]}
            for e, (room, _, _) in before["entities"].items() if room in ids])

    # What a test does to the home, behind the app's back

    def state(self, entity_id: str) -> dict:
        r = self.ha.get(f"/api/states/{entity_id}")
        r.raise_for_status()
        return r.json()

    def states(self) -> dict[str, str]:
        return {e["entity_id"]: e["state"] for e in self.ha.get("/api/states").json()}

    def call(self, service: str, **data) -> None:
        self.ha.post(f"/api/services/{service.replace('.', '/')}", json=data).raise_for_status()

    def set_sensor(self, entity_id: str, value: str) -> None:
        attributes = self.state(entity_id)["attributes"]
        self.ha.post(f"/api/states/{entity_id}", json={"state": value, "attributes": attributes}).raise_for_status()

    def rename(self, entity_id: str, new_id: str) -> None:
        """Give an entity another id, and wait until the bridge knows."""
        token = self.ha.headers["Authorization"].removeprefix("Bearer ")
        self._websocket(token, [
            {"type": "config/entity_registry/update", "entity_id": entity_id, "new_entity_id": new_id}])

        def known():
            r = self.bridge.get(f"/entities/{new_id}")
            return r.status_code == 200 and r.json().get("registry_id")

        wait_until(known, 10, f"{new_id} to reach the bridge")

    def notifications(self) -> list[str]:
        """The messages under Notifications in Home Assistant."""
        return [n["message"] for n in self._websocket(self._token, [{"type": "persistent_notification/get"}])[0]]

    def share_with_assist(self, entity_ids: list[str], share: bool = True) -> None:
        """What Settings > Voice assistants > Expose does."""
        self._websocket(self._token, [{
            "type": "homeassistant/expose_entity", "assistants": ["conversation"],
            "entity_ids": entity_ids, "should_expose": share}])

    def add_alfred_to_assist(self) -> None:
        """What Settings > Devices & services > Add integration > Alfred does."""
        flow = self.ha.post("/api/config/config_entries/flow", json={"handler": "alfred"}).json()
        if flow["type"] == "form":  # else it is there already
            self.ha.post(f"/api/config/config_entries/flow/{flow['flow_id']}", json={}).raise_for_status()

    def automations(self) -> dict[str, dict]:
        """Every automation's full config, by id."""
        return self._configs("automation")

    def add_automation(self, automation_id: str, config: dict) -> str:
        """Add one behind the app's back, even one that doesn't load, and return its entity id."""
        file = self.dir / "ha" / "automations.yaml"
        file.write_text(json.dumps([*yaml.safe_load(file.read_text()), {"id": automation_id, **config}]))
        self.call("automation.reload")

        def known():
            return next((e["entity_id"] for e in self.bridge.get("/entities").json()["entities"]
                         if e["entity_id"].startswith("automation.") and e["attributes"].get("id") == automation_id), None)

        return wait_until(known, 25, f"{automation_id} to reach the bridge")

    def scenes(self) -> dict[str, dict]:
        """Every scene's full config, by id."""
        return self._configs("scene")

    def _configs(self, kind: str) -> dict[str, dict]:
        # A deleted scene stays behind as an unavailable entity without an id.
        ids = [e["attributes"]["id"] for e in self.ha.get("/api/states").json()
               if e["entity_id"].startswith(f"{kind}.") and "id" in e["attributes"]]
        return {i: self.ha.get(f"/api/config/{kind}/config/{i}").json() for i in ids}

    def connect_hub(self) -> str:
        """Set up the made-up hub (evals/home/custom_components) and return its entry id."""
        flow = self.ha.post("/api/config/config_entries/flow", json={"handler": "virtual_hub"}).json()
        done = self.ha.post(f"/api/config/config_entries/flow/{flow['flow_id']}",
                            json={"host": "192.168.1.50", "password": "hunter2-virtual"}).json()
        return done["result"]["entry_id"]

    def hubs(self) -> list[dict]:
        return self.ha.get("/api/config/config_entries/entry", params={"domain": "virtual_hub"}).json()

    def break_hub(self, mode: str) -> None:
        """Make the hub `offline`, `denied` (it refuses the saved password) or `stuck` until it is reloaded."""
        self.call("virtual_hub.set_mode", mode=mode)
        for hub in self.hubs():
            self.ha.post(f"/api/config/config_entries/entry/{hub['entry_id']}/reload").raise_for_status()

    def _reset_hub(self) -> None:
        self.call("virtual_hub.set_mode", mode="ok")
        for hub in self.hubs():
            self.ha.delete(f"/api/config/config_entries/entry/{hub['entry_id']}").raise_for_status()
        for flow in self._websocket(self._token, [{"type": "config_entries/flow/progress"}])[0]:
            self.ha.delete(f"/api/config/config_entries/flow/{flow['flow_id']}")
        self.call("system_log.clear")

    def reset(self) -> None:
        """Put every device, sensor, room, automation, script and scene back to how it started."""
        self._reset_hub()
        self._reset_rooms()
        # Home Assistant keeps automations that a reload doesn't change, also while they count down a "for".
        # Off and on again stops that, or one of them switches a lamp off during the next case.
        self.call("automation.turn_off", entity_id="all")
        for entity_id, value in SENSORS.items():
            self.set_sensor(entity_id, value)
        for kind in ("automation", "script", "scene"):
            shutil.copy(HOME / f"{kind}s.yaml", self.dir / "ha" / f"{kind}s.yaml")
            self.call(f"{kind}.reload")
        self.call("automation.turn_on", entity_id="all")
        # Home Assistant keeps listing automations that an earlier test added
        gone = [e["entity_id"] for e in self.ha.get("/api/states").json()
                if e["entity_id"].startswith("automation.") and e["state"] == "unavailable"]
        self._websocket(self._token, [{"type": "config/entity_registry/remove", "entity_id": e} for e in gone])
        self.call("climate.set_temperature", entity_id="climate.living_room_thermostat", temperature=18)
        for entity_id, value in DEVICES.items():
            data = {"brightness": 200} if entity_id.startswith("light.") and value == "on" else {}
            self.call(f"{entity_id.split('.')[0]}.{SERVICE_FOR[value]}", entity_id=entity_id, **data)

    def wait_for_bridge(self) -> None:
        """Wait until the bridge has caught up, so the model isn't told about old states or rooms."""
        rooms = {e: room or "" for e, (room, _, _) in self.organized()["entities"].items() if e in DEVICES or e in SENSORS}

        def caught_up():
            entities = self.bridge.get("/entities").json()["entities"]
            if not {e["entity_id"]: e.get("area_name", "") for e in entities}.items() >= rooms.items():
                return False
            return {e["entity_id"]: e["state"] for e in entities}.items() >= {
                k: v for k, v in self.states().items() if k in DEVICES or k in SENSORS
            }.items()
        wait_until(caught_up, 25, "the bridge to catch up with Home Assistant")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", type=int, default=8000, help="port for the app (default 8000)")
    args = parser.parse_args()
    print("Starting a virtual home (the first time takes a few minutes)...", flush=True)
    with Sandbox(app_port=args.port) as sandbox:
        print(f"Ready: {sandbox.app_url}\nSign in as {USERNAME} with {PASSWORD}\nLogs: {sandbox.dir}\nCtrl+C stops it and throws it away.", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
