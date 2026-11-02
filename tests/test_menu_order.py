from pocketnet.app import PocketNetApp


def test_main_menu_items_follow_handheld_workflow_order():
    app = PocketNetApp(stdscr=object())
    labels = [label for label, _action in app.menu]
    assert labels == [
        "Dashboard",
        "Quick check",
        "Ping",
        "DNS lookup",
        "TCP ports",
        "HTTP check",
        "Trace route",
        "LAN scan",
        "Speedtest",
        "iperf3",
        "ethtool",
        "Link monitor",
        "Status",
        "SSID list",
        "Signal",
        "Wi-Fi Join",
        "NetBird",
        "ttyd",
        "Bluetooth scan",
        "mDNS traffic",
        "Tool check",
        "Health",
        "Serial",
        "SSH",
        "Themes",
        "Profiles",
        "Compare runs",
        "Export",
        "Help",
        "Reinstall",
        "Update",
        "Reboot",
    ]
