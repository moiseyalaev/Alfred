import asyncio
import gc
import json
import logging
from collections.abc import AsyncIterator, Iterable

from contextlib import asynccontextmanager
from typing import Literal

import httpx
import yaml as pyyaml
from fastapi import Depends, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from .access import AccessMiddleware
from .auth import AuthMiddleware, Refused, current_user, invalid_response, refused_response
from .auth import router as auth_router
from . import (
    activity, admin_only, assist, claude_api, connections, for_now, home, house_map, ideas, logs, organize, page, questions, repairs, replies, scenes,
    setup_forms, simple_commands, speech, spending_alert, stopping, tools, usage, users, versions, workshop,
)
from .bridge_client import (
    close_client,
    get_connections,
    get_entities,
    get_entity,
    get_ha_users,
    get_ha_version,
    get_registry_status,
    list_automations,
    list_scenes,
    list_scripts,
)
from .claude_api import ClaudeError
from .claude_client import client as claude
from .claude_client import CHAT, CONTEXT_DOMAINS, MEMBER, SPOKEN, stream_chat
from . import devices
from .context_builder import (
    build_chat_prompt, build_expert_prompt, build_member_prompt, build_spoken_prompt, build_turn_context,
)
from .config import settings
from .models import (
    AdminOnlyRequest,
    ChatRequest,
    ChooseSolutionRequest,
    ConfirmRequest,
    DeviceRequest,
    DeviceRoomRequest,
    DiffRequest,
    HouseMapRequest,
    LoadForEditRequest,
    MessageLimitRequest,
    RepairRequest,
    ResetDayRequest,
    RestoreVersionRequest,
    SetupStepRequest,
    SpendingAlertRequest,
    StartSetupRequest,
    StopRequest,
    ValidateRequest,
    VerdictRequest,
    WatchingRequest,
)
from .session import clear as clear_session
from .session import get as get_session
from .session import get_or_create, visible_messages
from .session import init as init_sessions
from .session import save as save_session
from .version import VERSION

# Without this only warnings are printed, and not what each reply took and cost
logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)  # a line for every request to the bridge
logs.keep_own()  # for the read_logs tool
log = logging.getLogger(__name__)

# HA entity domains that can appear as entity_ids in automations
_HA_DOMAINS = {
    "alarm_control_panel", "automation", "binary_sensor", "button", "calendar",
    "camera", "climate", "counter", "cover", "device_tracker", "event", "fan",
    "humidifier", "image", "input_boolean", "input_button", "input_datetime",
    "input_number", "input_select", "input_text", "lawn_mower", "light", "lock",
    "media_player", "notify", "number", "person", "remote", "scene", "script",
    "select", "sensor", "siren", "sun", "switch", "text", "timer", "todo",
    "vacuum", "valve", "weather", "zone",
}
_ENTITY_KEYS = {"entity_id", "entity_ids", "entities"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_sessions()
    versions.init()
    version = await get_ha_version()
    app.state.ha_version = version
    log.info("Home Assistant version detected: %s", version)
    tasks = [asyncio.create_task(assist.listen_forever(_reply_aloud))]
    if settings.version_sync_seconds > 0:
        tasks += [asyncio.create_task(versions.sync_forever(settings.version_sync_seconds)),
                  asyncio.create_task(ideas.look_forever())]
    # What was loaded stays until the end, so Python needn't search it for garbage. On a device that is short of
    # memory, each search would bring all of it back from the disk.
    gc.collect()
    gc.freeze()
    yield
    for task in tasks:
        task.cancel()
    spending_alert.stop()
    speech.stop()
    await close_client()
    await claude.close()


app = FastAPI(
    title="Alfred", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)
# For phones on a slow connection. Streamed replies stay as they are, and in the sidebar Home Assistant does this.
app.add_middleware(GZipMiddleware, minimum_size=1000, compresslevel=6)
app.add_middleware(AuthMiddleware)
app.add_middleware(AccessMiddleware)  # added last, so it runs first
app.add_exception_handler(Refused, refused_response)
app.add_exception_handler(RequestValidationError, invalid_response)
app.include_router(auth_router)


@app.get("/health")
async def health():
    return JSONResponse({"status": "ok"})


@app.get("/api/status")
async def status():
    """Which Alfred and which page this is, and whether the bridge has loaded the home's areas and devices."""
    registry_available = await get_registry_status()
    return JSONResponse({
        "version": VERSION, "registry_available": registry_available, "ha_version": app.state.ha_version,
        "page": page.current_script(),
    })


@app.get("/api/speech")
async def speech_status():
    """Which speech recognition the page can send audio to."""
    return JSONResponse({
        "local": speech.is_installed(), "home_assistant": await speech.home_assistant_available(),
    })


@app.post("/api/speech")
async def transcribe_speech(
    request: Request,
    engine: Literal["local", "home_assistant"] = "local",
    user: dict = Depends(current_user),
):
    """Transcribe raw 16 kHz, mono, 16-bit audio. Only returns text; it never acts on it."""
    audio = bytearray()
    async for chunk in request.stream():
        audio += chunk
        if len(audio) > speech.MAX_BYTES:
            break  # transcribe() refuses it; no need to read the rest
    try:
        if engine == "home_assistant":
            text = await speech.transcribe_with_home_assistant(bytes(audio), user["id"])
        else:
            text = await speech.transcribe(bytes(audio))
        return JSONResponse({"text": text})
    except speech.TooBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=429)
    except speech.SpeechError as exc:
        return JSONResponse({"error": str(exc)}, status_code=503)


async def _stream_reply(session_id: str, text: str, events: Iterable[dict] = ()):
    """Send a finished reply in the same event format as a streamed one."""
    for event in ({"session_id": session_id}, *events, {"text": text}, {"done": True}):
        yield f"data: {json.dumps(event)}\n\n"


async def _describe(user: dict, sees_all: bool) -> dict:
    """What the model is told about the person who is talking."""
    person = None
    if user["ha_user_id"] and sees_all:  # others may not see where people are
        people, _ = await get_entities(domains="person")
        person = next((p["entity_id"] for p in people
                       if (p.get("attributes") or {}).get("user_id") == user["ha_user_id"]), None)
    return {"name": user["name"], "about": user["about"], "person": person}


def _add_key(problem: str) -> str:
    """The answer when Claude can't be asked, with where to put that right."""
    where = (
        "In Home Assistant, open **Settings → Apps → Alfred → Configuration**, enter the key, save, "
        "and restart Alfred."
        if settings.trusted_peer else
        "Set `ANTHROPIC_API_KEY` in the `.env` file and restart Alfred."
    )
    return f"{problem} {where} You get a key at [platform.claude.com](https://platform.claude.com/settings/keys)."


def _claude_problem(exc: ClaudeError) -> str | None:
    """What to tell someone when it isn't Alfred's fault and trying again helps."""
    if exc.kind == claude_api.NO_CONNECTION:  # also when it took too long
        return "The connection to Claude was lost. Check the internet connection and try again."
    if exc.kind == "rate_limit_error":
        return "Claude gets too many requests from your account right now. Try again in a minute."
    if exc.kind in ("overloaded_error", "api_error", "timeout_error"):
        return "Claude is overloaded right now. This isn't your home or Alfred. Try again in a minute."
    return None


async def _explain_problems(reply: AsyncIterator[str]) -> AsyncIterator[str]:
    """Pass a reply on, or say what is wrong when Claude can't be asked."""
    if settings.anthropic_api_key:
        try:
            async for chunk in reply:
                yield chunk
            return
        except ClaudeError as exc:
            if exc.kind != "authentication_error":
                if not (problem := _claude_problem(exc)):
                    raise
                log.warning("Claude could not answer: %s", exc)
                yield f"data: {json.dumps({'error': problem})}\n\n"
                return
            log.warning("Claude refused the API key")
            text = _add_key("Claude did not accept the Anthropic API key.")
    else:
        text = _add_key("I need an Anthropic API key before I can answer.")
    yield f"data: {json.dumps({'text': text})}\n\n"


async def _stream_model(
    session_id: str, session: dict, user: dict, stop: stopping.Stop, confirmed: bool = False
) -> AsyncIterator[str]:
    """Read the home, then return the models' reply to the newest message as SSE events."""
    is_admin = user["role"] == users.ADMIN
    spoken = session.get("spoken", False)
    sees_all = is_admin and not spoken
    entities, registry_available = await get_entities(domains=CONTEXT_DOMAINS if sees_all else None)
    if not sees_all:
        entities = [e for e in admin_only.visible(entities, registry_available)
                    if e["entity_id"].split(".", 1)[0] in CONTEXT_DOMAINS.split(",")]
    if sees_all:
        role = CHAT
        expert = build_expert_prompt(entities, app.state.ha_version, registry_available)
        prompts = {"chat": build_chat_prompt(entities, registry_available), "expert": expert, "hard": expert}
    elif is_admin:
        role, prompts = SPOKEN, {"spoken": build_spoken_prompt(entities, registry_available)}
    else:
        role, prompts = MEMBER, {"member": build_member_prompt(entities, registry_available)}
    turn_context = build_turn_context(entities, session.get("pending_automation"), await _describe(user, sees_all),
                                      spoken=spoken)
    return _explain_problems(stream_chat(
        session, prompts, turn_context, confirmed=confirmed, save=lambda: save_session(session_id),
        role=role, stop=stop,
    ))


async def _reply_aloud(session: dict, message: str, user: dict, stop: stopping.Stop) -> str:
    """The whole reply to something said through Assist; see assist.py. The chat is not saved."""
    done = await simple_commands.answer(session, message, is_admin=user["role"] == users.ADMIN, stop=stop)
    devices.drain_events(session)  # there is no page to show them
    if done is not None:
        return done
    session["history"].append({"role": "user", "content": message})
    stream = await _stream_model("", session, user, stop)
    return "".join([json.loads(event.removeprefix("data: ")).get("text", "") async for event in stream])


@app.post("/api/chat")
async def chat(req: ChatRequest, user: dict = Depends(current_user)):
    stop = stopping.start(user["id"], req.request_id)
    session_id, session = get_or_create(req.session_id, user["id"])
    await replies.make_way(session_id)
    if user["role"] != users.ADMIN:
        # Left over from when they were an admin
        session["pending_automation"] = None
        session.pop("pending_action", None)

    # Sync user-edited YAML back into the session so Claude sees the latest version
    if req.edited_yaml and session.get("pending_automation"):
        session["pending_automation"]["yaml"] = req.edited_yaml
        log.info("chat: synced edited YAML for automation id=%s", session["pending_automation"]["id"])

    # A held device action is settled here, without the model
    reply = await devices.answer_pending(
        session, req.message, req.action_decision.model_dump() if req.action_decision else None, stop
    )

    # Home Assistant understands plain commands by itself, which is free and takes no time
    if reply is None and not req.confirmed and not req.action_decision:
        done = await simple_commands.answer(session, req.message, is_admin=user["role"] == users.ADMIN, stop=stop)
        if done is not None:
            events = devices.drain_events(session)
            save_session(session_id)
            return StreamingResponse(_stream_reply(session_id, done, events), media_type="text/event-stream")

    # Add user message; if confirming without text, inject a standard trigger
    if req.message:
        session["history"].append({"role": "user", "content": req.message})
    elif req.confirmed:
        # Says which draft: one opened with a press on a solution isn't mentioned anywhere in the chat
        draft = session.get("pending_automation")
        which = f" the open draft (the {draft.get('kind', 'automation')} with id {draft['id']})" if draft else ""
        session["history"].append(
            {
                "role": "user",
                "content": f"Yes, I confirm{which}. Please write it to Home Assistant.",
                "hidden": True,  # the UI never shows it as a user message
            }
        )
    save_session(session_id)

    if reply is not None:
        session["history"].append({"role": "assistant", "content": [{"type": "text", "text": reply}]})
        save_session(session_id)
        return StreamingResponse(_stream_reply(session_id, reply), media_type="text/event-stream")

    reply_stream = await _stream_model(session_id, session, user, stop, confirmed=req.confirmed)

    async def event_stream():
        yield f"data: {json.dumps({'session_id': session_id})}\n\n"
        async for chunk in reply_stream:
            yield chunk

    running = replies.start(session_id, session, event_stream(), stop, req.request_id)
    return StreamingResponse(running.follow(), media_type="text/event-stream")


@app.post("/api/chat/stop")
async def stop_chat(req: StopRequest, user: dict = Depends(current_user)):
    """End a reply that is still running. It says itself what had already happened."""
    return JSONResponse({"stopped": stopping.press(user["id"], req.request_id)})


@app.post("/api/setup")
async def start_setup(req: StartSetupRequest):
    """Open a Home Assistant form from the card in the chat. Its answers never reach Claude."""
    return await _setup(setup_forms.start(req.kind, req.integration, req.id))


@app.post("/api/setup/{kind}/{flow_id}")
async def answer_setup(kind: str, flow_id: str, req: SetupStepRequest):
    return await _setup(setup_forms.answer(kind, flow_id, req.integration, req.values))


@app.get("/api/setup/{kind}/{flow_id}")
async def check_setup(kind: str, flow_id: str, integration: str):
    """Look again at a step that waits for something, such as a button on a hub."""
    return await _setup(setup_forms.look(kind, flow_id, integration))


@app.delete("/api/setup/{kind}/{flow_id}")
async def cancel_setup(kind: str, flow_id: str):
    return await _setup(setup_forms.cancel(kind, flow_id))


async def _setup(step):
    try:
        return JSONResponse(await step)
    except setup_forms.SetupError as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    except httpx.HTTPError as e:
        log.warning("setup: %s", type(e).__name__)
        return JSONResponse({"error": "Home Assistant didn't answer. Try again."}, status_code=502)


@app.get("/api/session/{session_id}")
async def restore_session(session_id: str, user: dict = Depends(current_user)):
    """Return the visible chat and pending draft so the page can restore them on load.

    `reply` is one that no page has shown to its end, running or not. `messages` stops before it.
    """
    session = get_session(session_id, user["id"])
    if session is None:
        return JSONResponse({"error": "session not found"}, status_code=404)
    reply = replies.newest(session_id)
    return JSONResponse({
        "messages": visible_messages({"history": session["history"][:reply.asked]} if reply else session),
        "automation": session["pending_automation"],
        "reply": {"id": reply.id, "events": reply.events} if reply else None,
    })


@app.get("/api/session/{session_id}/reply/{reply_id}")
async def follow_reply(
    session_id: str, reply_id: str, after: int = Query(0, ge=0), user: dict = Depends(current_user)
):
    """Go on with a reply after its first `after` events, for a page that was away."""
    reply = replies.newest(session_id, reply_id) if get_session(session_id, user["id"]) else None
    if reply is None:
        return JSONResponse({"error": "reply not found"}, status_code=404)
    return StreamingResponse(reply.follow(after), media_type="text/event-stream")


@app.delete("/api/session/{session_id}/reply/{reply_id}", status_code=204)
async def reply_was_shown(session_id: str, reply_id: str, user: dict = Depends(current_user)):
    """A page has shown all of it, so the history is enough from now on."""
    reply = replies.newest(session_id, reply_id) if get_session(session_id, user["id"]) else None
    if reply and reply.is_finished:
        replies.forget(session_id)


def _forget_reply(session_id: str, user: dict) -> None:
    if get_session(session_id, user["id"]):
        replies.forget(session_id)


@app.delete("/api/session/{session_id}", status_code=204)
async def delete_session(session_id: str, user: dict = Depends(current_user)):
    _forget_reply(session_id, user)
    clear_session(session_id, user["id"])


@app.post("/api/validate")
async def validate_yaml(req: ValidateRequest):
    """
    Validate a draft's YAML: syntax, required fields, and entity existence.
    Mirrors what HA's developer tools config check does.
    """
    errors: list[str] = []
    warnings: list[str] = []
    missing_entities: list[str] = []

    # 1. YAML syntax
    try:
        config = pyyaml.safe_load(req.yaml)
    except pyyaml.YAMLError as exc:
        return JSONResponse({
            "valid": False,
            "errors": [f"YAML syntax error: {exc}"],
            "warnings": [],
            "missing_entities": [],
        })

    if not isinstance(config, dict):
        return JSONResponse({
            "valid": False,
            "errors": ["The YAML must be a mapping (got a list or scalar)."],
            "warnings": [],
            "missing_entities": [],
        })

    # 2. Required fields and deprecated keys
    if req.kind == "scene":
        errors.extend(scenes.find_errors(config))
        if warning := await scenes.risk_warning(config):
            warnings.append(warning)
    elif req.kind == "script":
        if "sequence" not in config:
            errors.append("Missing required field: 'sequence'")
    else:
        if "triggers" not in config and "trigger" not in config:
            errors.append("Missing required field: 'triggers'")
        if "actions" not in config and "action" not in config:
            errors.append("Missing required field: 'actions'")
        for old, new in [("trigger", "triggers"), ("condition", "conditions"), ("action", "actions")]:
            if old in config and new not in config:
                warnings.append(f"'{old}:' is deprecated since HA 2024.10 — prefer '{new}:'")
    if req.kind != "scene" and not config.get("alias"):
        warnings.append(f"No 'alias' — {req.kind} will get an auto-generated name in HA")

    # 3. Entity existence check against the live bridge cache.
    # Walk the parsed YAML and only collect values under known entity-reference keys,
    # which avoids false positives from service names like "light.turn_on".
    def collect_entity_refs(node) -> list[str]:
        refs = []
        if isinstance(node, dict):
            for k, v in node.items():
                if k in _ENTITY_KEYS:
                    if isinstance(v, str):
                        refs.append(v)
                    elif isinstance(v, list):
                        refs.extend(x for x in v if isinstance(x, str))
                    elif isinstance(v, dict):  # a scene maps each entity id to its state
                        refs.extend(x for x in v if isinstance(x, str))
                else:
                    refs.extend(collect_entity_refs(v))
        elif isinstance(node, list):
            for item in node:
                refs.extend(collect_entity_refs(item))
        return refs

    try:
        all_entities, _ = await get_entities()
        known_ids = {e["entity_id"] for e in all_entities}
        candidates = collect_entity_refs(config)
        for ref in sorted(set(candidates)):
            domain = ref.split(".")[0] if "." in ref else ""
            if domain in _HA_DOMAINS and ref not in known_ids:
                missing_entities.append(ref)
        if missing_entities:
            warnings.append(
                "These entity IDs were not found in your Home Assistant: "
                + ", ".join(missing_entities)
            )
    except Exception as exc:
        warnings.append(f"Could not verify entity IDs (bridge unreachable): {exc}")

    return JSONResponse({
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "missing_entities": missing_entities,
    })


@app.post("/api/diff")
async def diff_draft(req: DiffRequest):
    """Compare a draft with the entry it would replace, as Home Assistant has it now."""
    try:
        return {"rows": await versions.compare_draft(req.kind, req.id, req.yaml)}
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=422)
    except httpx.HTTPError as exc:
        log.warning("diff: could not read %s %s: %s", req.kind, req.id, exc)
        return JSONResponse(
            {"error": f"Couldn’t read the current {req.kind} from Home Assistant."}, status_code=502)


@app.post("/api/load-for-edit")
async def load_for_edit(req: LoadForEditRequest, user: dict = Depends(current_user)):
    """Reset the session and preload an existing automation, script or scene for editing."""
    if req.kind not in versions.KINDS:
        return JSONResponse({"error": f"kind must be one of: {', '.join(versions.KINDS)}"}, status_code=400)
    stop = stopping.start(user["id"], req.request_id)

    try:
        config = await versions.read_config(req.kind, req.id)
    except Exception as exc:
        log.error("load-for-edit: bridge fetch failed for %s/%s: %s", req.kind, req.id, exc)
        return JSONResponse({"error": f"Failed to load {req.kind} '{req.id}': {exc}"}, status_code=502)

    name = versions.name_of(config) or req.id
    description = config.get("description") or ""
    yaml_text = versions.to_yaml(config)

    # Start a fresh session (the frontend already confirmed); drop the old one.
    if req.session_id:
        _forget_reply(req.session_id, user)
        clear_session(req.session_id, user["id"])
    session_id, session = get_or_create(None, user["id"])
    session["history"].append({
        "role": "user",
        "content": f"I want to edit my existing {req.kind} '{name}'.",
        "hidden": True,
    })
    session["pending_automation"] = {
        "id": req.id,
        "name": name,
        "description": description,
        "yaml": yaml_text,
        "kind": req.kind,
        "is_existing": True,
        "warning": await scenes.risk_warning(config) if req.kind == "scene" else None,
    }
    save_session(session_id)

    reply_stream = await _stream_model(session_id, session, user, stop)

    async def event_stream():
        yield f"data: {json.dumps({'session_id': session_id})}\n\n"
        yield f"data: {json.dumps({'automation': session['pending_automation']})}\n\n"
        async for chunk in reply_stream:
            yield chunk

    running = replies.start(session_id, session, event_stream(), stop, req.request_id)
    return StreamingResponse(running.follow(), media_type="text/event-stream")


@app.post("/api/solutions/choose")
async def choose(req: ChooseSolutionRequest, user: dict = Depends(current_user)):
    """Open a proposed solution as the pending draft. Writing it still needs Confirm."""
    session = get_session(req.session_id, user["id"]) or {}
    if (session.get("solutions") or {}).get("id") != req.solutions_id:
        return JSONResponse(
            {"error": "These solutions are no longer current. Ask again for up-to-date ones."},
            status_code=409,
        )
    try:
        automation = tools.choose_solution(session, req.number)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    save_session(req.session_id)
    return JSONResponse({"automation": automation})


@app.get("/api/usage")
async def model_usage():
    """What this app spent on the Claude API in the current billing cycle, split by model."""
    return JSONResponse(usage.current_cycle())


@app.put("/api/usage/reset-day")
async def set_usage_reset_day(req: ResetDayRequest):
    usage.set_reset_day(req.day)
    return JSONResponse(usage.current_cycle())


@app.put("/api/usage/message-limit")
async def set_message_limit(req: MessageLimitRequest):
    """What one message may cost at most. Replies that are already running keep the old limit."""
    usage.set_message_limit(req.cents)
    return JSONResponse(usage.current_cycle())


@app.get("/api/usage/alert")
async def get_spending_alert():
    """After how many dollars an alert comes, and where."""
    return JSONResponse(await spending_alert.describe())


@app.put("/api/usage/alert")
async def set_spending_alert(req: SpendingAlertRequest):
    if req.every is not None:
        usage.set_alert_every(req.every)
    if req.phone is not None:
        usage.set_alert_phone(req.phone)
    return JSONResponse(await spending_alert.describe())


@app.post("/api/usage/alert/test")
async def test_spending_alert():
    try:
        return JSONResponse({"phone": await spending_alert.send_test()})
    except httpx.HTTPError as exc:
        log.warning("spending alert: the test could not be sent: %s", exc)
        return JSONResponse({"error": "Home Assistant didn't accept the notification."}, status_code=502)


_CANT_READ_HOME = "Can't read the devices from Home Assistant right now."


@app.get("/api/home")
async def home_now(user: dict = Depends(current_user)):
    """The rooms and what is in them, as Home Assistant has them right now."""
    try:
        entities, registry_available = await get_entities()
    except Exception as exc:
        log.warning("home: could not read the devices: %s", exc)
        return JSONResponse({"error": _CANT_READ_HOME}, status_code=502)
    described = home.describe(entities, registry_available, is_admin=user["role"] == users.ADMIN)
    return {**described, "asking": questions.for_home(user["id"])}


@app.post("/api/devices")
async def press_device(req: DeviceRequest, user: dict = Depends(current_user)):
    """Change devices from the home screen, or return what the person has to confirm first."""
    if req.service not in home.CONTROLS.get(req.entity_ids[0].split(".", 1)[0], set()):
        return JSONResponse({"error": "The home screen has no such control. Ask in the chat."}, status_code=400)
    try:
        call, problem = await devices.press(
            req.entity_ids, req.service, req.data.model_dump(exclude_none=True), is_admin=user["role"] == users.ADMIN)
    except devices.NotAllowed as exc:
        return JSONResponse({"error": str(exc)}, status_code=403 if exc.admins_only else 400)
    return questions.ask(user["id"], call) if call else {"problem": problem or None}


@app.post("/api/confirm")
async def confirm(req: ConfirmRequest, user: dict = Depends(current_user)):
    """The person said yes or no to what a control, or Assist, asked."""
    calls = questions.settled(user["id"], req.id)
    if not req.approve:
        return {"problem": None}
    if calls is None:
        return JSONResponse({"error": "That took too long, so nothing was changed. Try again."}, status_code=409)
    problems = [await devices.run(call) for call in calls]
    return {"problem": " ".join(filter(None, problems)) or None}


@app.get("/api/map")
async def read_map():
    """The map of the home, for admins only, and the sensors that can go on it besides the devices of `/api/home`."""
    try:
        entities, _ = await get_entities()
    except Exception as exc:
        log.warning("map: could not read the devices: %s", exc)
        return JSONResponse({"error": _CANT_READ_HOME}, status_code=502)
    plan, version = house_map.load()
    return {"map": plan, "version": version, "sensors": house_map.sensors(entities)}


@app.put("/api/map")
async def save_map(req: HouseMapRequest):
    return _saved_map(req.map, req.version)


@app.delete("/api/map")
async def remove_map(version: int):
    return _saved_map(None, version)


def _saved_map(plan: house_map.HouseMap | None, version: int):
    try:
        return {"version": house_map.save(plan, version)}
    except house_map.ChangedMeanwhile:
        return JSONResponse({"error": "The map was changed somewhere else meanwhile."}, status_code=409)


@app.post("/api/map/room")
async def move_to_room(req: DeviceRoomRequest):
    """Put a device in the room in Home Assistant that it is in on the map."""
    try:
        call, _ = await organize.prepare(
            {"action": "move", "entity_ids": [req.entity_id], "room": req.room}, devices.is_risky_itself)
    except organize.CantOrganize:
        return JSONResponse({"error": "Home Assistant has no such room or device."}, status_code=400)
    except httpx.HTTPError as exc:
        log.warning("map: could not read the rooms: %s", exc)
        return JSONResponse({"error": _CANT_READ_HOME}, status_code=502)
    done, message, _ = await organize.run(call)
    return {"problem": None if done else message}


@app.get("/api/for-now")
async def for_now_list():
    """What looks off in the home and what people usually do around this time, for admins only."""
    try:
        return {"rows": await for_now.rows()}
    except Exception as exc:
        log.warning("for now: could not work it out: %s", exc)
        return JSONResponse({"error": _CANT_READ_HOME}, status_code=502)


@app.get("/api/activity")
async def recent_activity():
    """What changed in the home lately, newest first, and who or what did it."""
    try:
        entities, _ = await get_entities()
        entries = await activity.newest(home.shown_ids(entities))
    except Exception as exc:
        log.warning("activity: could not read it: %s", exc)
        return JSONResponse({"error": "Can't read what happened from Home Assistant right now."}, status_code=502)
    try:
        people = {p["id"]: p["name"] for p in await get_ha_users()}
    except Exception as exc:  # needs an administrator's token
        log.warning("activity: could not read who is who: %s", exc)
        people = {}
    return {"changes": home.recent_changes(entries, people)}


@app.get("/api/workshop")
async def workshop_automations():
    """Every automation in plain words, with its last runs and what is certainly wrong with it."""
    try:
        return {"automations": await workshop.overview()}
    except Exception as exc:
        log.warning("workshop: could not read the automations: %s", exc)
        return JSONResponse({"error": "Can't read the automations from Home Assistant right now."}, status_code=502)


@app.get("/api/connections")
async def workshop_connections():
    """Every integration, whether it works, and what is new or waiting for a repair."""
    try:
        raw, (entities, _) = await asyncio.gather(get_connections(), get_entities())
    except Exception as exc:
        log.warning("connections: could not read them: %s", exc)
        return JSONResponse({"error": "Can't read the connections from Home Assistant right now."}, status_code=502)
    return {"connections": connections.overview(raw, entities)}


@app.get("/api/ideas")
async def workshop_ideas():
    """Automations that the home's own history suggests. They are only noted, never built from here."""
    try:
        return await ideas.overview()
    except Exception as exc:
        log.warning("ideas: could not list them: %s", exc)
        return JSONResponse({"error": _CANT_READ_HOME}, status_code=502)


@app.post("/api/ideas/look")
async def look_for_ideas():
    """Look now instead of tonight."""
    if not ideas.is_watching():
        return JSONResponse({"error": "Looking for ideas is turned off."}, status_code=409)
    try:
        # The first look can take minutes, longer than a browser waits. The page asks for its progress.
        await asyncio.wait_for(asyncio.shield(ideas.start_look()), timeout=5)
    except TimeoutError:
        return {"ok": True, "is_done": False}
    except Exception as exc:
        log.warning("ideas: could not look: %s", exc)
        return JSONResponse({"error": "Can't read the history from Home Assistant right now."}, status_code=502)
    return {"ok": True, "is_done": True}


@app.put("/api/ideas/watching")
async def turn_ideas(req: WatchingRequest):
    ideas.set_watching(req.on)
    return {"ok": True}


@app.delete("/api/ideas")
async def forget_ideas():
    """Delete the ideas and everything that was kept to find them, and stop looking."""
    ideas.forget()
    return {"ok": True}


@app.put("/api/ideas/{idea_id}")
async def judge_idea(idea_id: str, req: VerdictRequest):
    if not ideas.judge(idea_id, req.verdict):
        return JSONResponse({"error": "That idea is gone."}, status_code=404)
    return {"ok": True}


@app.post("/api/repairs")
async def repair_connection(req: RepairRequest, user: dict = Depends(current_user)):
    """A repair from the workshop. As in the chat, the person always has to confirm it first."""
    try:
        call = await repairs.prepare({"action": req.action, "target": req.target})
    except ValueError as exc:
        return JSONResponse({"error": f"{str(exc)[:1].upper()}{str(exc)[1:]}."}, status_code=400)
    except httpx.HTTPError as exc:
        log.warning("repairs: could not prepare %s: %s", req.action, exc)
        return JSONResponse({"error": "Home Assistant didn't answer. Try again."}, status_code=502)
    return questions.ask(user["id"], call)


@app.get("/api/admin-only")
async def list_admin_only():
    """Every device, and whether only admins may use it: always, because it is marked, or not."""
    try:
        entities, _ = await get_entities()
    except Exception as exc:
        log.warning("admin-only: could not list devices: %s", exc)
        return JSONResponse({"error": _CANT_READ_HOME}, status_code=502)
    marked = admin_only.marks()
    return {"devices": sorted((
        {
            "entity_id": e["entity_id"],
            "name": (e.get("attributes") or {}).get("friendly_name") or e["entity_id"],
            "area": e.get("area_name") or "",
            "always": admin_only.is_built_in(e) or devices.is_risky_itself(e),
            "marked": admin_only.is_marked(e, marked),
        }
        for e in entities if not e["entity_id"].startswith("automation.")  # members can't use any
    ), key=lambda d: (d["name"].lower(), d["entity_id"]))}


@app.put("/api/admin-only/{entity_id}")
async def set_admin_only(entity_id: str, req: AdminOnlyRequest):
    try:
        entity = await get_entity(entity_id)
    except Exception as exc:
        log.warning("admin-only: could not look up %s: %s", entity_id, exc)
        return JSONResponse({"error": "Can't find that device in Home Assistant."}, status_code=502)
    change = admin_only.mark if req.admin_only else admin_only.unmark
    change(entity["entity_id"], entity.get("registry_id"))
    return {}


@app.get("/api/editable")
async def editable():
    """Return all automations, scripts and scenes available for /edit."""
    lists = await asyncio.gather(list_automations(), list_scripts(), list_scenes(), return_exceptions=True)
    found = {}
    for group, entries in zip(("automations", "scripts", "scenes"), lists, strict=True):
        if isinstance(entries, BaseException):
            log.warning("editable: failed to list %s: %s", group, entries)
            entries = []
        found[group] = entries
    return JSONResponse(found)


@app.get("/api/history")
async def history_entries():
    """Every automation, script and scene with saved versions, including ones since deleted."""
    return JSONResponse({"entries": versions.list_entries()})


@app.get("/api/history/{kind}/{entry_id}")
async def history_versions(kind: str, entry_id: str):
    """One entry's versions, newest first, after picking up any change made in HA."""
    if kind not in versions.KINDS:
        return JSONResponse({"error": f"kind must be one of: {', '.join(versions.KINDS)}"}, status_code=400)
    status = "live"
    try:
        if await versions.capture(kind, entry_id) is None:
            status = "deleted"
    except Exception as exc:
        log.warning("history: could not check %s %s in HA: %s", kind, entry_id, exc)
        status = "unknown"
    return JSONResponse({"status": status, "versions": versions.list_versions(kind, entry_id)})


@app.get("/api/version/{version_id}")
async def version_detail(version_id: int):
    """A version's YAML, and what restoring it would change in HA right now."""
    version = versions.get(version_id)
    if version is None:
        return JSONResponse({"error": "version not found"}, status_code=404)
    config = version.pop("config")
    try:
        current = await versions.capture(version["kind"], version["entry_id"])
        restore_diff = versions.diff(current, config)
    except Exception as exc:
        log.warning("version: could not compare %s with HA: %s", version_id, exc)
        restore_diff = None
    return JSONResponse({**version, "yaml": versions.to_yaml(config), "restore_diff": restore_diff})


@app.post("/api/version/restore")
async def restore_version(req: RestoreVersionRequest):
    """Write a saved version back to HA. The user confirms this in the browser."""
    version = versions.get(req.version_id)
    if version is None:
        return JSONResponse({"error": "version not found"}, status_code=404)
    try:
        await versions.deploy(
            version["kind"], version["entry_id"], versions.to_yaml(version["config"]), source=versions.RESTORE
        )
    except httpx.HTTPStatusError as exc:
        log.error("restore: HA rejected version %s: %s", req.version_id, exc.response.text)
        return JSONResponse({"error": exc.response.text.strip() or str(exc)}, status_code=502)
    except Exception as exc:
        log.error("restore: version %s failed: %s", req.version_id, exc)
        return JSONResponse({"error": str(exc)}, status_code=502)
    return JSONResponse({"status": "restored"})


# Serve built frontend — must come last so API routes take priority
if page.FOLDER.is_dir():
    app.mount("/", page.Page(directory=str(page.FOLDER), html=True), name="frontend")
