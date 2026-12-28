"""Installs Alfred's optional parts: the simulator and local speech recognition.

Each gets a virtual environment of its own. `just`, the Docker image and the Home Assistant app
all install them with this, so they get the same thing. Uses only the standard library.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

APP = Path(__file__).resolve().parent
SPEECH_MODEL = APP / "speech/model"
FOLDERS = {"simulator": APP / ".venv-sim", "speech": APP / ".venv-speech"}
# Put before a command. When memory runs out, Linux then ends that command, not Alfred or something else in the
# home. Elsewhere it does nothing. Everything the command starts inherits it.
FIRST_TO_GO = ("/bin/sh", "-c", '{ echo 1000 > /proc/self/oom_score_adj; } 2>/dev/null; exec "$@"', "sh")
SIMULATOR_PYTHON = "3.14"  # what the current Home Assistant needs


def _requirements(name: str) -> Path:
    return APP / name / "requirements.txt"


def _receipt(folder: Path) -> Path:
    # Beside the folder, not in it: on Home Assistant the packages can write there, and we are root
    return folder.with_name(folder.name + ".installed")


def is_current(name: str, folder: Path) -> bool:
    """Whether this version of the app's requirements are what is installed there."""
    receipt = _receipt(folder)
    wanted = hashlib.sha256(_requirements(name).read_bytes()).hexdigest()
    return folder.is_dir() and receipt.is_file() and receipt.read_text() == wanted


def install(name: str, folder: Path, model: Path = SPEECH_MODEL, user: Optional[int] = None) -> None:
    """Install or update an extra. A failure raises, and leaves what was there before.

    user: do it as this user id, which must be able to write the model's folder; needs root.
    """
    partial = folder.with_name(folder.name + ".partial")
    options: dict = {}
    if user is not None:
        # These are hundreds of packages from the internet: no tokens in reach, and not as root
        options = {"env": {"PATH": os.environ["PATH"], "HOME": "/tmp"},
                   "user": user, "group": user, "extra_groups": [], "cwd": "/"}

    def do(*command: str | Path) -> None:
        subprocess.run([*FIRST_TO_GO, *command], check=True, **options)

    shutil.rmtree(partial, ignore_errors=True)
    try:
        partial.mkdir()
        if user is not None:
            os.chown(partial, user, user)
        version = SIMULATOR_PYTHON if name == "simulator" else f"{sys.version_info.major}.{sys.version_info.minor}"
        python = partial / "bin/python"
        if uv := shutil.which("uv"):  # it can download a Python that is missing here
            do(uv, "venv", "--quiet", "--allow-existing", "--python", version, partial)
            do(uv, "pip", "install", "--quiet", "--python", python, "-r", _requirements(name))
        else:
            do(shutil.which(f"python{version}") or f"python{version}", "-m", "venv", partial)
            do(python, "-m", "pip", "install", "--quiet", "--no-cache-dir", "-r", _requirements(name))
        if name == "speech":
            do(python, APP / "speech/download_model.py", model)
        _receipt(folder).unlink(missing_ok=True)
        shutil.rmtree(folder, ignore_errors=True)
        partial.rename(folder)
        _receipt(folder).write_text(hashlib.sha256(_requirements(name).read_bytes()).hexdigest())
    finally:
        shutil.rmtree(partial, ignore_errors=True)


def remove(folder: Path) -> None:
    _receipt(folder).unlink(missing_ok=True)
    shutil.rmtree(folder, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=[*FOLDERS, "update"], help="what to install; update: refresh what is installed")
    name = parser.parse_args().name
    for extra in [e for e in FOLDERS if FOLDERS[e].is_dir()] if name == "update" else [name]:
        if name != "update" or not is_current(extra, FOLDERS[extra]):
            print(f"→ Installing: {extra}", flush=True)
            install(extra, FOLDERS[extra])
            print(f"✓ Installed: {extra}. Restart the app to use it.")


if __name__ == "__main__":
    main()
