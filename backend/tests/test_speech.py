"""Speech recognition with a stand-in for the model, so nothing needs downloading."""
import sys
import textwrap

import pytest

from backend import speech

HOME = [
    {"entity_id": "light.a", "area_name": "Living Room", "attributes": {"friendly_name": "Ceiling Light"}},
    {"entity_id": "light.b", "area_name": "Living Room", "attributes": {"friendly_name": "Living Room Light"}},
    {"entity_id": "light.c", "area_name": None, "attributes": {"friendly_name": "Govee, strip"}},
    {"entity_id": "light.d", "attributes": None},
]

# Speaks the worker's protocol. The audio is a script: "say:<text>", "echo", "die" or "fail".
FAKE_WORKER = """
import json, sys
answer = lambda **f: print(json.dumps(f), flush=True)
answer(ready=True)
while line := sys.stdin.buffer.readline():
    request = json.loads(line)
    what = sys.stdin.buffer.read(request["bytes"]).decode().strip()
    if what == "die": sys.exit(1)
    if what == "fail": answer(error="bad audio")
    elif what == "echo": answer(text=request["hints"].replace(",", " ") or "Turn it off.")
    elif what == "hints": answer(text="heard " + request["hints"][:9])
    else: answer(text=what)
"""


@pytest.fixture
def installed(tmp_path, monkeypatch):
    worker = tmp_path / "worker.py"
    worker.write_text(textwrap.dedent(FAKE_WORKER))
    monkeypatch.setattr(speech, "_WORKER", worker)
    monkeypatch.setattr(speech.settings, "speech_python", sys.executable)
    monkeypatch.setattr(speech.settings, "speech_model", str(tmp_path))
    monkeypatch.setattr(speech, "_worker", speech._Worker())

    async def entities(domains=None):
        return HOME, True

    monkeypatch.setattr(speech.bridge, "get_entities", entities)


def test_hints_put_rooms_first_and_skip_names_already_covered():
    assert speech.build_hints(HOME) == ["Living Room", "Ceiling Light", "Govee strip"]


def test_hints_stay_within_the_models_limit():
    many = [{"attributes": {"friendly_name": f"Device{i} lamp{i}"}} for i in range(500)]
    hints = speech.build_hints(many)
    assert len(hints) > 10
    assert len(",".join(hints)) <= speech.MAX_HINT_CHARS


def test_repeats_hints():
    hints = ["Living Room", "Ceiling Light", "Govee strip"]
    assert speech.repeats_hints("Living room, ceiling light Govee strip", hints)
    assert not speech.repeats_hints("Turn off the ceiling light in the living room.", hints)
    assert not speech.repeats_hints("Govee strip", ["Govee strip"])


def test_reports_whether_it_is_installed(client, installed, monkeypatch):
    assert client.get("/api/speech").json() == {"available": True}
    monkeypatch.setattr(speech.settings, "speech_python", "/nowhere/python")
    assert client.get("/api/speech").json() == {"available": False}
    response = client.post("/api/speech", content=b"hi")
    assert response.status_code == 503
    assert "just install-speech" in response.json()["error"]


@pytest.mark.parametrize("audio, text", [
    (b"Turn on the lamp", "Turn on the lamp"),
    (b"hints ", "heard Living Ro"),
    (b"echo", "Turn it off."),  # the hint list read back is thrown away and tried without hints
])
def test_transcribes(client, installed, audio, text):
    response = client.post("/api/speech", content=audio)
    assert (response.status_code, response.json()) == (200, {"text": text})


@pytest.mark.parametrize("bad", [b"fail", b"die "])
def test_recovers_after_a_failure(client, installed, bad):
    response = client.post("/api/speech", content=bad)
    assert response.status_code == 503
    assert response.json()["error"] == "Local speech recognition stopped working. Please try again."
    assert client.post("/api/speech", content=b"ok").json() == {"text": "ok"}


def test_empty_audio_loads_the_model(client, installed):
    assert client.post("/api/speech", content=b"").json() == {"text": ""}
    assert speech._worker._process is not None


def test_works_without_the_bridge(client, installed, monkeypatch):
    async def down(domains=None):
        raise OSError("down")

    monkeypatch.setattr(speech.bridge, "get_entities", down)
    assert client.post("/api/speech", content=b"hello!").json() == {"text": "hello!"}


def test_refuses_recordings_the_model_cannot_fit(client, installed):
    response = client.post("/api/speech", content=b"\0" * (speech.MAX_BYTES + 2))
    assert response.status_code == 503
    assert "too long" in response.json()["error"]


def test_stops_when_idle(client, installed, monkeypatch):
    monkeypatch.setattr(speech, "IDLE_SECONDS", 0)
    assert client.post("/api/speech", content=b"one!").status_code == 200
    client.get("/api/speech")  # lets the timer run
    assert speech._worker._process is None
    assert client.post("/api/speech", content=b"two!").json() == {"text": "two!"}
