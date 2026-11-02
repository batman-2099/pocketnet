from pathlib import Path
import re

import pytest

import pocketnet
from pocketnet.results import diagnostic_from_lines


def test_package_exposes_main_and_version():
    assert hasattr(pocketnet, "main")
    root = Path(__file__).resolve().parents[1]
    metadata = (root / "pyproject.toml").read_text(encoding="utf-8")
    version = re.search(r'^version = "([^"]+)"$', metadata, re.MULTILINE)
    assert version is not None
    assert pocketnet.VERSION == version.group(1)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("22,53,80,443", [22, 53, 80, 443]),
        ("3-1", [1, 2, 3]),
        ("  80  443\n8080 ", [80, 443, 8080]),
    ],
)
def test_parse_ports_accepts_valid_lists(raw, expected):
    assert pocketnet.parse_ports(raw) == expected


@pytest.mark.parametrize("raw", ["abc", "22,http", "0", "70000", "1-200"])
def test_parse_ports_rejects_invalid_lists_with_friendly_error(raw):
    with pytest.raises(ValueError, match="Invalid port list|Too many ports|No valid ports"):
        pocketnet.parse_ports(raw)


@pytest.mark.parametrize(("raw", "expected"), [("", 6), ("4", 4), ("100", 100)])
def test_parse_ping_count_accepts_numbers(raw, expected):
    assert pocketnet.parse_ping_count(raw) == expected


@pytest.mark.parametrize("raw", ["0", "101", "abc"])
def test_parse_ping_count_rejects_invalid_values(raw):
    with pytest.raises(ValueError, match="Ping count"):
        pocketnet.parse_ping_count(raw)


def test_tcp_port_check_returns_friendly_error_for_bad_port_list():
    lines = pocketnet.tcp_port_check("127.0.0.1", "abc")
    assert "Invalid port list" in "\n".join(lines)
    assert "Traceback" not in "\n".join(lines)


def test_lan_scan_rejects_invalid_cidr_without_hosts():
    lines, hosts = pocketnet.scan_lan_hosts("not-a-cidr")
    assert hosts == []
    assert "Invalid CIDR" in "\n".join(lines)


def test_wifi_status_returns_friendly_lines_without_traceback(monkeypatch):
    monkeypatch.setattr("pocketnet.diagnostics.command_exists", lambda _name: False)
    lines = pocketnet.wifi_status()
    joined = "\n".join(lines)
    assert diagnostic_from_lines("Wi-Fi", lines).status == "warn"
    assert "sudo apt install iw" in joined


def test_ap_signal_sample_prefers_matching_bssid():
    from pocketnet.wireless import ap_signal_sample_from_networks

    networks = [
        {"ssid": "Lab", "bssid": "aa:bb", "signal_percent": 40, "channel": "1", "security": "WPA2", "iface": "wlan0", "source": "nmcli"},
        {"ssid": "Lab", "bssid": "cc:dd", "signal_percent": 80, "channel": "6", "security": "WPA3", "iface": "wlan1", "source": "nmcli"},
    ]
    sample = ap_signal_sample_from_networks(networks, "Lab", "cc:dd", "wlan0")
    assert sample is not None
    assert sample["signal"] == 80
    assert sample["bssid"] == "cc:dd"
    assert sample["iface"] == "wlan1"


def test_reverse_dns_lookup_returns_display_lines(monkeypatch):
    monkeypatch.setattr("pocketnet.diagnostics.command_exists", lambda _name: False)
    monkeypatch.setattr("pocketnet.diagnostics.socket.gethostbyaddr", lambda _host: ("localhost", [], ["127.0.0.1"]))
    lines = pocketnet.reverse_dns_lookup("127.0.0.1")
    assert diagnostic_from_lines("Reverse DNS", lines).status == "ok"
    assert "Name: localhost" in lines
    assert "Addresses: 127.0.0.1" in lines


def test_iperf3_and_ethtool_missing_are_friendly(monkeypatch):
    monkeypatch.setattr("pocketnet.diagnostics.command_exists", lambda _name: False)
    iperf_lines = pocketnet.iperf3_client_test("192.0.2.1")
    ethtool_lines = pocketnet.ethtool_status("eth0")
    assert "iperf3 is not installed" in "\n".join(iperf_lines)
    assert "ethtool is not installed" in "\n".join(ethtool_lines)


def test_serial_baud_and_permission_helpers_are_friendly():
    from pocketnet.serial_terminal import baud_to_constant, serial_permission_help

    assert isinstance(baud_to_constant("115200"), int)
    with pytest.raises(ValueError, match="Unsupported baud rate"):
        baud_to_constant("12345")
    assert "dialout" in "\n".join(serial_permission_help("/dev/ttyUSB0"))


@pytest.mark.parametrize("url", ["ftp://example.com/file", "file:///etc/passwd", "gopher://example.com"])
def test_http_check_rejects_non_http_schemes(url):
    lines = pocketnet.http_check(url)
    joined = "\n".join(lines)
    assert "Only http:// and https:// URLs are supported" in joined


@pytest.mark.parametrize(
    ("total", "selected", "visible", "expected"),
    [
        (20, 0, 10, 0),
        (20, 9, 10, 0),
        (20, 10, 10, 1),
        (20, 19, 10, 10),
        (5, 4, 10, 0),
    ],
)
def test_menu_scroll_start_keeps_selected_item_visible(total, selected, visible, expected):
    assert pocketnet.menu_scroll_start(total, selected, visible) == expected
