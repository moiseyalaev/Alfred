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


def test_starts_only_the_service_that_ended_again(monkeypatch, tmp_path, capsys):
    """The bridge is killed after it ran for a while. The backend goes on, and what ends at once ends the app."""
    started, now = [], [0.0]

    class Running(Service):
        def __init__(self, command, cwd, env):
            started.append("bridge" if command[0] == launch.BRIDGE else "backend")
            self.ends = {1: (100, -9), 3: (110, 1)}.get(len(started), (float("inf"), None))

        def poll(self):
            return self.ends[1] if now[0] >= self.ends[0] else None

    monkeypatch.setattr(launch.subprocess, "Popen", Running)
    monkeypatch.setattr(launch, "_wait_for_bridge", Mock())
    monkeypatch.setattr(launch.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(launch.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert launch.run({}) == 1
    assert started == ["bridge", "backend", "bridge"]
    said = capsys.readouterr().out
    assert "memory ran out" in said and "soon after its start (exit code 1)" in said


def test_keeps_trying_while_memory_is_short(monkeypatch, capsys):
    """The backend is killed 10 seconds after each start, until memory is back. The bridge isn't started again."""
    started, now = [], [0.0]

    class Running(Service):
        def __init__(self, command, cwd, env):
            self.name, self.born = "bridge" if command[0] == launch.BRIDGE else "backend", now[0]
            started.append((self.name, now[0]))

        def poll(self):
            if self.name == "bridge" or now[0] < self.born + 10:
                return None
            return -9 if len(started) < 8 else 1

    monkeypatch.setattr(launch.subprocess, "Popen", Running)
    monkeypatch.setattr(launch, "_wait_for_bridge", Mock())
    monkeypatch.setattr(launch.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(launch.time, "sleep", lambda seconds: now.__setitem__(0, now[0] + seconds))
    assert launch.run({}) == 1
    assert [name for name, _ in started] == ["bridge"] + ["backend"] * 7
    times = [at for _, at in started[1:]]
    assert [round(b - a - 10) for a, b in zip(times, times[1:])] == [5, 15, 30, 60, 60, 60]
    assert "Trying again in 60 seconds" in capsys.readouterr().out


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


@pytest.mark.skipif(not os.path.exists("/proc/self/oom_score_adj"), reason="Linux only")
def test_optional_parts_end_before_alfred_when_memory_runs_out():
    read = "import subprocess; print(subprocess.check_output(['cat', '/proc/self/oom_score_adj'], text=True))"
    for user in [{}, {"user": 65534}] if os.geteuid() == 0 else [{}]:
        done = subprocess.run([*extras.FIRST_TO_GO, "python3", "-c", read], capture_output=True, text=True, cwd="/", **user)
        assert (done.stdout.strip(), done.stderr) == ("1000", "")


def test_installs_run_as_the_first_to_go(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(extras.subprocess, "run", run)
    extras.install("simulator", tmp_path / "sim")
    assert run.call_args_list and all(call.args[0][:4] == [*extras.FIRST_TO_GO] for call in run.call_args_list)
