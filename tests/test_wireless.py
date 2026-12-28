import pytest

from pocketnet import wireless
from pocketnet.commands import CmdResult


def test_iw_bss_load_keeps_security_on_real_ap(monkeypatch):
    output = """BSS aa:bb:cc:dd:ee:ff(on wlan0)
    SSID:  Lab\x20
    BSS Load:
        * station count: 2
    RSN:
BSS 11:22:33:44:55:66 (on wlan0)
    SSID: Yard
    signal: -100 dBm"""
    monkeypatch.setattr(wireless, "command_exists", lambda name: name == "iw")
    monkeypatch.setattr(wireless, "run_cmd", lambda *_a, **_k: CmdResult(0, output))
    _, networks = wireless.scan_wifi_networks("wlan0")
    assert [(ap["ssid"], ap["bssid"], ap["security"]) for ap in networks] == [
        ("Yard", "11:22:33:44:55:66", "open"),
        (" Lab ", "aa:bb:cc:dd:ee:ff", "WPA2/RSN"),
    ]
    assert wireless.ap_signal_sample_from_networks(networks, " Lab ") is None
    assert wireless.ap_signal_sample_from_networks(networks, "Yard")["signal"] == 0


@pytest.mark.parametrize("signal", ["", "unknown", "-1", "101", "0"])
def test_nmcli_unknown_signal_is_not_zero(monkeypatch, signal):
    def run(cmd, **kwargs):
        if "list" in cmd:
            return CmdResult(0, f"*:Lab:aa:6:54 Mbit/s:{signal}:WPA2:wlan0\n:Lab:bb:1:54 Mbit/s:65:WPA2:wlan0")
        return CmdResult(0, f"yes:Lab:{signal}:6:54 Mbit/s:WPA2:wlan0")

    monkeypatch.setattr(wireless, "command_exists", lambda name: name == "nmcli")
    monkeypatch.setattr(wireless, "run_cmd", run)
    _, networks = wireless.scan_wifi_networks()
    assert [ap["bssid"] for ap in networks] == ["bb", "aa"]
    assert wireless.ap_signal_sample_from_networks(networks, "Lab")["signal"] == 65
    for sample in (wireless.wifi_signal_sample(), wireless.ap_signal_sample_from_networks(networks, "Lab", "aa")):
        if signal == "0":
            assert sample["signal"] == 0
        else:
            assert sample is None
