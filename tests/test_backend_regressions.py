import os
from pathlib import Path
import signal
import sys
import threading
import time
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


def test_command_timeout_preserves_partial_bytes():
    script = "import os,time; os.write(1, b'partial \\xff\\n'); time.sleep(10)"
    result = commands.run_cmd([sys.executable, "-c", script], timeout=1)
    assert result == CmdResult(124, "partial \ufffd\nTimed out after 1s")


@pytest.mark.parametrize("cancelled", [False, True])
@pytest.mark.parametrize("ignore_term,redirect", [(False, False), (True, False), (True, True)])
def test_commands_stop_descendants(tmp_path, cancelled, ignore_term, redirect):
    ready = tmp_path / "child.pid"
    child = (
        "import os,signal,time; from pathlib import Path; "
        + ("signal.signal(signal.SIGTERM, signal.SIG_IGN); " if ignore_term else "")
        + f"print('child ready', flush=True); Path({str(ready)!r}).write_text(str(os.getpid())); time.sleep(10)"
    )
    streams = ", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL" if redirect else ""
    parent = f"import subprocess,sys,time; subprocess.Popen([sys.executable,'-c',{child!r}]{streams}); time.sleep(10)"
    stop = threading.Event()

    def cancel_when_ready():
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                if ready.read_text():
                    break
            except FileNotFoundError:
                pass
            time.sleep(0.01)
        stop.set()

    thread = threading.Thread(target=cancel_when_ready) if cancelled else None
    if thread:
        thread.start()
    started = time.monotonic()
    try:
        with commands.cancellation_scope(stop) if cancelled else nullcontext():
            result = commands.run_cmd([sys.executable, "-c", parent], timeout=6 if cancelled else 1)
        assert time.monotonic() - started < 5
        assert result.returncode == (130 if cancelled else 124)
        assert ("child ready" in result.output) == (not redirect)
        pid = int(ready.read_text())
        deadline = time.monotonic() + 1
        while True:
            try:
                if Path(f"/proc/{pid}/stat").read_text().split()[2] == "Z":
                    break
            except (FileNotFoundError, ProcessLookupError):
                break
            assert time.monotonic() < deadline, "descendant still running"
            time.sleep(0.01)
    finally:
        if thread:
            thread.join(timeout=6)
        if ready.exists():
            try:
                os.kill(int(ready.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_cancelled_scope_never_starts_commands_and_resets(monkeypatch):
    stop = threading.Event()
    stop.set()
    with monkeypatch.context() as patch:
        patch.setattr(commands.subprocess, "Popen", lambda *_a, **_k: pytest.fail("cancelled command launched"))
        with commands.cancellation_scope(stop):
            assert commands.run_cmd(["tool"]).returncode == 130
            with commands.cancellation_scope(threading.Event()):
                pass
            assert commands.run_cmd(["tool"]).returncode == 130
    assert commands.run_cmd([sys.executable, "-c", "print('outside')"]).output == "outside"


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
    (diagnostics.reverse_dns_lookup, ("192.0.2.1",)),
    (diagnostics.quick_check, ("example.com",)),
    (bluetooth.bluetooth_status_lines, ()),
    (wireless.wifi_join_network, ("error network", "")),
])
@pytest.mark.parametrize("returncode,expected", [(0, "ok"), (1, "error")])
def test_tool_status_uses_exit_code_not_output_words(monkeypatch, check, args, returncode, expected):
    monkeypatch.setattr(diagnostics, "_default_route", lambda: ("192.0.2.1", "eth0"))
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

    monkeypatch.setattr(diagnostics.urllib.request.OpenerDirector, "open", staticmethod(urlopen))
    lines = diagnostics.http_check("https://example.com/error")
    assert diagnostic_from_lines("HTTP", lines).status == ("ok" if status == 200 else "error")
    assert f"Status: {status}" in lines
    if status >= 400:
        assert body.closed


@pytest.mark.parametrize("location,expected", [
    ("https://example.test/done", "ok"),
    ("ftp://user:secret@example.test/file", "error"),
    ("file:///tmp/private", "error"),
    ("/loop", "error"),
])
def test_http_redirect_policy_and_privacy(monkeypatch, location, expected):
    from urllib.request import HTTPHandler, HTTPSHandler, FTPHandler
    from urllib.response import addinfourl

    calls = []

    def respond(self, request):
        calls.append(request.full_url)
        redirect = request.type == "http"
        headers = {"location": location + "?token=hidden#private"} if redirect else {}
        response = addinfourl(BytesIO(), headers, request.full_url, 302 if redirect else 200)
        response.msg = "Found" if redirect else "OK"
        return response

    monkeypatch.setattr(diagnostics.urllib.request, "getproxies", lambda: {})
    monkeypatch.setattr(HTTPHandler, "http_open", respond)
    monkeypatch.setattr(HTTPSHandler, "https_open", respond)
    monkeypatch.setattr(FTPHandler, "ftp_open", lambda *_: pytest.fail("followed FTP redirect"))
    lines = diagnostics.http_check("http://example.test/start")
    assert diagnostic_from_lines("HTTP", lines).status == expected
    assert ("Status: 200" if expected == "ok" else "Status: 302") in lines
    assert not any(secret in "\n".join(lines) for secret in ("user:secret", "hidden", "#private"))
    if expected == "ok":
        assert calls[-1].startswith(location)
    elif location == "/loop":
        assert 1 < len(calls) <= 11
    else:
        assert len(calls) == 1


@pytest.mark.parametrize("failure,label,expected", [
    (ConnectionRefusedError("refused"), "closed", "ok"),
    (TimeoutError("timed out"), "unknown", "warn"),
    (diagnostics.socket.gaierror("no address"), "failed", "error"),
    (OSError("network unreachable"), "failed", "error"),
    (PermissionError("permission denied"), "failed", "error"),
])
def test_tcp_status_distinguishes_open_refused_and_indeterminate(monkeypatch, failure, label, expected):
    def connect(address, timeout):
        if address[1] == 80:
            raise failure
        return nullcontext()

    monkeypatch.setattr(diagnostics.socket, "create_connection", connect)
    lines = diagnostics.tcp_port_check("example.test", "80,443")
    assert diagnostic_from_lines("TCP", lines).status == expected
    assert any(f"80/tcp  {label}" in line and str(failure) in line for line in lines)
    assert any("443/tcp  OPEN" in line for line in lines)


def test_tcp_cancel_skips_queued_connections(monkeypatch):
    stop = threading.Event()
    calls = []

    def connect(address, timeout):
        calls.append(address)
        stop.set()
        return nullcontext()

    monkeypatch.setattr(diagnostics.socket, "create_connection", connect)
    with commands.cancellation_scope(stop):
        lines = diagnostics.tcp_port_check("example.test", "1-64")
    assert 1 <= len(calls) <= 32
    assert diagnostic_from_lines("TCP", lines).status != "ok"
    assert "cancelled" in "\n".join(lines).lower()


def test_speedtest_fallback_does_not_accept_terms_or_prompt(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda name: name == "speedtest")

    def run(cmd, *, timeout, input_text):
        assert cmd == ["speedtest"]
        assert input_text == ""
        return CmdResult(1, "License not accepted")

    monkeypatch.setattr(diagnostics, "run_cmd", run)
    lines = diagnostics.speedtest_cli_test()
    assert diagnostic_from_lines("Speedtest", lines).status == "error"
    assert "terminal" in "\n".join(lines)


def test_wifi_status_handles_irregular_iw_fields(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda name: name == "iw")
    link = "Connected to aa:bb\n\tSSID:  signal:Lab \n\tsignal:-62 dBm\n\ttx bitrate:\t24 MBit/s\n\trx bitrate:"
    monkeypatch.setattr(diagnostics, "run_cmd", lambda cmd, **_: CmdResult(
        0, link if cmd[-1] == "link" else "Interface wlan0"))
    lines = diagnostics.wifi_status()
    assert "Signal: -62 dBm" in lines
    assert "TX bitrate: 24 MBit/s" in lines
    assert "SSID:  signal:Lab " in lines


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


def test_lan_without_ping_uses_cache_only(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda name: name == "ip")
    monkeypatch.setattr(diagnostics.concurrent.futures, "ThreadPoolExecutor",
                        lambda **_: pytest.fail("started sweep without ping"))
    monkeypatch.setattr(diagnostics, "run_cmd", lambda *_a, **_k: CmdResult(0, "192.0.2.1 dev eth0 STALE"))
    lines, hosts = diagnostics.scan_lan_hosts("192.0.2.0/24")
    assert hosts == ["192.0.2.1"]
    assert diagnostic_from_lines("LAN", lines).status == "warn"
    assert sum("ping command not found" in line for line in lines) == 1
    assert not any("No ping replies" in line for line in lines)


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
    with pytest.raises(ValueError, match="Too many ports"):
        diagnostics.parse_ports(f"1-{limit},{limit + 1},bad")


def test_optional_missing_tools_are_warning_not_word_guesses(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_path", lambda name: f"/error/path/{name}")
    assert diagnostic_from_lines("Tools", diagnostics.installed_tools()).status == "ok"
    monkeypatch.setattr(diagnostics, "command_path", lambda _name: None)
    assert diagnostic_from_lines("Tools", diagnostics.installed_tools()).status == "warn"


@pytest.mark.parametrize("unit,expected", [
    (None, "unit is private"),
    ("ExecStart=/usr/bin/ttyd -i 127.0.0.1 /bin/bash", "not detected"),
    ("ExecStart=/usr/bin/ttyd -c user:CHANGE_THIS_WEB_PASSWORD", "YES - change it"),
])
def test_health_reports_only_known_ttyd_password_state(monkeypatch, unit, expected):
    from io import StringIO

    def read_text(path, **kwargs):
        if path.name == "pocketnet-ttyd.service":
            if unit is None:
                raise PermissionError("unit is private")
            return unit
        return "3600 0" if path.name == "uptime" else "50000"

    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: False)
    monkeypatch.setattr(diagnostics, "command_path", lambda _name: None)
    monkeypatch.setattr(diagnostics.Path, "exists", lambda path: path.name == "pocketnet-ttyd.service")
    monkeypatch.setattr(diagnostics.Path, "read_text", read_text)
    monkeypatch.setattr(diagnostics.Path, "open", lambda *_args, **_kwargs: StringIO("MemTotal: 100 kB\nMemAvailable: 50 kB\n"))
    lines = diagnostics.health_check()
    assert diagnostic_from_lines("Health", lines).status == "warn"
    assert any(expected in line for line in lines)
    assert "customized" not in "\n".join(lines)


def test_ttyd_status_does_not_expose_web_credentials(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "run_cmd", lambda *_args, **_kwargs: CmdResult(
        0, "Active: active (running)\n123 /usr/bin/ttyd -c pt:private-secret /bin/bash\n"
    ))
    output = "\n".join(diagnostics.ttyd_control("status"))
    assert "private-secret" not in output
    assert "Active: active (running)" in output


@pytest.mark.parametrize("rcode,returncode,expected", [
    ("NOERROR", 0, "ok"), ("NXDOMAIN", 0, "error"),
    ("SERVFAIL", 0, "error"), ("REFUSED", 0, "error"),
    ("NOERROR", 9, "error"), ("", 0, "error"),
])
def test_selected_dns_server_uses_response_status(monkeypatch, rcode, returncode, expected):
    queries = []

    def run(cmd, **_kwargs):
        queries.append(cmd)
        assert "+comments" in cmd and "+noall" in cmd
        header = f";; ->>HEADER<<- opcode: QUERY, status: {rcode}, id: 123\n" if rcode else ""
        # A succeeds with data; a NOERROR AAAA reply legitimately has no answers.
        answer = "example.test. 60 IN A 192.0.2.8\n" if cmd[3] == "A" else ""
        return CmdResult(returncode, header + answer)

    monkeypatch.setattr(diagnostics, "command_exists", lambda name: name == "dig")
    monkeypatch.setattr(diagnostics, "run_cmd", run)
    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", lambda *_a: pytest.fail("selected DNS used system resolver"))
    lines = diagnostics.dns_lookup("example.test", "192.0.2.53")
    assert diagnostic_from_lines("DNS", lines).status == expected
    assert [cmd[3] for cmd in queries] == ["A", "AAAA"]
    assert all(cmd[1] == "@192.0.2.53" for cmd in queries)


@pytest.mark.parametrize("resolver_fails", [False, True])
@pytest.mark.parametrize("resolvectl_rc", [0, 1])
def test_system_dns_optional_resolvectl_does_not_override_primary(monkeypatch, resolver_fails, resolvectl_rc):
    def resolve(*_args):
        if resolver_fails:
            raise diagnostics.socket.gaierror("name not found")
        return [(2, 1, 6, "", ("192.0.2.8", 0))]

    def run(cmd, **_kwargs):
        if cmd[0] == "resolvectl":
            return CmdResult(resolvectl_rc, "systemd-resolved unavailable" if resolvectl_rc else "192.0.2.8")
        return CmdResult(0, "192.0.2.8")

    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "run_cmd", run)
    lines = diagnostics.dns_lookup("example.test")
    expected = "error" if resolver_fails else ("warn" if resolvectl_rc else "ok")
    assert diagnostic_from_lines("DNS", lines).status == expected


def test_local_dashboard_uses_only_local_interface_and_route(monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda name: name == "ip")
    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", lambda *a: pytest.fail("startup DNS probe"))

    def run(cmd, timeout):
        if cmd == ["ip", "route", "show", "default"]:
            return CmdResult(0, "default via 192.0.2.1 dev wlan0")
        assert cmd == ["ip", "-j", "-4", "addr", "show", "scope", "global"]
        return CmdResult(0, '[{"ifname":"wlan0","addr_info":[{"local":"192.0.2.9","prefixlen":16}]}]')

    monkeypatch.setattr(diagnostics, "run_cmd", run)
    cidr, lines = diagnostics.local_dashboard()
    assert cidr == "192.0.2.0/24"
    text = "\n".join(lines)
    assert "wlan0" in text and "192.0.2.9/16" in text and "192.0.2.1" in text
    monkeypatch.setattr(diagnostics, "command_exists", lambda _: False)
    assert "192.168.1.0" not in "\n".join(diagnostics.local_dashboard()[1])


def test_wifi_scan_permission_failure_is_not_an_empty_success(monkeypatch):
    monkeypatch.setattr(wireless, "command_exists", lambda name: name == "iw")
    monkeypatch.setattr(wireless, "run_cmd", lambda *a, **kw: CmdResult(1, "Permission denied"))
    lines, aps = wireless.scan_wifi_networks("wlan0")
    assert not aps and lines[0].startswith("✗") and "Permission denied" in lines[:2]
    monkeypatch.setattr(wireless, "run_cmd", lambda *a, **kw: CmdResult(0, ""))
    lines, aps = wireless.scan_wifi_networks("wlan0")
    assert not aps and lines[0].startswith("!")


def test_quick_check_uses_one_consistent_default_route(monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        return CmdResult(0, "default dev ppp0\ndefault via 192.0.2.1 dev eth0")

    monkeypatch.setattr(diagnostics, "run_cmd", run)
    monkeypatch.setattr(diagnostics, "command_exists", lambda name: True)
    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", lambda *_: [(2, 1, 6, "", ("192.0.2.1", 0))])
    lines = diagnostics.quick_check("192.0.2.2")
    assert calls.count(["ip", "route", "show", "default"]) == 1
    assert "Default interface: ppp0" in lines
    assert "Default gateway:   not detected" in lines
    assert not any(cmd[-1] == "192.0.2.1" for cmd in calls)


@pytest.mark.parametrize("check", [diagnostics.quick_check, diagnostics.trace_route])
@pytest.mark.parametrize("address,family", [("127.0.0.1", "-4"), ("::1", "-6")])
@pytest.mark.parametrize("literal", [False, True])
def test_route_lookup_passes_numeric_target_and_family(monkeypatch, check, address, family, literal):
    calls = []
    target = address if literal else "localhost"

    def resolve(host, _port):
        assert host != address
        return [(diagnostics.socket.AF_INET6 if family == "-6" else diagnostics.socket.AF_INET, 1, 6, "", (address, 0))]

    def run(cmd, **_kwargs):
        calls.append(cmd)
        return CmdResult(0, "reachable")

    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "_default_route", lambda: ("192.0.2.1", "eth0"))
    monkeypatch.setattr(diagnostics, "run_cmd", run)
    lines = check(target)
    assert diagnostic_from_lines("Route", lines).status == "ok"
    assert ["ip", family, "route", "get", address] in calls


@pytest.mark.parametrize("check", [diagnostics.quick_check, diagnostics.trace_route])
def test_route_lookup_reports_resolution_failure(monkeypatch, check):
    def resolve(*_args):
        raise diagnostics.socket.gaierror("name not found")

    calls = []
    monkeypatch.setattr(diagnostics.socket, "getaddrinfo", resolve)
    monkeypatch.setattr(diagnostics, "command_exists", lambda _name: True)
    monkeypatch.setattr(diagnostics, "_default_route", lambda: ("192.0.2.1", "eth0"))
    monkeypatch.setattr(diagnostics, "run_cmd", lambda cmd, **_k: calls.append(cmd) or CmdResult(0, "reachable"))
    lines = check("missing.test")
    assert diagnostic_from_lines("Route", lines).status == "error"
    assert any("Route target lookup failed" in line for line in lines)
    assert not any(cmd[0] == "ip" for cmd in calls)


@pytest.mark.parametrize("scanner", ["nmcli", "iw"])
def test_ap_monitor_can_find_network_beyond_display_limit(monkeypatch, scanner):
    rows = []
    for index in range(41):
        bssid = f"00:00:00:00:00:{index:02x}"
        if scanner == "nmcli":
            escaped = bssid.replace(":", "\\:")
            rows.append(f":AP{index:02}:{escaped}:6:54 Mbit/s:75:WPA2:wlan0")
        else:
            rows.append(f"BSS {bssid}(on wlan0)\n\tSSID: AP{index:02}\n\tsignal: -60 dBm\n\tfreq: 2437\n\tRSN:")
    monkeypatch.setattr(wireless, "command_exists", lambda name: name == scanner)
    monkeypatch.setattr(wireless, "run_cmd", lambda *_a, **_k: CmdResult(0, "\n".join(rows)))
    lines, networks = wireless.scan_wifi_networks("wlan0")
    assert len(networks) == 41
    assert sum("AP" in line and "00:00:00:00:00:" in line for line in lines) == 40
    assert not any("AP40" in line for line in lines)
    sample = wireless.wifi_ap_signal_sample("AP40", "00:00:00:00:00:28", "wlan0")
    assert sample["ssid"] == "AP40"
    assert sample["signal"] == (75 if scanner == "nmcli" else 80)
