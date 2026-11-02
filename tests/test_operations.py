import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from pocketnet import updates


@pytest.mark.parametrize("original", [
    ["python3", "-m", "pocketnet", "--theme", "mono"],
    ["python3", "-X", "utf8", "/opt/pocketnet/pocketnet.py", "--check", "config"],
    ["/opt/venv/bin/python", "/opt/venv/bin/pocketnet", "--config", "custom.json"],
])
def test_restart_retains_invocation_arguments_and_environment(monkeypatch, original):
    monkeypatch.setattr(sys, "orig_argv", original)
    monkeypatch.setenv("PYTHONPATH", "/opt/pocketnet-imports")
    calls = []
    monkeypatch.setattr(updates.os, "execv", lambda executable, argv: calls.append(
        (executable, argv, os.environ["PYTHONPATH"])))
    updates.restart_process()
    assert calls == [(sys.executable, [sys.executable, *original[1:]], "/opt/pocketnet-imports")]


def test_reboot_waits_for_acceptance_and_falls_back_on_failure():
    calls = []

    def popen(command):
        calls.append(command)
        return SimpleNamespace(wait=lambda: 1 if command[0] == "systemctl" else 0)

    assert updates.request_reboot(popen) == (True, "sudo reboot")
    assert calls == [["systemctl", "reboot"], ["sudo", "reboot"]]


def test_reboot_reports_each_missing_or_rejected_command():
    calls = []

    def popen(command):
        calls.append(command)
        if command[0] == "systemctl":
            raise FileNotFoundError("not installed")
        if command[0] == "sudo":
            raise PermissionError("permission denied")
        return SimpleNamespace(wait=lambda: 5)

    ok, message = updates.request_reboot(popen)
    assert not ok
    assert len(calls) == 3
    assert "systemctl reboot failed: not installed" in message
    assert "sudo reboot failed: permission denied" in message
    assert "reboot exited with status 5" in message


@pytest.mark.parametrize("helper", [updates.git_pull, updates.run_install_script])
@pytest.mark.parametrize("output", [b"partial \xff output\n", "partial output\n", None])
def test_update_timeouts_keep_partial_output(monkeypatch, tmp_path, helper, output):
    (tmp_path / ".git").mkdir()
    (tmp_path / "install.sh").touch()

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], kwargs["timeout"], output=output)

    monkeypatch.setattr(updates.subprocess, "run", timeout)
    rc, lines = helper(tmp_path, timeout=3)
    assert rc == 124
    text = "\n".join(lines)
    assert ("Timed out after 3s" if output is None else "partial") in text
    if isinstance(output, bytes):
        assert "\ufffd" in text


def test_git_pull_obeys_worker_cancellation(monkeypatch, tmp_path):
    from threading import Event
    from pocketnet.commands import cancellation_scope

    (tmp_path / ".git").mkdir()
    stop_event = Event()
    stop_event.set()

    def unexpected_spawn(*args, **kwargs):
        pytest.fail("cancelled update must not start git")

    monkeypatch.setattr(subprocess, "Popen", unexpected_spawn)
    with cancellation_scope(stop_event):
        rc, lines = updates.git_pull(tmp_path)
    assert rc == 130
    assert "Command cancelled" in "\n".join(lines)
