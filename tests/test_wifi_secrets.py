import sys
import threading
from contextlib import nullcontext

import pytest

from pocketnet import commands, wireless
from pocketnet.commands import CmdResult
from pocketnet.results import diagnostic_from_lines


def test_missing_nmcli_reports_setup_without_connecting(monkeypatch):
    monkeypatch.setattr(wireless, "command_exists", lambda name: False)
    monkeypatch.setattr(wireless, "run_cmd", lambda *_a, **_k: pytest.fail("missing nmcli launched command"))
    monkeypatch.setattr(wireless, "now_stamp", lambda: "now")
    lines = wireless.wifi_join_network("Lab", "private password")
    assert lines == wireless.wifi_join_missing_text()
    assert diagnostic_from_lines("Wi-Fi Join", lines).status == "error"
    assert "sudo apt install network-manager" in "\n".join(lines)
    assert "private password" not in "\n".join(lines)


@pytest.mark.parametrize("hidden", [False, True])
def test_wifi_join_hidden_is_explicit_and_preserves_visible_calls(monkeypatch, hidden):
    calls = []
    monkeypatch.setattr(wireless, "command_exists", lambda _name: True)
    monkeypatch.setattr(wireless, "run_cmd", lambda cmd, **_kwargs: calls.append(cmd) or CmdResult(0, "connected"))
    options = {"hidden": True} if hidden else {}
    lines = wireless.wifi_join_network("Private network", "", "wlan0", **options)
    connect = next(cmd for cmd in calls if "connect" in cmd)
    expected = ["nmcli", "dev", "wifi", "connect", "Private network", "ifname", "wlan0"]
    assert connect == expected + (["hidden", "yes"] if hidden else [])
    assert diagnostic_from_lines("Wi-Fi Join", lines).status == "ok"


@pytest.mark.parametrize("retry_sudo", [False, True])
@pytest.mark.parametrize("returncode", [0, 1, 124, 130])
def test_wifi_password_uses_stdin_and_never_argv_or_output(monkeypatch, retry_sudo, returncode):
    password = " private:pa\\ss 'word' "
    ssid = " Lab:back\\ "
    calls = []

    def run(cmd, timeout, **kwargs):
        calls.append((cmd, timeout, kwargs))
        if "connect" in cmd:
            assert password not in cmd
            assert "password" not in cmd
            assert "--ask" in cmd and "--show-secrets" not in cmd
            assert cmd[cmd.index("connect") + 1] == ssid
            assert cmd[-2:] == ["ifname", "wlan0"]
            assert timeout == 45
            assert kwargs == {"input_text": password + "\n"}
            if retry_sudo and cmd[0] != "sudo":
                return CmdResult(1, "Not authorized to control networking")
            return CmdResult(returncode, f"Connection reply: {password} (secret)")
        assert not kwargs
        return CmdResult(0, f"State: {password} (secret)")

    monkeypatch.setattr(wireless, "command_exists", lambda _name: True)
    monkeypatch.setattr(wireless.os, "geteuid", lambda: 1000)
    monkeypatch.setattr(wireless, "run_cmd", run)
    lines = wireless.wifi_join_network(ssid, password, " wlan0 ")
    assert password not in "\n".join(lines)
    assert "********" in "\n".join(lines)
    assert diagnostic_from_lines("Wi-Fi Join", lines).status == ("ok" if returncode == 0 else "error")
    connects = [cmd for cmd, _, _ in calls if "connect" in cmd]
    assert len(connects) == (2 if retry_sudo else 1)
    if retry_sudo:
        assert connects[1] == ["sudo", "-n"] + connects[0]


@pytest.mark.parametrize("password", ["one\ntwo", "one\rtwo", "one\x00two", "one\ttwo", "one\x1btwo", "one\x7ftwo"])
def test_wifi_rejects_readline_control_characters_before_running(monkeypatch, password):
    monkeypatch.setattr(wireless, "run_cmd", lambda *_a, **_k: pytest.fail("invalid password launched command"))
    lines = wireless.wifi_join_network("Network", password)
    assert diagnostic_from_lines("Wi-Fi Join", lines).status == "error"
    assert "control characters" in "\n".join(lines)
    assert password not in "\n".join(lines)


@pytest.mark.parametrize("scoped", [False, True])
def test_command_stdin_is_delivered_once_with_eof(scoped):
    context = commands.cancellation_scope(threading.Event()) if scoped else nullcontext()
    # The delay exercises repeated communicate timeouts in the worker path.
    script = "import sys,time; data=sys.stdin.read(); time.sleep(0.25); print(repr(data))"
    with context:
        result = commands.run_cmd([sys.executable, "-c", script], timeout=5, input_text=" private password \n")
    assert result == CmdResult(0, repr(" private password \n"))
