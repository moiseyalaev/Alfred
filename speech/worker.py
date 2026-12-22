"""Turns recorded speech into text. Started by backend/speech.py in its own environment.

Reads requests on stdin and answers each with one line of JSON on stdout. A request is a
line of JSON, {"bytes": n, "hints": "Porch light,Den"}, followed by n bytes of audio
(16 kHz, mono, 16-bit little-endian). Exits when stdin closes.
"""
import json
import os
import sys
from pathlib import Path

SAMPLE_RATE = 16000


def main(model_dir: Path) -> None:
    # The engine prints from native code, so keep the real stdout for answers only
    answers = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)

    def answer(**fields) -> None:
        answers.write(json.dumps(fields) + "\n")
        answers.flush()

    try:
        import numpy as np
        import sherpa_onnx

        recognizer = sherpa_onnx.OfflineRecognizer.from_qwen3_asr(
            conv_frontend=str(model_dir / "conv_frontend.onnx"),
            encoder=str(model_dir / "encoder.int8.onnx"),
            decoder=str(model_dir / "decoder.int8.onnx"),
            tokenizer=str(model_dir / "tokenizer"),
            num_threads=min(4, os.cpu_count() or 1),
        )
    except Exception as exc:
        answer(error=f"could not load the speech model: {exc}")
        return
    answer(ready=True)

    while line := sys.stdin.buffer.readline():
        request = json.loads(line)
        audio = sys.stdin.buffer.read(request["bytes"])
        try:
            stream = recognizer.create_stream()
            if request["hints"]:
                stream.set_option("hotwords", request["hints"])
            stream.accept_waveform(SAMPLE_RATE, np.frombuffer(audio, "<i2").astype(np.float32) / 32768)
            recognizer.decode_stream(stream)
            answer(text=stream.result.text.strip())
        except Exception as exc:
            answer(error=str(exc))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
