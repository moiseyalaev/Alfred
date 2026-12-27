"""Who is asking, and what they may do.

Every /api/ request needs a signed-in person, and everything not listed for members needs an
admin, so a new route is admin-only until someone decides otherwise. access.py runs first and
turns away other websites.

People sign in with a username and password. In Home Assistant's sidebar (TRUSTED_PEER) that is
off: Home Assistant has signed them in, and only it says who they are and whether they are an
administrator. Nothing in our own database can make someone an admin there.
"""
from __future__ import annotations

import asyncio
import hmac
import logging
import re
import secrets
import time
from typing import Optional

from fastapi import APIRouter, Depends, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import bridge_client as bridge
from . import users
from .config import settings
from .models import LoginRequest, NewUserRequest, PasswordRequest, ProfileRequest, SetupRequest, UpdateUserRequest

log = logging.getLogger(__name__)

COOKIE = "assistant_login"

_OPEN = {"GET /api/auth/status", "POST /api/auth/login", "POST /api/auth/setup"}
_FOR_MEMBERS = re.compile(
    r"POST /api/chat(/stop)?|(GET|DELETE) /api/session/[^/]+(/reply/[^/]+)?|GET /api/status|(GET|POST) /api/speech"
    r"|POST /api/auth/(logout|password)|PUT /api/auth/profile|GET /api/home|POST /api/devices"
)


class Refused(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message


async def refused_response(_: Request, exc: Refused) -> JSONResponse:
    return JSONResponse({"error": exc.message}, status_code=exc.status)


async def invalid_response(_: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's own answer repeats the input, which can be a password or impossible to encode."""
    problems = "; ".join(f"{e['loc'][-1]}: {e['msg']}" for e in exc.errors())
    return JSONResponse({"error": problems}, status_code=422)


class AuthMiddleware:
    """Puts the person in request.state.user, or answers for the app if they may not do this."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            await self.app(scope, receive, send)
            return

        connection = HTTPConnection(scope)
        action = f"{scope['method']} {scope['path']}"
        renewed = None
        try:
            if settings.trusted_peer:
                user = await _sidebar_user(connection.headers)
            else:
                token = connection.cookies.get(COOKIE)
                user, renew = users.signed_in(token) if token else (None, False)
                renewed = token if renew else None
            if action not in _OPEN:
                if user is None:
                    raise Refused(401, "Sign in first.")
                if user["role"] != users.ADMIN and not _FOR_MEMBERS.fullmatch(action):
                    raise Refused(403, "Only an admin can do that.")
        except Refused as exc:
            await JSONResponse({"error": exc.message}, status_code=exc.status)(scope, receive, send)
            return
        scope.setdefault("state", {})["user"] = user

        async def send_with_cookie(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                if "set-cookie" not in headers:  # else the reply just signed them in or out
                    headers.append("Set-Cookie", _cookie(connection, renewed))
            await send(message)

        await self.app(scope, receive, send_with_cookie if renewed else send)


def current_user(request: Request) -> dict:
    return request.state.user


# In the sidebar

_HA_USERS_SECONDS = 60
_ha_users: tuple[float, dict[str, dict]] = (0, {})


async def _sidebar_user(headers: Headers) -> dict:
    ids = headers.getlist("x-remote-user-id")
    if len(ids) != 1 or not ids[0]:
        raise Refused(403, "Home Assistant didn't say who you are. Update Home Assistant, then open the app again.")
    return await _ha_admin(ids[0])


async def _ha_admin(ha_user_id: str) -> dict:
    """The profile of a Home Assistant administrator. Raises Refused for everyone else."""
    global _ha_users
    read_at, known = _ha_users
    if ha_user_id not in known or time.monotonic() - read_at > _HA_USERS_SECONDS:
        try:
            known = {u["id"]: u for u in await bridge.get_ha_users()}
        except Exception as exc:
            log.warning("auth: could not read Home Assistant's users: %s", exc)
            raise Refused(503, "Can't check who you are, because Home Assistant isn't answering. Try again soon.") from exc
        _ha_users = (time.monotonic(), known)
    person = known.get(ha_user_id)
    if not person or not person["is_active"] or not person["is_admin"]:
        raise Refused(403, "Only Home Assistant administrators can use this app.")
    return {**users.for_home_assistant(person["id"], person["name"]), "role": users.ADMIN}


# In Home Assistant's voice assistant


async def speaking(ha_user_id: Optional[str]) -> dict:
    """Who a question from Assist comes from. Home Assistant says so, on every way to run the app.

    Raises Refused, with a message to be read aloud.
    """
    if not ha_user_id:
        raise Refused(403, "I can't tell who is speaking here. Ask me from a phone or browser that is signed in to Home Assistant.")
    if settings.trusted_peer:
        return await _ha_admin(ha_user_id)
    user = users.by_ha_user(ha_user_id)
    if user is None:
        raise Refused(403, "I don't know you yet. An admin can link your account to your Home Assistant user, under People in the Alfred app.")
    return user


def _passwords_only() -> None:
    if settings.trusted_peer:
        raise Refused(403, "Home Assistant looks after people and sign-in here.")


# Slowing down guesses. Through Tailscale everyone has the same address, so this goes by name.
# It never locks anyone out for longer than a minute, and signed-in devices are not affected.

_FREE_TRIES = 5
_MAX_WAIT = 60
_MAX_NAMES = 1000
_failures: dict[str, tuple[int, float]] = {}  # name: how often, and when it may be tried again

# One at a time: each check takes 32 MB, and guesses sent together must not skip the wait
_checking = asyncio.Lock()


def _slow_down(name: str) -> None:
    left = _failures.get(name, (0, 0))[1] - time.monotonic()
    if left > 0:
        raise Refused(429, f"Too many wrong tries. Wait {int(left) + 1} seconds and try again.")


def _failed(name: str) -> None:
    count = _failures.pop(name, (0, 0))[0] + 1
    wait = min(2 ** (count - _FREE_TRIES), _MAX_WAIT) if count >= _FREE_TRIES else 0
    _failures[name] = (count, time.monotonic() + wait)
    if len(_failures) > _MAX_NAMES:
        _failures.pop(next(iter(_failures)))  # the one that failed longest ago


async def _check_password(name: str, user: Optional[dict], password: str) -> bool:
    async with _checking:
        _slow_down(name)
        if await asyncio.to_thread(users.password_matches, user and user["id"], password):
            _failures.pop(name, None)
            return True
        _failed(name)
        return False


async def _hash(password: str) -> str:
    try:
        async with _checking:
            return await asyncio.to_thread(users.hash_password, password)
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc


# The first account needs a code from the app's log. Otherwise whoever opens the app first,
# such as a guest on the Wi-Fi, would own it.

_SETUP_SECONDS = 15 * 60
_setup_code: tuple[str, float] = ("", 0)


def _offer_setup_code() -> None:
    global _setup_code
    if time.monotonic() > _setup_code[1]:
        code = "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(8))
        _setup_code = (code, time.monotonic() + _SETUP_SECONDS)
        print(f"\n  To create the first account, enter this code in the app: {code}\n"
              "  It works for 15 minutes. After that, reload the page for a new one.\n", flush=True)


def _check_setup_code(given: str) -> None:
    code, expires = _setup_code
    _slow_down(" setup")  # a username can't contain a space
    if time.monotonic() > expires:
        raise Refused(400, "The code has expired. Reload the page and look for a new one in the app's log.")
    if not hmac.compare_digest(given.strip().upper().encode(), code.encode()):
        _failed(" setup")
        raise Refused(400, "That isn't the code in the app's log.")


# Routes


def _cookie(connection: HTTPConnection, token: Optional[str]) -> str:
    """The Set-Cookie value that keeps a device signed in, or signs it out."""
    # Browsers don't keep Secure cookies from plain HTTP, which localhost and Wi-Fi addresses use
    https = connection.url.scheme == "https" or connection.headers.get("x-forwarded-proto") == "https"
    response = Response()
    response.set_cookie(
        COOKIE, token or "", max_age=users.LOGIN_SECONDS if token else 0,
        httponly=True, samesite="strict", secure=https,
    )
    return response.headers["set-cookie"]


def _public(user: Optional[dict]) -> Optional[dict]:
    return user and {k: user[k] for k in ("id", "username", "name", "role", "about")}


def _signed_in_response(request: Request, user: dict) -> JSONResponse:
    if old := request.cookies.get(COOKIE):
        users.sign_out(old)
    return JSONResponse({"user": _public(user)}, headers={"Set-Cookie": _cookie(request, users.sign_in(user["id"]))})


router = APIRouter()


@router.get("/api/auth/status")
async def status(request: Request):
    """What the page needs to choose between the app, the sign-in form and the first-account form."""
    needs_setup = not settings.trusted_peer and not users.exist()
    if needs_setup:
        _offer_setup_code()
    return {
        "user": _public(request.state.user),
        "needs_setup": needs_setup,
        "home_assistant_login": bool(settings.trusted_peer),
    }


@router.post("/api/auth/setup", dependencies=[Depends(_passwords_only)])
async def setup(req: SetupRequest, request: Request):
    global _setup_code
    if users.exist():
        raise Refused(409, "The app already has an account. Sign in instead.")
    _check_setup_code(req.code)
    password_hash = await _hash(req.password)
    try:
        user = users.create(req.username, req.name, users.ADMIN, password_hash, first=True)
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc
    _setup_code = ("", 0)
    return _signed_in_response(request, user)


@router.post("/api/auth/login", dependencies=[Depends(_passwords_only)])
async def login(req: LoginRequest, request: Request):
    user = users.by_username(req.username)
    if not await _check_password(users.clean_username(req.username), user, req.password):
        raise Refused(401, "The username or password is wrong.")
    return _signed_in_response(request, user)


@router.post("/api/auth/logout", dependencies=[Depends(_passwords_only)])
async def logout(request: Request):
    users.sign_out(request.cookies.get(COOKIE, ""))
    return JSONResponse({}, headers={"Set-Cookie": _cookie(request, None)})


@router.post("/api/auth/password", dependencies=[Depends(_passwords_only)])
async def change_password(req: PasswordRequest, request: Request, user: dict = Depends(current_user)):
    """Change your own password. Signs out every other device."""
    if not await _check_password(user["username"], user, req.current):
        raise Refused(400, "The current password is wrong.")
    users.update(user["id"], password_hash=await _hash(req.new))
    return _signed_in_response(request, user)


@router.put("/api/auth/profile")
async def change_profile(req: ProfileRequest, user: dict = Depends(current_user)):
    try:
        return {"user": _public(users.update(user["id"], name=req.name, about=req.about))}
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc


def _same_person(user: dict, person: dict) -> bool:
    ours = {users.clean_username(user["name"]), user["username"]}
    return bool(ours & {users.clean_username(person[k]) for k in ("name", "username") if person[k]})


@router.get("/api/users", dependencies=[Depends(_passwords_only)])
async def list_users():
    """Everyone with an account, and who in Home Assistant each could be."""
    everyone = users.list_all()
    try:
        people = [p for p in await bridge.get_ha_users() if p["is_active"]]
    except Exception as exc:
        log.warning("users: could not read Home Assistant's users: %s", exc)
        people = None
    taken = {u["ha_user_id"] for u in everyone}
    result = []
    for user in everyone:
        # Only a suggestion: a name is easy to pick, so an admin confirms that it is them
        matches = [] if user["ha_user_id"] else [
            p["id"] for p in people or [] if p["id"] not in taken and _same_person(user, p)
        ]
        result.append({k: user[k] for k in ("id", "username", "name", "role", "ha_user_id")}
                      | {"suggested_ha_user_id": matches[0] if len(matches) == 1 else None})
    return {
        "users": result,
        "home_assistant_users": people and [{"id": p["id"], "name": p["name"]} for p in people],
    }


@router.post("/api/users", dependencies=[Depends(_passwords_only)])
async def add_user(req: NewUserRequest):
    password_hash = await _hash(req.password)
    try:
        user = users.create(req.username, req.name, req.role, password_hash)
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc
    return JSONResponse({"id": user["id"]}, status_code=201)


@router.patch("/api/users/{user_id}", dependencies=[Depends(_passwords_only)])
async def change_user(user_id: str, req: UpdateUserRequest, admin: dict = Depends(current_user)):
    fields = req.model_dump(exclude_unset=True)
    if password := fields.pop("password", None):
        if user_id == admin["id"]:
            raise Refused(400, "Change your own password in your profile.")
        fields["password_hash"] = await _hash(password)
    if fields.get("ha_user_id"):
        try:
            known = {p["id"] for p in await bridge.get_ha_users() if p["is_active"]}
        except Exception as exc:
            raise Refused(502, "Can't read Home Assistant's users right now.") from exc
        if fields["ha_user_id"] not in known:
            raise Refused(400, "Home Assistant doesn't have that user.")
    try:
        user = users.update(user_id, **fields)
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc
    if user is None:
        raise Refused(404, "That person no longer has an account.")
    return {}


@router.delete("/api/users/{user_id}", dependencies=[Depends(_passwords_only)])
async def remove_user(user_id: str):
    try:
        found = users.delete(user_id)
    except ValueError as exc:
        raise Refused(400, str(exc)) from exc
    if not found:
        raise Refused(404, "That person no longer has an account.")
    return {}
