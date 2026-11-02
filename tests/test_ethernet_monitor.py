from pathlib import Path

import pytest

from pocketnet import diagnostics
from pocketnet.commands import CmdResult


ETHTOOL_UP = """Settings for enp2s0:
        Supported ports: [ TP ]
        Supported link modes:   10baseT/Half 10baseT/Full
                                100baseT/Half 100baseT/Full
                                1000baseT/Full
        Speed: 1000Mb/s
        Duplex: Full
        Auto-negotiation: on
        Link detected: yes
"""
ETHTOOL_DOWN = """Settings for enp2s0:
        Speed: Unknown!
        Duplex: Unknown! (255)
        Link detected: no
"""


@pytest.fixture
def ethernet_sysfs(tmp_path, monkeypatch):
    root = tmp_path / "enp2s0"
    (root / "device").mkdir(parents=True)
    (root / "statistics").mkdir()
    (root / "type").write_text("1\n")
    for name, value in (("rx_errors", 3), ("tx_errors", 0), ("rx_dropped", 8), ("tx_dropped", 1)):
        (root / "statistics" / name).write_text(f"{value}\n")
    monkeypatch.setattr(diagnostics, "_SYS_CLASS_NET", tmp_path)
    monkeypatch.setattr(diagnostics, "command_exists", lambda command: command == "ethtool")
    monkeypatch.setattr(diagnostics, "run_cmd", lambda command, timeout: CmdResult(0, ETHTOOL_UP))
    return root


def test_ethernet_discovery_excludes_wireless_loopback_and_virtual(ethernet_sysfs):
    for name, link_type, marker in (
        ("wlan0", "1", "wireless"), ("wlan1", "1", "phy80211"),
        ("lo", "772", "device"), ("tun0", "65534", "device"),
        ("br0", "1", None),
    ):
        root = ethernet_sysfs.parent / name
        root.mkdir()
        (root / "type").write_text(link_type)
        if marker:
            (root / marker).mkdir()
        if name.startswith("wlan"):
            (root / "device").mkdir()
    assert diagnostics.ethernet_interfaces() == ["enp2s0"]


def test_ethernet_up_parses_negotiation_and_counts(ethernet_sysfs, monkeypatch):
    calls = []

    def run(command, timeout):
        calls.append((command, timeout))
        return CmdResult(0, ETHTOOL_UP)

    monkeypatch.setattr(diagnostics, "run_cmd", run)
    sample = diagnostics.ethernet_link_sample("enp2s0")
    assert calls == [(["ethtool", "enp2s0"], 2)]
    assert (sample["link"], sample["speed"], sample["duplex"]) == ("up", "1000Mb/s", "full")
    assert sample["counters"] == dict(rx_errors=3, tx_errors=0, rx_dropped=8, tx_dropped=1)
    assert sample["status"] == "ok"
    assert sample["errors"] == []
    lines = diagnostics.ethernet_monitor_lines(sample)
    assert lines[1:5] == ["Interface: enp2s0", "Link: up", "Speed: 1000Mb/s", "Duplex: full"]
    assert "== Details ==" not in lines


def test_ethernet_link_transitions_and_counter_reset(ethernet_sysfs, monkeypatch):
    up = diagnostics.ethernet_link_sample("enp2s0")
    monkeypatch.setattr(diagnostics, "run_cmd", lambda command, timeout: CmdResult(0, ETHTOOL_DOWN))
    (ethernet_sysfs / "statistics" / "rx_errors").write_text("1\n")
    (ethernet_sysfs / "statistics" / "rx_dropped").write_text("11\n")
    down = diagnostics.ethernet_link_sample("enp2s0")
    assert (down["link"], down["speed"], down["duplex"], down["status"]) == ("down", None, None, "warn")
    lines = diagnostics.ethernet_monitor_lines(down, up)
    assert "Link changed: up -> down" in lines
    assert "rx_errors: 1 (reset/decrease from 3)" in lines
    assert "rx_dropped: 11 (+3)" in lines
    monkeypatch.setattr(diagnostics, "run_cmd", lambda command, timeout: CmdResult(0, ETHTOOL_UP.replace("1000Mb/s", "100Mb/s")))
    replugged = diagnostics.ethernet_link_sample("enp2s0")
    assert "Link changed: down -> up" in diagnostics.ethernet_monitor_lines(replugged, down)
    assert "Speed changed: 1000Mb/s -> 100Mb/s" in diagnostics.ethernet_monitor_lines(replugged, up)
    other = dict(up, interface="enp3s0")
    assert not any("changed:" in line or "(+" in line for line in diagnostics.ethernet_monitor_lines(replugged, other))


def test_ethernet_unreadable_counters_are_unknown(ethernet_sysfs, monkeypatch):
    read_text = Path.read_text

    def read(path, *args, **kwargs):
        if path == ethernet_sysfs / "statistics" / "rx_errors":
            raise PermissionError("Permission denied")
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read)
    (ethernet_sysfs / "statistics" / "rx_dropped").write_text("not a counter\n")
    (ethernet_sysfs / "statistics" / "tx_dropped").unlink()
    sample = diagnostics.ethernet_link_sample("enp2s0")
    assert sample["counters"] == dict(rx_errors=None, tx_errors=0, rx_dropped=None, tx_dropped=None)
    assert sample["status"] == "warn"
    assert any("Permission denied" in error for error in sample["errors"])
    assert "rx_errors: unknown" in diagnostics.ethernet_monitor_lines(sample)


@pytest.mark.parametrize("returncode,output", [
    (1, "netlink error: Operation not permitted\n" + ETHTOOL_UP),
    (124, "Timed out after 2s"),
    (130, "Command cancelled"),
    (0, "Settings for enp2s0:\n    Link detected: unknown\n"),
])
def test_ethernet_failed_or_unknown_read_never_claims_link(ethernet_sysfs, monkeypatch, returncode, output):
    monkeypatch.setattr(diagnostics, "run_cmd", lambda command, timeout: CmdResult(returncode, output))
    sample = diagnostics.ethernet_link_sample("enp2s0")
    assert sample["link"] == "unknown"
    assert sample["speed"] is sample["duplex"] is None
    assert sample["status"] == "error"
    assert sample["errors"]


def test_ethernet_missing_tool_and_removed_interface(ethernet_sysfs, monkeypatch):
    monkeypatch.setattr(diagnostics, "command_exists", lambda command: False)
    missing_tool = diagnostics.ethernet_link_sample("enp2s0")
    assert missing_tool["link"] == "unknown"
    assert "not installed" in missing_tool["errors"][0]
    assert missing_tool["counters"]["rx_errors"] == 3
    removed = diagnostics.ethernet_link_sample("enp9s0")
    assert removed["link"] == "unknown"
    assert all(value is None for value in removed["counters"].values())
    assert "removed" in removed["errors"][0]


def test_ethernet_disappearing_during_sample_discards_stale_link(ethernet_sysfs, monkeypatch):
    def run(command, timeout):
        ethernet_sysfs.rename(ethernet_sysfs.with_name("removed"))
        return CmdResult(0, ETHTOOL_UP)

    monkeypatch.setattr(diagnostics, "run_cmd", run)
    sample = diagnostics.ethernet_link_sample("enp2s0")
    assert sample["link"] == "unknown"
    assert sample["status"] == "error"
    assert sample["speed"] is sample["duplex"] is None
    assert all(value is None for value in sample["counters"].values())
    assert any("became unavailable" in error for error in sample["errors"])


@pytest.mark.parametrize("interface", ["../enp2s0", "--help", "/enp2s0", "enp2s0/../../x", "", "x" * 16, "eth0\n"])
def test_ethernet_rejects_unsafe_interface_before_io(monkeypatch, interface):
    def forbidden(*args, **kwargs):
        pytest.fail("Invalid interface reached a tool or filesystem")

    monkeypatch.setattr(diagnostics, "command_exists", forbidden)
    monkeypatch.setattr(Path, "stat", forbidden)
    sample = diagnostics.ethernet_link_sample(interface)
    assert sample["status"] == "error"
    assert sample["errors"] == ["Invalid interface name."]


def test_zero_error_counters_are_not_rendered_as_failures(monkeypatch):
    from pocketnet.app import CP_WARN, PocketNetApp
    import curses

    app = PocketNetApp(object())
    monkeypatch.setattr(app, "color", lambda pair, extra=0: pair)
    assert app.line_attr("rx_errors: 0 (+0)") == curses.A_NORMAL
    assert app.line_attr("tx_errors: 0 (reset/decrease from 2)") == curses.A_NORMAL
    assert app.line_attr("rx_errors: 2 (+1)") == CP_WARN
