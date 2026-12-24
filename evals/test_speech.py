"""Speech through Home Assistant's own speech-to-text, for pages that have no recognition themselves."""


def test_home_assistant_turns_speech_into_text(sandbox):
    assert sandbox.app.get("/api/speech").json()["home_assistant"] is True

    def heard(audio: bytes) -> dict:
        response = sandbox.app.post("/api/speech", params={"engine": "home_assistant"}, content=audio)
        response.raise_for_status()
        return response.json()

    assert heard(b"\x01\x02" * 16000) == {"text": "turn off the desk lamp"}
    assert heard(bytes(32000)) == {"text": ""}  # silence is not a failure
