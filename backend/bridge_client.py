"""HTTP client for the Go HA bridge."""
from __future__ import annotations

import hashlib
import hmac
import json
from collections.abc import AsyncIterator
from typing import Optional

import httpx
import yaml

from .config import settings

# Module-level persistent client — reuses the connection pool across all calls.
# Closed in main.py's lifespan handler via close_client().
_client: httpx.AsyncClient | None = None


def bridge_key(ha_token: str) -> str:
    """What the bridge asks for on every request; see ha-bridge/api/auth.go."""
    return hmac.new(ha_token.encode(), b"ha-bridge", hashlib.sha256).hexdigest()


# The bridge gives Home Assistant 10 seconds for something quick and 25 for what can take longer (ha-bridge/ha/client.go).
# We have to wait longer than that. Otherwise we give up on what still works, or on a save that is then made after all.
_QUICK, _SLOW, _WRITE = 15, 35, 70  # a write is up to two slow requests and a quick one


class _Client(httpx.AsyncClient):
    async def send(self, request: httpx.Request, **kwargs) -> httpx.Response:
        try:
            return await super().send(request, **kwargs)
        except httpx.TimeoutException as exc:  # its own message is empty
            raise type(exc)("Home Assistant took too long to answer. It may be busy or short of memory.", request=request) from exc


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = _Client(timeout=_QUICK, headers={"Authorization": f"Bearer {bridge_key(settings.ha_token)}"})
    return _client


async def close_client() -> None:
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


async def get_ha_version() -> str:
    """Return the running HA version string, e.g. '2024.4.1'. Returns 'unknown' on failure."""
    try:
        r = await get_client().get(f"{settings.bridge_url}/version", timeout=5)
        r.raise_for_status()
        return r.json().get("version", "unknown")
    except Exception:
        return "unknown"


async def get_home() -> dict:
    """Return HA's {latitude, longitude, elevation, time_zone}."""
    r = await get_client().get(f"{settings.bridge_url}/home")
    r.raise_for_status()
    return r.json()


async def get_ha_users() -> list[dict]:
    """The people with a Home Assistant login: {id, name, username, is_active, is_admin}."""
    r = await get_client().get(f"{settings.bridge_url}/users", timeout=10)
    r.raise_for_status()
    return r.json()


async def get_entities(domains: Optional[str] = None) -> tuple[list[dict], bool]:
    params = {"domains": domains} if domains else {}
    r = await get_client().get(f"{settings.bridge_url}/entities", params=params)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, list):
        # backwards compat with old bridge — registry unavailable
        return data, False
    return data["entities"], data.get("registry_available", False)


async def get_registry_status() -> bool:
    """Returns True if the bridge's registry WebSocket is connected."""
    try:
        r = await get_client().get(f"{settings.bridge_url}/health", timeout=5)
        r.raise_for_status()
        return r.json().get("registry_status") == "ok"
    except Exception:
        return False


# Claude has no use for them: where people are to the metre, and keys to camera and cover pictures
_PRIVATE_ATTRIBUTES = {"latitude", "longitude", "gps_accuracy", "access_token", "entity_picture"}


def _without_private(entity: dict) -> dict:
    attributes = entity.get("attributes") or {}
    return {**entity, "attributes": {k: v for k, v in attributes.items() if k not in _PRIVATE_ATTRIBUTES}}


async def get_entity(entity_id: str) -> dict:
    r = await get_client().get(f"{settings.bridge_url}/entities/{entity_id}")
    r.raise_for_status()
    return _without_private(r.json())


async def call_service(domain: str, service: str, entity_ids: list[str], data: dict, expected: Optional[dict] = None) -> list[dict]:
    """Call a Home Assistant service and return the entities' states read back afterwards.

    `expected`, from expected.py, is what the bridge waits for before it reads them.
    """
    r = await get_client().post(
        f"{settings.bridge_url}/services",
        json={"domain": domain, "service": service, "entity_ids": entity_ids, "data": data, "expect": expected},
        timeout=_SLOW + (expected or {}).get("seconds", 0),
    )
    r.raise_for_status()
    return [_without_private(e) for e in r.json()["states"] or []]


async def write_automation(automation_id: str, yaml_content: str) -> None:
    config = yaml.safe_load(yaml_content)
    if not isinstance(config, dict):
        raise ValueError("Automation YAML must be a mapping")

    # Strip 'id' from the config body — we pass it separately as the URL key
    config.pop("id", None)

    r = await get_client().post(
        f"{settings.bridge_url}/automations",
        json={"id": automation_id, "config": config},
        timeout=_WRITE,
    )
    r.raise_for_status()


async def list_automations() -> list[dict]:
    """Return [{id, alias, state, last_modified}] for all automations."""
    r = await get_client().get(f"{settings.bridge_url}/automations/list")
    r.raise_for_status()
    return r.json()


async def get_automation_config(automation_id: str) -> dict:
    """Return the parsed YAML config for one automation."""
    r = await get_client().get(f"{settings.bridge_url}/automations/{automation_id}", timeout=_SLOW)
    r.raise_for_status()
    return r.json()


async def list_scripts() -> list[dict]:
    """Return [{id, alias, state, last_modified}] for all scripts."""
    r = await get_client().get(f"{settings.bridge_url}/scripts/list")
    r.raise_for_status()
    return r.json()


async def get_script_config(script_id: str) -> dict:
    """Return the parsed YAML config for one script."""
    r = await get_client().get(f"{settings.bridge_url}/scripts/{script_id}", timeout=_SLOW)
    r.raise_for_status()
    return r.json()


async def write_script(script_id: str, yaml_content: str) -> None:
    config = yaml.safe_load(yaml_content)
    if not isinstance(config, dict):
        raise ValueError("Script YAML must be a mapping")
    config.pop("id", None)
    r = await get_client().post(
        f"{settings.bridge_url}/scripts",
        json={"id": script_id, "config": config},
        timeout=_WRITE,
    )
    r.raise_for_status()


async def list_scenes() -> list[dict]:
    """Return [{id, alias, state, last_modified}] for the scenes that can be edited."""
    r = await get_client().get(f"{settings.bridge_url}/scenes/list")
    r.raise_for_status()
    return r.json()


async def get_scene_config(scene_id: str) -> dict:
    """Return the parsed YAML config for one scene."""
    r = await get_client().get(f"{settings.bridge_url}/scenes/{scene_id}", timeout=_SLOW)
    r.raise_for_status()
    return r.json()


async def write_scene(scene_id: str, yaml_content: str) -> None:
    config = yaml.safe_load(yaml_content)
    if not isinstance(config, dict):
        raise ValueError("Scene YAML must be a mapping")
    config.pop("id", None)
    r = await get_client().post(
        f"{settings.bridge_url}/scenes",
        json={"id": scene_id, "config": config},
        timeout=_WRITE,  # the bridge also waits for Home Assistant to load it
    )
    r.raise_for_status()


async def resolve_id(opaque_id: str) -> dict:
    """Map an entity registry id or device id (from device triggers) to entity ids."""
    r = await get_client().get(f"{settings.bridge_url}/resolve/{opaque_id}")
    r.raise_for_status()
    return r.json()


async def get_history(entity_ids: list[str], hours: int) -> list[list[dict]]:
    """Raw HA state history for the last `hours` hours (one list per entity)."""
    r = await get_client().get(
        f"{settings.bridge_url}/history",
        params={"entity_id": ",".join(entity_ids), "hours": hours},
        timeout=_SLOW,
    )
    r.raise_for_status()
    return r.json()


async def get_traces(kind: str, entry_id: str = "") -> list[dict]:
    """HA's stored execution traces for one automation or script, or a short line for each run of all of them."""
    r = await get_client().get(
        f"{settings.bridge_url}/traces", params={"domain": kind, "id": entry_id}, timeout=30
    )
    r.raise_for_status()
    return r.json()


async def get_services() -> dict[str, list[str]]:
    """The names of the actions Home Assistant offers, by domain."""
    r = await get_client().get(f"{settings.bridge_url}/services", timeout=20)
    r.raise_for_status()
    return r.json()


async def check_config(parts: dict) -> dict[str, dict]:
    """Whether Home Assistant could load these triggers, conditions and actions: {part: {valid, error}}."""
    r = await get_client().post(f"{settings.bridge_url}/check", json=parts, timeout=20)
    r.raise_for_status()
    return r.json()


async def render_templates(templates: list[str], variables: Optional[dict] = None) -> list[dict]:
    """What each template (20 at most) gives on the current states: {result} or {error}, and any {warnings}."""
    r = await get_client().post(
        f"{settings.bridge_url}/templates", json={"templates": templates, "variables": variables}, timeout=30)
    r.raise_for_status()
    return r.json()


async def get_action_calls(hours: float) -> list[dict]:
    """The actions Home Assistant was asked to do in the last `hours` hours, oldest first."""
    r = await get_client().get(f"{settings.bridge_url}/action-calls", params={"hours": hours}, timeout=30)
    r.raise_for_status()
    return r.json()


async def understand(text: str) -> Optional[dict]:
    """What Home Assistant's own voice assistant makes of a sentence. Nothing is carried out.

    A short timeout, because the chat model is waiting to answer instead.
    """
    r = await get_client().post(f"{settings.bridge_url}/understand", json={"text": text}, timeout=2)
    r.raise_for_status()
    return r.json()


async def get_logbook(entity_ids: list[str], hours: float, until: float = 0) -> list[dict]:
    """HA's logbook for the last `hours` hours: state changes and what caused them. `until`: without the last so many hours."""
    r = await get_client().get(
        f"{settings.bridge_url}/logbook",
        params={"entity_id": ",".join(entity_ids), "hours": hours, "until": until},
        timeout=_SLOW,
    )
    r.raise_for_status()
    return r.json()


async def assist_questions() -> AsyncIterator[dict]:
    """What people say to Alfred through HA's voice assistant, until the bridge loses HA."""
    timeout = httpx.Timeout(10, read=None)  # nobody may say anything for days
    async with get_client().stream("GET", f"{settings.bridge_url}/assist/questions", timeout=timeout) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            yield json.loads(line)


async def answer_assist(question_id: str, text: str, expects_reply: bool) -> None:
    r = await get_client().post(f"{settings.bridge_url}/assist/answers", timeout=10, json={
        "question_id": question_id, "text": text, "expects_reply": expects_reply})
    r.raise_for_status()


async def get_connections() -> dict:
    """HA's {entries, flows, issues, devices, entities}: integrations and what belongs to them."""
    r = await get_client().get(f"{settings.bridge_url}/connections", timeout=30)
    r.raise_for_status()
    return r.json()


async def get_errors() -> list[dict]:
    """The warnings and errors HA logged since it started, newest first."""
    r = await get_client().get(f"{settings.bridge_url}/errors", timeout=30)
    r.raise_for_status()
    return r.json()


async def get_log(name: str) -> str:
    """The last lines of a log: core, supervisor, host, or app:<slug>."""
    r = await get_client().get(f"{settings.bridge_url}/logs", params={"name": name}, timeout=30)
    r.raise_for_status()
    return r.json()


async def get_apps() -> list[dict] | None:
    """The apps installed next to HA: {slug, name, state, version, update_available}. None without a Supervisor."""
    r = await get_client().get(f"{settings.bridge_url}/apps", timeout=30)
    if r.status_code == 404:
        return None
    r.raise_for_status()
    return r.json() or []


async def repair(action: str, target: str) -> dict:
    """Restart an integration, an app or HA, and return its {state, reason} afterwards."""
    r = await get_client().post(f"{settings.bridge_url}/repairs", json={"action": action, "target": target}, timeout=100)
    r.raise_for_status()
    return r.json()


async def get_registry() -> dict:
    """HA's {floors, areas, devices, entities} registries, read from HA just now."""
    r = await get_client().get(f"{settings.bridge_url}/registry", timeout=30)
    r.raise_for_status()
    return r.json()


async def change_registry(changes: list[dict]) -> dict:
    """Make changes [{command, fields}] in order. Returns {done, error}: how many were made, and why HA refused the next."""
    r = await get_client().post(f"{settings.bridge_url}/registry", json={"changes": changes}, timeout=30)
    r.raise_for_status()
    return r.json()


async def notify(phone: str, notification_id: str, title: str, message: str) -> None:
    """Send a message to a phone, or with phone "" to the notifications in HA's sidebar."""
    r = await get_client().post(
        f"{settings.bridge_url}/notify",
        json={"phone": phone, "id": notification_id, "title": title, "message": message},
        timeout=30,
    )
    r.raise_for_status()


async def has_ha_speech() -> bool:
    """Whether HA has a speech-to-text engine."""
    r = await get_client().get(f"{settings.bridge_url}/speech", timeout=10)
    r.raise_for_status()
    return r.json()["available"]


async def transcribe(audio: bytes) -> str:
    """Have HA's speech-to-text engine turn 16 kHz, mono, 16-bit audio into words."""
    r = await get_client().post(f"{settings.bridge_url}/speech", content=audio, timeout=60)
    r.raise_for_status()
    return r.json()["text"]


async def start_setup(kind: str, data: dict) -> httpx.Response:
    """Open one of HA's forms. Returns HA's answer, also when it refuses."""
    return await get_client().post(f"{settings.bridge_url}/setup", json={"kind": kind, "data": data}, timeout=100)


async def setup_step(method: str, kind: str, flow_id: str, data: Optional[dict] = None) -> httpx.Response:
    """Read (GET), answer (POST) or cancel (DELETE) an open form. The data can hold a password: never log it."""
    return await get_client().request(
        method, f"{settings.bridge_url}/setup/{kind}/{flow_id}", json=data if method == "POST" else None, timeout=100)


async def get_setup_handlers() -> list[str]:
    """The integrations that can be set up with a form."""
    r = await get_client().get(f"{settings.bridge_url}/setup-handlers", timeout=30)
    r.raise_for_status()
    return r.json()


async def get_translations(integration: str, category: str) -> dict[str, str]:
    r = await get_client().get(
        f"{settings.bridge_url}/translations", params={"integration": integration, "category": category}, timeout=30)
    r.raise_for_status()
    return r.json()
