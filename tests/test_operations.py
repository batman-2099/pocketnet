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


@pytest.mark.parametrize("output", [b"partial \xff output\n", b""])
def test_update_timeouts_keep_partial_output(monkeypatch, tmp_path, output):
    (tmp_path / ".git").mkdir()
    git = tmp_path / "git"
    git.write_text(f"#!{sys.executable}\nimport os, time\n"
                   f"os.write(1, {output!r})\ntime.sleep(30)\n")
    git.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    rc, lines = updates.git_pull(tmp_path, timeout=1)
    assert rc == 124
    text = "\n".join(lines)
    assert ("partial \ufffd output" if output else "Timed out") in text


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


def test_serial_clears_hardware_flow_control_and_restores_original_attributes():
    import termios
    from pocketnet.serial_terminal import open_serial_device, close_serial_device

    if not hasattr(termios, "CRTSCTS"):
        pytest.skip("platform has no hardware flow-control flag")
    master, slave = os.openpty()
    fd = None
    try:
        attrs = termios.tcgetattr(slave)
        attrs[2] |= termios.CRTSCTS
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        original = termios.tcgetattr(slave)
        assert original[2] & termios.CRTSCTS
        fd, saved = open_serial_device(os.ttyname(slave), "9600")
        assert saved == original
        assert not termios.tcgetattr(fd)[2] & termios.CRTSCTS
        close_serial_device(fd, saved)
        fd = None
        assert termios.tcgetattr(slave) == original
    finally:
        if fd is not None:
            close_serial_device(fd, saved)
        os.close(slave)
        os.close(master)
