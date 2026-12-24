"""Speech recognition with a stand-in for the model, so nothing needs downloading."""
import asyncio
import sys
import textwrap

import pytest

from backend import speech
from backend.tests.conftest import OWNER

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
    assert client.get("/api/speech").json()["local"] is True
    monkeypatch.setattr(speech.settings, "speech_python", "/nowhere/python")
    assert client.get("/api/speech").json()["local"] is False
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


@pytest.mark.parametrize("answer", [True, False])
def test_reports_whether_home_assistant_has_speech_to_text(client, monkeypatch, answer):
    async def has_ha_speech():
        return answer

    monkeypatch.setattr(speech.bridge, "has_ha_speech", has_ha_speech)
    assert client.get("/api/speech").json()["home_assistant"] is answer


def test_an_unreachable_bridge_only_hides_home_assistants_engine(client, installed, monkeypatch):
    async def down():
        raise OSError("down")

    monkeypatch.setattr(speech.bridge, "has_ha_speech", down)
    assert client.get("/api/speech").json() == {"local": True, "home_assistant": False}


def test_home_assistant_gets_the_audio(client, monkeypatch):
    sent = []

    async def transcribe(audio):
        sent.append(audio)
        return "Turn on the lamp."

    monkeypatch.setattr(speech.bridge, "transcribe", transcribe)
    url = "/api/speech?engine=home_assistant"
    assert client.post(url, content=b"").json() == {"text": ""}
    assert client.post(url, content=b"audio").json() == {"text": "Turn on the lamp."}
    assert client.post(url, content=b"\0" * (speech.MAX_BYTES + 2)).status_code == 503
    assert sent == [b"audi"]  # whole samples only


def test_says_so_when_home_assistant_fails(client, monkeypatch):
    async def transcribe(audio):
        raise OSError("secret detail")

    monkeypatch.setattr(speech.bridge, "transcribe", transcribe)
    response = client.post("/api/speech?engine=home_assistant", content=b"hi")
    assert response.status_code == 503
    assert response.json() == {"error": "Home Assistant's speech-to-text did not answer. Please try again."}


def test_refuses_an_unknown_engine(client):
    assert client.post("/api/speech?engine=other", content=b"hi").status_code == 422


def test_home_assistant_gets_one_recording_per_person_and_a_few_in_all(monkeypatch):
    async def scenario():
        finish = asyncio.Event()
        running = []

        async def transcribe(audio):
            running.append(audio)
            await finish.wait()
            if audio == b"bad!":
                raise OSError("down")
            return "words"

        monkeypatch.setattr(speech.bridge, "transcribe", transcribe)
        send = speech.transcribe_with_home_assistant
        first = [asyncio.create_task(send(b"bad!" if n == 0 else b"ok", f"person{n}"))
                 for n in range(speech.MAX_AT_ONCE)]
        await asyncio.sleep(0)
        for person in ("person0", "someone else"):
            with pytest.raises(speech.TooBusy):
                await send(b"ok", person)
        assert len(running) == speech.MAX_AT_ONCE

        finish.set()
        await asyncio.gather(*first, return_exceptions=True)
        assert await send(b"ok", "person0") == "words"  # also after a failure
        assert not speech._speaking

    asyncio.run(scenario())


def test_the_page_hears_that_home_assistant_is_busy(client, monkeypatch):
    monkeypatch.setattr(speech, "_speaking", {OWNER})
    response = client.post("/api/speech?engine=home_assistant", content=b"hi")
    assert response.status_code == 429
    assert "another recording" in response.json()["error"]
