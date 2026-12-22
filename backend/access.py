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

        if settings.trusted_peer:
            reason = refusal_behind(settings.trusted_peer, scope)
        else:
            reason = refusal(Headers(scope=scope))
        if reason:
            await PlainTextResponse(reason, status_code=403)(scope, receive, send)
        else:
            await self.app(scope, receive, send_with_headers)


def refusal_behind(peer: str, scope: Scope) -> Optional[str]:
    """Like refusal(), when only `peer` may connect and has checked who is asking."""
    client = scope.get("client")
    if client is None or client[0] != peer:
        return "Open this app from Home Assistant's sidebar."
    # The page's address is Home Assistant's, which can be any name, so Host and Origin say
    # nothing here. The browser says it itself, except over plain HTTP.
    if Headers(scope=scope).get("sec-fetch-site", "none") not in ("same-origin", "none"):
        return "Requests from other websites are not allowed."
    return None


def refusal(headers: Headers) -> Optional[str]:
    """Why this request is not allowed, or None if it is."""
    if "tailscale-funnel-request" in headers:
        return "This app must not be opened to the internet. Turn Tailscale Funnel off and use Tailscale Serve."
    host = headers.get("host", "")
    if not _is_own_name(host):
        return f"The app doesn't know the address '{host}'. If it is yours, add it to APP_ALLOWED_HOSTS in .env."
    # Browsers add Origin to every request that a page of another site could change something with
    origin = headers.get("origin")
    if origin is not None and urlsplit(origin).netloc.lower() != host.lower():
        return "Requests from other websites are not allowed."
    return None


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
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False
