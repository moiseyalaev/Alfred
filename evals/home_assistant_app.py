"""Run homeassistant-app/ the way Home Assistant does, on the virtual home.

`python -m evals.home_assistant_app` starts it for you to try by hand. The Supervisor is a
stand-in: it swaps the app's token for a real one and forwards the sidebar's requests, as
the real one does. It does not check config.yaml, build the image or isolate the app.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
import websockets
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, StreamingResponse
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocket

from evals.sandbox import ROOT, Sandbox, _free_port, wait_until

INGRESS_PATH = "/api/hassio_ingress/made-up-ingress-token"
LOGIN = "made-up-ingress-session"  # Home Assistant's page gets one of these for a signed-in admin
# Who is signed in. Like the real one, the stand-in drops such headers when the browser sends them
APP_TOKEN = "made-up-supervisor-token"
# Linux answers on all of 127.0.0.0/8, so the stand-in can have an address of its own
SUPERVISOR = "127.0.0.2"

_HOP_BY_HOP = {"content-length", "transfer-encoding", "connection", "content-encoding"}
_PAGE = f"""<!doctype html><title>Home Assistant (stand-in)</title>
<style>body {{ margin: 0; display: flex; height: 100vh }} nav {{ width: 200px; padding: 16px }}
iframe {{ flex: 1; border: 0 }}</style>
<nav>Home Assistant<br>(stand-in)</nav><iframe src="{INGRESS_PATH}/"></iframe>"""


class HomeAssistantApp:
    """The app and its Supervisor, next to a running Sandbox. Use as a context manager."""

    def __init__(self, sandbox: Sandbox, env: dict[str, str], port: int | None = None):
        self._sandbox = sandbox
        self._env = env
        self.user = {"id": sandbox.ha_user_id, "name": "sandbox", "display-name": "Sandbox"}
        self._token = sandbox.ha.headers["Authorization"].removeprefix("Bearer ")
        self.port = port or _free_port()  # Home Assistant's address, for the browser
        self.app_port, self.bridge_port = _free_port(), _free_port()
        self.url = f"http://localhost:{self.port}{INGRESS_PATH}"
        self.restarted: list[str] = []  # slugs of apps
        self.cookies = {"ingress_session": LOGIN}

    def __enter__(self) -> HomeAssistantApp:
        self.data = Path(tempfile.mkdtemp(prefix="ha-app-"))
        (self.data / "options.json").write_text(json.dumps({
            "anthropic_api_key": self._env.get("ANTHROPIC_API_KEY") or os.environ["ANTHROPIC_API_KEY"],
            "expert_model": "claude-opus-5-6", "simulated_tests": False,
        }))
        self._server = uvicorn.Server(uvicorn.Config(self._supervisor(), port=self.port, log_level="warning"))
        threading.Thread(target=self._server.run, daemon=True).start()

        changes = {
            "APP": ROOT, "DATA": self.data, "INBOX": self.data / "inbox",
            "PORT": str(self.app_port), "BRIDGE_PORT": str(self.bridge_port), "SUPERVISOR": SUPERVISOR,
            "SUPERVISOR_URL": f"http://127.0.0.1:{self.port}",
        }
        # The image has the bridge next to start.py
        code = (
            f"import sys; from pathlib import PosixPath; sys.path.insert(0, {str(ROOT / 'homeassistant-app')!r}); "
            f"import start; vars(start).update({changes!r}); start.BRIDGE = start.APP / 'ha-bridge/bin/ha-bridge'; "
            "sys.exit(start.main())"
        )
        with open(self.data / "app.log", "w") as log:
            self._app = subprocess.Popen(
                [sys.executable, "-c", code], stdout=log, stderr=subprocess.STDOUT,
                env={**os.environ, **self._env, "SUPERVISOR_TOKEN": APP_TOKEN, "APP_VERSION": "test"},
            )
        try:
            wait_until(self._is_ready, 30, "the app to start")
        except BaseException:
            print((self.data / "app.log").read_text()[-3000:], file=sys.stderr)
            self.__exit__()
            raise
        return self

    def __exit__(self, *_) -> None:
        self._app.terminate()
        self._app.wait(timeout=20)
        self._server.should_exit = True
        shutil.rmtree(self.data, ignore_errors=True)

    def _is_ready(self) -> bool:
        try:
            return httpx.get(f"{self.url}/api/status", cookies=self.cookies).json().get("registry_available")
        except (httpx.HTTPError, ValueError):
            return False

    def _supervisor(self) -> Starlette:
        app = httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{self.app_port}", timeout=None,
            transport=httpx.AsyncHTTPTransport(local_address=SUPERVISOR),
        )
        ha = httpx.AsyncClient(base_url=self._sandbox.ha_url, timeout=300)

        async def page(_: Request):
            response = HTMLResponse(_PAGE)
            response.set_cookie("ingress_session", LOGIN, path="/api/hassio_ingress/", samesite="strict")
            return response

        async def ingress(request: Request):
            if request.cookies.get("ingress_session") != LOGIN:
                return PlainTextResponse("401: Unauthorized", status_code=401)
            headers = [(k, v) for k, v in request.headers.items()
                       if k not in _HOP_BY_HOP and not k.startswith("x-remote-user-")]
            headers += [(f"x-remote-user-{k}", v) for k, v in self.user.items()]
            headers += [("x-ingress-path", INGRESS_PATH), ("x-forwarded-for", request.client.host)]
            upstream = await app.send(app.build_request(
                request.method, "/" + request.path_params["path"], params=request.query_params,
                headers=headers, content=await request.body(),
            ), stream=True)
            return StreamingResponse(
                upstream.aiter_bytes(), upstream.status_code,
                {k: v for k, v in upstream.headers.items() if k not in _HOP_BY_HOP},
            )

        async def restart_app(request: Request):
            """Home Assistant's own service, which the virtual home doesn't have."""
            assert request.headers.get("authorization") == f"Bearer {APP_TOKEN}"
            self.restarted.append((await request.json())["addon"])
            return JSONResponse([])

        async def core(request: Request):
            if request.headers.get("authorization") != f"Bearer {APP_TOKEN}":
                return PlainTextResponse("401: Unauthorized", status_code=401)
            path = request.scope["raw_path"].decode().removeprefix("/core")
            answer = await ha.request(
                request.method, path, params=request.query_params, content=await request.body(),
                headers={"Authorization": f"Bearer {self._token}", "Content-Type": "application/json"},
            )
            return PlainTextResponse(
                answer.content, answer.status_code, media_type=answer.headers.get("content-type")
            )

        async def supervisor(request: Request):
            """What an app with the manager role may read. Anything else is an error here on purpose."""
            if request.headers.get("authorization") != f"Bearer {APP_TOKEN}":
                return PlainTextResponse("403: Forbidden", status_code=403)
            if request.url.path == "/addons":
                return JSONResponse({"result": "ok", "data": {"addons": [{
                    "slug": "core_mosquitto", "name": "Mosquitto broker", "state": "started" if self.restarted else "error",
                    "version": "6.5.0", "update_available": False, "options": {"password": "in-the-options"},
                }]}})
            if request.url.path == "/addons/core_mosquitto/logs":
                return PlainTextResponse(
                    "\x1b[32mstarting\x1b[0m\nError: Address already in use\nuser=hub password=in-the-log\n")
            return PlainTextResponse("404: Not Found", status_code=404)

        async def core_websocket(ours: WebSocket):
            await ours.accept()
            await ours.send_json({"type": "auth_required"})
            if (await ours.receive_json()).get("access_token") != APP_TOKEN:
                await ours.send_json({"type": "auth_invalid"})
                await ours.close()
                return
            url = self._sandbox.ha_url.replace("http", "ws") + "/api/websocket"
            async with websockets.connect(url, max_size=None) as theirs:
                await theirs.recv()
                await theirs.send(json.dumps({"type": "auth", "access_token": self._token}))

                async def to_app():
                    async for message in theirs:
                        await ours.send_text(message)

                async def to_ha():
                    async for message in ours.iter_text():
                        await theirs.send(message)

                tasks = [asyncio.create_task(to_app()), asyncio.create_task(to_ha())]
                await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in tasks:
                    task.cancel()

        methods = ["GET", "POST", "PUT", "DELETE"]
        return Starlette(routes=[
            Route("/", page),
            Route(INGRESS_PATH + "/{path:path}", ingress, methods=methods),
            WebSocketRoute("/core/api/websocket", core_websocket),
            Route("/addons{path:path}", supervisor),
            Route("/core/api/services/hassio/addon_restart", restart_app, methods=["POST"]),
            Route("/core/api/{path:path}", core, methods=["GET", "POST", "DELETE"]),
        ])


def main() -> None:
    print("Starting a virtual home and the app on it...", flush=True)
    with Sandbox() as sandbox, HomeAssistantApp(sandbox, {}, port=8000) as app:
        print(f"Ready: http://localhost:{app.port}\nLog: {app.data}/app.log\nCtrl+C stops it.", flush=True)
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
