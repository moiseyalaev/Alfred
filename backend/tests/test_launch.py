"""launch.py and extras.py, which every way to run the app shares."""
import os
import subprocess
from unittest.mock import Mock

import pytest

import extras
import launch


class Service:
    """Stands in for a started process that has already stopped."""
    commands: list = []

    def __init__(self, command, cwd, env):
        self.commands.append(([str(part) for part in command], env))

    def poll(self):
        return 1

    def terminate(self):
        pass

    def wait(self, timeout):
        pass


@pytest.fixture
def started(monkeypatch):
    monkeypatch.setattr(launch.subprocess, "Popen", Service)
    monkeypatch.setattr(Service, "commands", [])
    for name in ("APP_HOST", "APP_PORT", "BRIDGE_PORT", "BRIDGE_HOST", "TRUSTED_PEER"):
        monkeypatch.delenv(name, raising=False)
    return Service.commands


def test_only_this_computer_gets_in_by_default(started):
    launch.run({})
    bridge, backend = started
    assert backend[0][backend[0].index("--host") + 1] == "127.0.0.1"
    assert bridge[1]["BRIDGE_HOST"] == "127.0.0.1"


def test_the_bridge_is_never_opened_to_others(started):
    launch.run({"APP_HOST": "0.0.0.0", "BRIDGE_HOST": "0.0.0.0", "BRIDGE_PORT": "9", "BRIDGE_URL": "http://elsewhere"})
    for _, env in started:
        assert env["BRIDGE_HOST"] == "127.0.0.1" and env["BRIDGE_URL"] == "http://127.0.0.1:9"


def test_proxy_headers_cannot_replace_the_trusted_address(started):
    launch.run({"TRUSTED_PEER": "172.30.32.2"})
    assert "--no-proxy-headers" in started[1][0]


@pytest.fixture
def commands(monkeypatch):
    """The commands an install would run."""
    calls = []
    monkeypatch.setattr(extras.subprocess, "run", lambda command, check, **options: calls.append(options))
    return calls


def test_a_failed_update_keeps_the_old_one(tmp_path, commands, monkeypatch):
    folder = tmp_path / "speech"
    extras.install("speech", folder)
    assert extras.is_current("speech", folder)
    (folder / "old").touch()

    monkeypatch.setattr(extras.subprocess, "run", Mock(side_effect=subprocess.CalledProcessError(1, "pip")))
    with pytest.raises(subprocess.CalledProcessError):
        extras.install("speech", folder)
    assert (folder / "old").exists() and not (tmp_path / "speech.partial").exists()


def test_new_requirements_make_an_install_outdated(tmp_path, commands, monkeypatch):
    extras.install("simulator", tmp_path / "sim")
    assert extras.is_current("simulator", tmp_path / "sim")
    monkeypatch.setattr(extras, "_requirements", lambda _: extras.APP / "speech/requirements.txt")
    assert not extras.is_current("simulator", tmp_path / "sim")


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can switch users")
def test_installs_for_another_user_see_no_secrets(tmp_path, commands, monkeypatch):
    monkeypatch.setenv("SUPERVISOR_TOKEN", "secret")
    extras.install("speech", tmp_path / "speech", tmp_path / "model", user=65534)
    assert len(commands) == 3
    for options in commands:
        assert options["user"] == 65534 and "SUPERVISOR_TOKEN" not in options["env"]
