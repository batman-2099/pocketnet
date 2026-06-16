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
        "Wi-Fi/link",
        "SSID list",
        "SSID scan",
        "Wi-Fi Join",
        "NetBird",
        "Bluetooth scan",
        "mDNS traffic",
        "Speedtest",
        "Tool check",
        "Help",
        "Update",
        "Reboot",
    ]
