"""Turns away requests that don't come from the app's own page.

The app has no login: being able to reach it is what counts, so it listens on this
computer only and Tailscale brings in the phone. A browser on this computer can reach it
too, though, on behalf of any website it has open. These checks stop that.

On Home Assistant, TRUSTED_PEER takes their place: only Home Assistant's sidebar gets
through, and Home Assistant does the login and keeps other websites out.
"""
from __future__ import annotations

import ipaddress
from typing import Optional
from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.exceptions import HTTPException
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import settings

# Replies are Markdown the model wrote, so without this an image in one could send
# what the model knows about the home to any server.
_CSP = "; ".join([
    "default-src 'self'",
    "img-src 'self' data:",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src 'self' https://fonts.gstatic.com",
    "object-src 'none'",
    "base-uri 'none'",
    "form-action 'self'",
    "frame-ancestors 'self'",
])

_MAX_BODY_BYTES = 10_000_000  # more than any request needs; bodies are read into memory whole


class AccessMiddleware:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":  # the app has no websockets, and these checks don't cover them
            await send({"type": "websocket.close", "code": 1008})
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Content-Security-Policy"] = _CSP
                headers["X-Content-Type-Options"] = "nosniff"
            await send(message)

        received = 0

        async def receive_limited() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > _MAX_BODY_BYTES:
                raise HTTPException(413)
            return message

        if settings.trusted_peer:
            reason = refusal_behind(settings.trusted_peer, scope)
        else:
            reason = refusal(scope)
        if reason:
            await PlainTextResponse(reason, status_code=403)(scope, receive, send_with_headers)
        else:
            await self.app(scope, receive_limited, send_with_headers)


def refusal_behind(peer: str, scope: Scope) -> Optional[str]:
    """Like refusal(), when only `peer` may connect and has checked who is asking."""
    client = scope.get("client")
    if client is None or client[0] != peer:
        return "Open this app from Home Assistant's sidebar."
    # The page's address is Home Assistant's, which can be any name, so Host and Origin say nothing here
    return _OTHER_WEBSITE if _is_from_other_website(Headers(scope=scope)) else None


def refusal(scope: Scope) -> Optional[str]:
    """Why this request is not allowed, or None if it is."""
    headers = Headers(scope=scope)
    if "tailscale-funnel-request" in headers:
        return "This app must not be opened to the internet. Turn Tailscale Funnel off and use Tailscale Serve."
    host = headers.get("host", "")
    if not _is_own_name(host):
        return f"The app doesn't know the address '{host}'. If it is yours, add it to APP_ALLOWED_HOSTS in .env."
    # Browsers add Origin to every request that a page of another site could change something with
    origin = headers.get("origin")
    if origin is not None and urlsplit(origin).netloc.lower() != host.lower():
        return _OTHER_WEBSITE
    # They don't add it to a GET whose answer the other page can't read, but that still does work here
    if _is_from_other_website(headers) and not _opens_the_page(scope, headers):
        return _OTHER_WEBSITE
    return None


_OTHER_WEBSITE = "Requests from other websites are not allowed."


def _is_from_other_website(headers: Headers) -> bool:
    """What the browser itself says. It says nothing over plain HTTP, except on localhost."""
    return headers.get("sec-fetch-site", "none") not in ("same-origin", "none")


def _opens_the_page(scope: Scope, headers: Headers) -> bool:
    """Whether someone followed a link to the app, which is fine from anywhere."""
    return (
        scope["method"] == "GET" and not scope["path"].startswith("/api")
        and headers.get("sec-fetch-mode") == "navigate" and headers.get("sec-fetch-dest") == "document"
    )


def _is_own_name(host: str) -> bool:
    """Whether a website's owner could not have pointed this name at the app themselves.

    Otherwise their page would count as the app's own (DNS rebinding).
    """
    try:
        name = (urlsplit(f"//{host}").hostname or "").rstrip(".")
    except ValueError:
        return False
    extra = {h.strip().lower() for h in settings.app_allowed_hosts.split(",") if h.strip()}
    if name == "localhost" or name in extra or name.endswith(".ts.net"):  # Tailscale hands out ts.net names
        return True
    try:
        return not ipaddress.ip_address(name).is_unspecified  # 0.0.0.0 reaches this computer too; only attacks use it
    except ValueError:
        return False
