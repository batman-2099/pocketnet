import subprocess
import sys
import threading
import urllib.error
from contextlib import nullcontext
from io import BytesIO

import pytest

from pocketnet import bluetooth, commands, diagnostics, serial_terminal, wireless
from pocketnet.commands import CmdResult
from pocketnet.results import diagnostic_from_lines


@pytest.mark.parametrize("failure", ["first_get", "second_get", "set"])
def test_serial_setup_failure_closes_open_descriptor(monkeypatch, failure):
    closed = []
    calls = 0
    monkeypatch.setattr(serial_terminal.os, "open", lambda *_args: 37)
    monkeypatch.setattr(serial_terminal.os, "close", closed.append)

    def get_attrs(_fd):
        nonlocal calls
        calls += 1
        if failure == ("first_get" if calls == 1 else "second_get"):
            raise serial_terminal.termios.error("cannot get attributes")
        return [0, 0, 0, 0, 0, 0, [0] * 32]

    def set_attrs(*_args):
        raise serial_terminal.termios.error("cannot set attributes")

    monkeypatch.setattr(serial_terminal.termios, "tcgetattr", get_attrs)
    monkeypatch.setattr(serial_terminal.termios, "tcsetattr", set_attrs)
    with pytest.raises(serial_terminal.termios.error):
        serial_terminal.open_serial_device("/dev/test", "9600")
    assert closed == [37]


def test_command_timeout_preserves_partial_bytes(monkeypatch):
    def expire(*_args, **_kwargs):
        raise subprocess.TimeoutExpired(["tool"], 2, output=b"partial \xff\n")

    monkeypatch.setattr(commands.subprocess, "run", expire)
    assert commands.run_cmd(["tool"], 2) == CmdResult(124, "partial \ufffd\nTimed out after 2s")


@pytest.mark.parametrize("input_text", [None, "private password\n"])
@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("needs_kill", [False, True])
def test_scoped_commands_stop_and_reap(monkeypatch, cancelled, needs_kill, input_text):
    stop = threading.Event()
    actions = []

    class Process:
        returncode = None

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            assert self.returncode is not None

        def communicate(self, input=None, timeout=None):
            if "terminate" not in actions:
                assert input == input_text
                if cancelled:
                    stop.set()
                raise subprocess.TimeoutExpired(["tool"], timeout, output=b"partial")
            if needs_kill and "kill" not in actions:
                raise subprocess.TimeoutExpired(["tool"], timeout, output=b"partial")
            actions.append("reap")
            self.returncode = -9 if needs_kill else -15
            return "partial\n", None

        def terminate(self):
            actions.append("terminate")

        def kill(self):
            actions.append("kill")

        def poll(self):
            return self.returncode

    monkeypatch.setattr(commands.subprocess, "Popen", lambda *_a, **_k: Process())
    ticks = iter([0.0, 0.1, 2.0])
    monkeypatch.setattr(commands.time, "monotonic", lambda: next(ticks))
    with commands.cancellation_scope(stop):
        result = commands.run_cmd(["tool"], timeout=1, input_text=input_text)
    assert result.returncode == (130 if cancelled else 124)
    assert result.output.startswith("partial\n")
    assert actions == (["terminate", "kill", "reap"] if needs_kill else ["terminate", "reap"])


def test_cancelled_scope_never_starts_commands_and_resets(monkeypatch):
    calls = []
    stop = threading.Event()
    stop.set()

    def run(cmd, **_kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "outside\n")

    monkeypatch.setattr(commands.subprocess, "run", run)
    monkeypatch.setattr(commands.subprocess, "Popen", lambda *_a, **_k: pytest.fail("cancelled command launched"))
    with commands.cancellation_scope(stop):
        assert commands.run_cmd(["tool"]).returncode == 130
        with commands.cancellation_scope(threading.Event()):
            pass
        assert commands.run_cmd(["tool"]).returncode == 130
    assert commands.run_cmd(["tool"]).output == "outside"
    assert calls == [["tool"]]


def test_scoped_success_keeps_command_result_contract():
    with commands.cancellation_scope(threading.Event()):
        result = commands.run_cmd([sys.executable, "-c", "print('success')"], timeout=5)
    assert result == CmdResult(0, "success")


@pytest.mark.parametrize("check,args", [
    (diagnostics.ping_test, ("example.com",)),
    (diagnostics.iperf3_client_test, ("example.com",)),
    (diagnostics.ethtool_status, ("eth0",)),
    (diagnostics.speedtest_cli_test, ()),
    (diagnostics.trace_route, ("example.com",)),
    (diagnostics.netbird_control, ("status",)),
    (diagnostics.ttyd_control, ("status",)),
    (diagnostics.wifi_status, ()),
    (diagnostics.dns_lookup, ("example.com",)),
    (diagnostics.reverse_dns_lookup, ("192.0.2.1",)),
    (diagnostics.quick_check, ("example.com",)),
    (bluetooth.bluetooth_status_lines, ()),
    (wireless.wifi_join_network, ("error network", "")),
])
@pytest.mark.parametrize("returncode,expected", [(0, "ok"), (1, "error")])
def test_tool_status_uses_exit_code_not_output_words(monkeypatch, check, args, returncode, expected):
    monkeypatch.setattr(diagnostics, "default_gateway", lambda: "192.0.2.1")
    monkeypatch.setattr(diagnostics, "default_interface", lambda: "eth0")
    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", lambda *_a: [(2, 1, 6, "", ("192.0.2.1", 0))])
    monkeypatch.setattr(diagnostics.socket, "gethostbyaddr", lambda *_a: ("error.example", [], ["192.0.2.1"]))
    monkeypatch.setattr(diagnostics.Path, "read_text", lambda *_a, **_k: "")
    for module in (diagnostics, wireless, bluetooth):
        monkeypatch.setattr(module, "command_exists", lambda _name: True)
        monkeypatch.setattr(module, "run_cmd", lambda *_a, **_k: CmdResult(returncode, "0 errors; failed packets: 0"))
    assert diagnostic_from_lines("Check", check(*args)).status == expected


@pytest.mark.parametrize("status", [200, 404, 500])
def test_http_status_is_explicit_and_error_response_closed(monkeypatch, status):
    body = BytesIO(b"body")

    def urlopen(request, timeout):
        if status >= 400:
            raise urllib.error.HTTPError(request.full_url, status, "Response", {"server": "error-test"}, body)
        response = type("Response", (), {"status": status, "url": request.full_url, "headers": {"server": "error-test"}})()
        return nullcontext(response)

    monkeypatch.setattr(diagnostics.urllib.request, "urlopen", urlopen)
    lines = diagnostics.http_check("https://example.com/error")
    assert diagnostic_from_lines("HTTP", lines).status == ("ok" if status == 200 else "error")
    assert f"Status: {status}" in lines
    if status >= 400:
        assert body.closed


@pytest.mark.parametrize("check,args", [
    (diagnostics.http_check, ("file:///etc/passwd",)),
    (diagnostics.http_check, ("https://",)),
    (diagnostics.tcp_port_check, ("localhost", "abc")),
    (diagnostics.lan_scan, ("invalid",)),
    (diagnostics.lan_scan, ("192.0.2.0/16",)),
    (diagnostics.lan_scan, ("::1/128",)),
    (wireless.wifi_join_network, ("", "")),
])
def test_invalid_input_reports_error(check, args):
    assert diagnostic_from_lines("Check", check(*args)).status == "error"


def test_nmcli_escaping_and_ssid_spaces_survive_scan_signal_join(monkeypatch):
    ssid = " Lab:back\\ "
    escaped = ssid.replace("\\", "\\\\").replace(":", "\\:")
    calls = []

    def run(cmd, **_kwargs):
        calls.append(cmd)
        if "IN-USE,SSID,BSSID,CHAN,RATE,SIGNAL,SECURITY,DEVICE" in cmd:
            return CmdResult(0, f"*:{escaped}:aa\\:bb:6:54 Mbit/s:75:WPA2:wlan0")
        if "ACTIVE,SSID,SIGNAL,CHAN,RATE,SECURITY,DEVICE" in cmd:
            return CmdResult(0, f"yes:{escaped}:75:6:54 Mbit/s:WPA2:wlan0")
        return CmdResult(0, "connected")

    monkeypatch.setattr(wireless, "command_exists", lambda _name: True)
    monkeypatch.setattr(wireless, "run_cmd", run)
    _, networks = wireless.scan_wifi_networks()
    assert networks[0]["ssid"] == ssid
    assert networks[0]["bssid"] == "aa:bb"
    assert wireless.wifi_signal_sample()["ssid"] == ssid
    assert wireless.ap_signal_sample_from_networks(networks, ssid)["ssid"] == ssid
    assert wireless.ap_signal_sample_from_networks(networks, ssid.strip()) is None
    wireless.wifi_join_network(ssid, "")
    assert ["nmcli", "dev", "wifi", "connect", ssid] in calls
    assert wireless._split_nmcli_fields(r"trailing\\:next") == ["trailing\\", "next"]


def test_disconnected_signal_does_not_use_neighbor_or_proc(monkeypatch):
    monkeypatch.setattr(wireless, "command_exists", lambda _name: True)
    monkeypatch.setattr(wireless, "run_cmd", lambda *_a, **_k: CmdResult(0, "no:neighbor:99:6:54 Mbit/s:WPA2:wlan0"))
    monkeypatch.setattr(wireless.Path, "read_text", lambda *_a, **_k: pytest.fail("disconnected nmcli fell back to proc"))
    assert wireless.wifi_signal_sample() is None


def test_iw_scan_preserves_ssid_spaces(monkeypatch):
    monkeypatch.setattr(wireless, "command_exists", lambda name: name == "iw")
    monkeypatch.setattr(wireless, "run_cmd", lambda *_a, **_k: CmdResult(0, "BSS aa:bb:cc:dd:ee:ff(on wlan0)\n\tSSID:  Lab \n\tsignal: -60 dBm\n\tRSN:"))
    _, networks = wireless.scan_wifi_networks("wlan0")
    assert networks[0]["ssid"] == " Lab "
    assert networks[0]["security"] == "WPA2/RSN"


def test_lan_neighbors_exclude_unresolved_entries(monkeypatch):
    monkeypatch.setattr(diagnostics, "ping_once", lambda *_args: False)
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "run_cmd", lambda *_a, **_k: CmdResult(0, "\n".join([
        "192.0.2.1 dev eth0 FAILED", "192.0.2.2 dev eth0 INCOMPLETE",
        "192.0.2.3 dev eth0 lladdr aa:bb:cc:dd:ee:ff STALE", "198.51.100.1 dev eth0 REACHABLE",
    ])))
    _, hosts = diagnostics.scan_lan_hosts("192.0.2.0/29")
    assert hosts == ["192.0.2.3"]


def test_lan_threads_inherit_cancellation(monkeypatch):
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(commands.subprocess, "Popen", lambda *_a, **_k: pytest.fail("cancelled ping launched"))
    monkeypatch.setattr(commands.subprocess, "run", lambda *_a, **_k: pytest.fail("context lost in scan thread"))
    with commands.cancellation_scope(stop):
        _, hosts = diagnostics.scan_lan_hosts("192.0.2.0/30")
    assert hosts == []


@pytest.mark.parametrize("returncode,output,expected", [
    (1, "Management: Connected\nSignal: Connected", None),
    (0, "Daemon: running\nUpdate: available", None),
    (0, "Management: Connected\nSignal: Disconnected", None),
    (0, "Management: Connected", None),
    (0, "Management: Connected\nSignal: Connected", "down"),
    (0, "Management: Disconnected\nSignal: Disconnected", "up"),
])
def test_netbird_toggle_requires_unambiguous_successful_status(monkeypatch, returncode, output, expected):
    calls = []

    def run(cmd, **_kwargs):
        calls.append(cmd)
        return CmdResult(returncode, output)

    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "run_cmd", run)
    lines = diagnostics.netbird_control("toggle")
    assert diagnostics.netbird_status_is_connected(output) is ("Management: Connected\nSignal: Connected" == output)
    if expected is None:
        assert calls == [["netbird", "status"]]
        assert diagnostic_from_lines("NetBird", lines).status == "error"
    else:
        assert calls == [["netbird", "status"], ["netbird", expected], ["netbird", "status"]]


def test_bluetooth_discovery_does_not_change_pairing_policy():
    assert bluetooth.bluetoothctl_preamble_commands() == ["power on", "scan on"]


def test_port_limit_counts_unique_ports_and_rejects_overflow():
    limit = diagnostics.MAX_TCP_PORTS
    expected = list(range(1, limit + 1))
    assert diagnostics.parse_ports(f"1-{limit}") == expected
    assert diagnostics.parse_ports(f"1-{limit},2-{limit},1") == expected
    with pytest.raises(ValueError, match="Too many ports"):
        diagnostics.parse_ports(f"1-{limit + 1}")
    with pytest.raises(ValueError, match="Too many ports"):
        diagnostics.parse_ports(f"1-{limit},{limit + 1}")


def test_optional_missing_tools_are_warning_not_word_guesses(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_path", lambda name: f"/error/path/{name}")
    assert diagnostic_from_lines("Tools", diagnostics.installed_tools()).status == "ok"
    monkeypatch.setattr(diagnostics, "command_path", lambda _name: None)
    assert diagnostic_from_lines("Tools", diagnostics.installed_tools()).status == "warn"


def test_health_reports_unreadable_ttyd_unit_without_crashing(monkeypatch):
    from io import StringIO

    def read_text(path, **kwargs):
        if path.name == "pocketnet-ttyd.service":
            raise PermissionError("unit is private")
        return "3600 0" if path.name == "uptime" else "50000"

    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: False)
    monkeypatch.setattr(diagnostics, "command_path", lambda _name: None)
    monkeypatch.setattr(diagnostics.Path, "exists", lambda path: path.name == "pocketnet-ttyd.service")
    monkeypatch.setattr(diagnostics.Path, "read_text", read_text)
    monkeypatch.setattr(diagnostics.Path, "open", lambda *_args, **_kwargs: StringIO("MemTotal: 100 kB\nMemAvailable: 50 kB\n"))
    lines = diagnostics.health_check()
    assert diagnostic_from_lines("Health", lines).status == "warn"
    assert any("unit is private" in line for line in lines)


def test_ttyd_status_does_not_expose_web_credentials(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "run_cmd", lambda *_args, **_kwargs: CmdResult(
        0, "Active: active (running)\n123 /usr/bin/ttyd -c pt:private-secret /bin/bash\n"
    ))
    output = "\n".join(diagnostics.ttyd_control("status"))
    assert "private-secret" not in output
    assert "Active: active (running)" in output
