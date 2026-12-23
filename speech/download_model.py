"""Downloads the speech model (about 880 MB) into the folder given. Does nothing if it is there."""
import hashlib
import shutil
import ssl
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import certifi

# For another model, also change the folder names in extras.py and start.py: an existing folder is kept
URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-qwen3-asr-0.6B-int8-2026-03-25.tar.bz2"
)
SHA256 = "393f8a14e2f5fb96746aaab342997a40641001fbd5bf9592a080a8329178ee96"


def main(folder: Path) -> None:
    if folder.is_dir():
        print("Speech model is already downloaded")
        return
    # Python from python.org on a Mac has no certificates of its own
    context = ssl.create_default_context()
    context.load_verify_locations(certifi.where())

    # Unpacked beside its final place and moved at the end, so a broken download is never used
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".download-") as tmp:
        archive, digest, done = Path(tmp, "model.tar.bz2"), hashlib.sha256(), 0
        with urllib.request.urlopen(URL, context=context, timeout=60) as response, archive.open("wb") as out:
            total = int(response.headers["Content-Length"])
            while chunk := response.read(1 << 20):
                out.write(chunk)
                digest.update(chunk)
                if (done * 10 // total) != ((done + len(chunk)) * 10 // total):
                    print(f"Downloading the speech model: {(done + len(chunk)) * 100 // total}%", flush=True)
                done += len(chunk)
        if digest.hexdigest() != SHA256:
            sys.exit("The speech model did not download correctly. Please try again.")
        print("Unpacking...", flush=True)
        with tarfile.open(archive) as tar:
            tar.extractall(tmp, filter="data")
        unpacked = next(path for path in Path(tmp).iterdir() if path.is_dir())
        shutil.rmtree(unpacked / "test_wavs", ignore_errors=True)
        unpacked.rename(folder)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
