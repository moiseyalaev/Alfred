"""Passes the app's requests on to the real Claude API, and counts what they cost.

It can also swap the model, so the same cases can compare a cheap one with an expensive one.
"""
from __future__ import annotations

import json
import os
import threading
from collections import Counter, defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx

# Dollars per million tokens: input, output, cache read. Writing the cache costs 1.25x input, or 2x to keep it for an hour.
# Checked in December 2026: https://platform.claude.com/docs/en/about-claude/pricing
PRICES = {
    "claude-sonnet-4-6": (3.00, 15.00, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
    "claude-sonnet-5-6": (2.00, 10.00, 0.10),
    "claude-opus-5-6": (4.00, 20.00, 0.20),
}


class LiveClaude:
    def __init__(self, model: str | None = None):
        self.usage: dict[str, Counter] = defaultdict(Counter)
        upstream = os.environ.get("ANTHROPIC_BASE_URL", "https://api.anthropic.com").rstrip("/")
        live = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if model:
                    request["model"] = model
                    request.pop("thinking", None)  # not every model can show its notes
                headers = {k: v for k, v in self.headers.items()
                           if k.lower() not in ("host", "content-length", "accept-encoding", "connection")}
                with httpx.stream("POST", upstream + self.path, headers=headers, json=request, timeout=300) as r:
                    self.send_response(r.status_code)
                    self.send_header("Content-Type", r.headers.get("content-type", "application/json"))
                    self.end_headers()
                    for line in r.iter_lines():
                        self.wfile.write(line.encode() + b"\n")
                        self.wfile.flush()
                        if line.startswith("data: "):
                            live._count(request["model"], json.loads(line.removeprefix("data: ")))

            def log_message(self, *_):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()

    def _count(self, model: str, event: dict) -> None:
        if event["type"] == "message_start":
            usage = event["message"]["usage"]
            self.usage[model].update(
                requests=1,
                input=usage["input_tokens"],
                cache_write=usage.get("cache_creation_input_tokens") or 0,
                hour_write=(usage.get("cache_creation") or {}).get("ephemeral_1h_input_tokens") or 0,
                cache_read=usage.get("cache_read_input_tokens") or 0,
            )
        elif event["type"] == "message_delta":
            self.usage[model].update(output=event["usage"]["output_tokens"])

    def summary(self) -> list[str]:
        lines = []
        for model, u in self.usage.items():
            cost = "price unknown"
            if model in PRICES:
                price_in, price_out, price_read = PRICES[model]
                dollars = (u["input"] * price_in + u["cache_write"] * price_in * 1.25
                           + u["hour_write"] * price_in * 0.75
                           + u["cache_read"] * price_read + u["output"] * price_out) / 1e6
                cost = f"about ${dollars:.3f}"
            lines.append(
                f"{model}: {cost} for {u['requests']} requests, {u['input']} input, {u['cache_write']} cache write, "
                f"{u['cache_read']} cache read and {u['output']} output tokens"
            )
        return lines
