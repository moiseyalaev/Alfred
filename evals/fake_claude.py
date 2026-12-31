"""A stand-in for the Claude API that plays back scripted replies, so tests run free and offline.

A script is a list of model turns. A turn is a list of blocks: text, or a (tool, input)
pair. A turn may also be a function that gets the request and returns the blocks, for
input that is only known while running, such as the id of a new draft.

note("...") as a block is what Claude writes between two steps. Like the real one, it comes back empty
unless the request asks for it.

A threading.Event as a block makes Claude think until the test sets it.
KEEPS_GOING as the last block of a turn makes it never end, until the app closes the connection.

Scripts leave out the hand-off between models: when the next turn uses a tool that only
the expert has, the fake first calls hand_off, as the chat model should.
"""
from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


KEEPS_GOING = "(keeps going)"


def note(text: str) -> dict:
    return {"note": text}


def _events(blocks: list, number: int, shows_notes: bool = False):
    yield {"type": "message_start", "message": {
        "id": f"msg_{number}", "type": "message", "role": "assistant", "model": "fake", "content": [],
        "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
    }}
    index = -1
    for block in blocks:
        while block is KEEPS_GOING:
            yield {"type": "ping"}
            time.sleep(0.05)
        if isinstance(block, threading.Event):
            while not block.wait(0.05):
                yield {"type": "ping"}
            continue
        index += 1
        if isinstance(block, str):
            start = {"type": "text", "text": ""}
            delta = {"type": "text_delta", "text": block}
        elif isinstance(block, dict):
            start = {"type": "thinking", "thinking": "", "signature": "made-up"}
            delta = {"type": "thinking_delta", "thinking": block["note"] if shows_notes else ""}
        else:
            name, tool_input = block
            start = {"type": "tool_use", "id": f"toolu_{number}_{index}", "name": name, "input": {}}
            delta = {"type": "input_json_delta", "partial_json": json.dumps(tool_input)}
        yield {"type": "content_block_start", "index": index, "content_block": start}
        yield {"type": "content_block_delta", "index": index, "delta": delta}
        yield {"type": "content_block_stop", "index": index}
    stop = "tool_use" if any(isinstance(b, tuple) for b in blocks) else "end_turn"
    yield {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
           "usage": {"output_tokens": 1}}
    yield {"type": "message_stop"}


class FakeClaude:
    def __init__(self):
        self.script: list = []
        self.errors: list[str] = []
        self.hung_up = threading.Event()  # the app closed the connection before the end of a turn
        self._sent = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    turn = fake.script[0]
                    blocks = turn(request) if callable(turn) else turn
                    offered = {t["name"] for t in request["tools"]}
                    needed = {b[0] for b in blocks if isinstance(b, tuple)}
                    if "hand_off" in offered and not needed <= offered:
                        blocks = [("hand_off", {"brief": "Needs the expert."})]
                    else:
                        fake.script.pop(0)
                except Exception as exc:
                    # 400, because the app would quietly retry a server error or a dropped connection
                    fake.errors.append(f"no scripted reply for this request: {exc!r}")
                    self.send_error(400, fake.errors[-1])
                    return
                fake._sent += 1
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                try:
                    shows_notes = (request.get("thinking") or {}).get("display") == "updates" \
                        and "thinking-display-updates-2026-08-18" in self.headers.get("anthropic-beta", "")
                    for event in _events(blocks, fake._sent, shows_notes):
                        self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
                except ConnectionError:
                    fake.hung_up.set()

            def log_message(self, *_):
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self._server.shutdown()
