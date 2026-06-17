import json
from pathlib import Path

import pytest

from pocketnet.app import (
    COLOR_THEME_PALETTES,
    COLOR_THEMES,
    CP_HEADER,
    DENSITY_LEVELS,
    COMPACT_LABELS,
    MENU_WIDTH,
    MENU_CATEGORIES,
    PocketNetApp,
    build_profile_bar,
    compact_mode_for_size,
    large_text_mode_for_size,
    initial_dashboard_lines,
    load_config,
    summarize_result_lines,
    signal_history_lines,
    signal_strength_pair,
    visible_range_status,
)


class DummyScreen:
    def getmaxyx(self):
        return (24, 80)



class PromptScreen(DummyScreen):
    def __init__(self, keys):
        self.keys = list(keys)
        self.nodelay_values = []
        self.timeout_values = []
        self.writes = []

    def addnstr(self, y, x, text, n, attr=0):
        self.writes.append((y, x, text[:n]))

    def refresh(self):
        pass

    def nodelay(self, value):
        self.nodelay_values.append(value)

    def timeout(self, value):
        self.timeout_values.append(value)

    def getch(self):
        if self.keys:
            return self.keys.pop(0)
        return 10


def test_draw_handles_hidden_menu_without_crashing(monkeypatch):
    screen = PromptScreen([])
    screen.erase = lambda: None
    app = PocketNetApp(stdscr=screen)
    app.menu_visible = False
    monkeypatch.setattr(app, "has_colors", False, raising=False)

    app.draw()

    assert screen.writes

@pytest.mark.parametrize(
    ("height", "width", "expected"),
    [(24, 80, True), (18, 58, True), (25, 81, False), (30, 100, False)],
)
def test_compact_mode_auto_detects_pocketterm35_sized_terminals(height, width, expected):
    assert compact_mode_for_size(height, width, "auto") is expected


@pytest.mark.parametrize(
    ("height", "width", "setting", "expected"),
    [(20, 80, "auto", True), (24, 64, "auto", True), (24, 80, "auto", False), (30, 100, True, True), (18, 58, "off", False)],
)
def test_large_text_mode_detects_reduced_terminal_capacity(height, width, setting, expected):
    assert large_text_mode_for_size(height, width, setting) is expected


def test_app_starts_on_pocketterm35_dashboard():
    app = PocketNetApp(stdscr=DummyScreen())
    assert app.title == "Dashboard"
    assert app.output_lines[0].startswith("✓ PocketNet ready")
    assert initial_dashboard_lines("1.1.1.1", app.output_density)[0].startswith("✓")


def test_config_loader_uses_pocketterm35_defaults_and_user_overrides(tmp_path, monkeypatch):
    home = tmp_path
    cfg_dir = home / ".config" / "pocketnet"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.json").write_text(json.dumps({"output_density": "verbose", "menu_category": "Wireless"}))
    monkeypatch.setenv("HOME", str(home))

    cfg = load_config()

    assert cfg["profile"] == "pocketterm35"
    assert cfg["compact_mode"] == "auto"
    assert cfg["output_density"] == "verbose"
    assert cfg["large_text_mode"] == "auto"
    assert cfg["menu_category"] == "Wireless"
    assert cfg["menu_visible"] is False
    assert cfg["expanded_categories"] == ""


def test_menu_categories_keep_all_items_and_wireless_subset():
    app = PocketNetApp(stdscr=DummyScreen())
    all_labels = [label for label, _action in app.menu]
    assert set(MENU_CATEGORIES["Bluetooth"]) == {"Bluetooth scan"}
    assert set(MENU_CATEGORIES["Wireless"]) == {"SSID list", "Signal", "Wi-Fi Join", "Status"}
    assert "Ping" in MENU_CATEGORIES["Network"]
    assert "iperf3" in MENU_CATEGORIES["Network"]
    assert "ethtool" in MENU_CATEGORIES["Network"]
    assert "Connectivity" not in MENU_CATEGORIES
    assert "LAN scan" in MENU_CATEGORIES["Network"]
    assert "Speedtest" in MENU_CATEGORIES["Network"]
    assert "Speedtest" not in MENU_CATEGORIES["System"]
    assert "LAN sweep" not in all_labels
    assert "Reboot" in MENU_CATEGORIES["System"]
    assert "Health" in MENU_CATEGORIES["System"]
    assert "Serial" in MENU_CATEGORIES["System"]
    assert "SSH" in MENU_CATEGORIES["System"]
    assert "Reinstall" in MENU_CATEGORIES["System"]
    assert "Themes" in MENU_CATEGORIES["System"]
    assert "Ping Cont" not in all_labels
    assert [app.menu[i][0] for i in app.visible_menu_indices("Wireless")] == ["Status", "SSID list", "Signal", "Wi-Fi Join"]
    assert [app.menu[i][0] for i in app.visible_menu_indices("All")] == all_labels


def test_menu_width_fits_pocketterm35_labels():
    app = PocketNetApp(stdscr=DummyScreen())
    compact_text_width = MENU_WIDTH - 2
    normal_text_width = MENU_WIDTH - 2
    assert all(len(COMPACT_LABELS.get(label, label)) <= compact_text_width for label, _action in app.menu)
    assert all(len(label) <= normal_text_width for label, _action in app.menu)


def test_collapsible_menu_rows_toggle_category(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    app = PocketNetApp(stdscr=DummyScreen())
    rows = app.menu_rows()
    assert rows[0] == ("action", "Dashboard", 0)
    assert rows[1] == ("action", "Quick check", 1)
    assert rows[2] == ("category", "Network", -1)
    assert ("action", "Ping", 2) not in rows
    app.selected_menu_row = 2
    assert app.toggle_selected_category() is True
    rows = app.menu_rows()
    assert ("action", "Ping", 2) in rows
    assert "Network" in app.expanded_categories


def test_menu_visibility_toggle_persists_without_animation(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    app = PocketNetApp(stdscr=DummyScreen())
    monkeypatch.setattr(app, "draw", lambda menu_width_override=None: None)
    assert app.menu_visible is False
    assert app.toggle_menu_visible() is True
    assert app.menu_visible is True
    assert app.config["menu_visible"] is True


def test_quick_number_shortcuts_select_common_actions():
    app = PocketNetApp(stdscr=DummyScreen())
    assert app.select_quick_shortcut("1") == "Quick check"
    assert app.selected_label() == "Quick check"
    assert app.select_quick_shortcut("2") == "Dashboard"
    assert app.selected_label() == "Dashboard"


def test_reinstall_running_disables_menu_keys():
    app = PocketNetApp(stdscr=DummyScreen())
    app.busy = True
    app.title = "Reinstall"
    original_selected = app.selected

    assert app.handle_reinstall_key(ord("1")) is True
    assert app.selected == original_selected
    assert app.status == "Reinstall running; menu keys disabled"
    assert app.handle_reinstall_key(ord("j")) is True
    assert app.scroll == 1


def test_repeat_last_action_uses_saved_runner():
    app = PocketNetApp(stdscr=DummyScreen())
    calls: list[str] = []
    app.remember_last_action("Ping", lambda: calls.append("ping"))

    assert app.repeat_last_action() is True
    assert calls == ["ping"]


def test_reinstall_runs_interactively_outside_curses(monkeypatch):
    import curses
    import builtins

    app = PocketNetApp(stdscr=DummyScreen())
    calls: list[str] = []
    monkeypatch.setattr(app, "prompt", lambda _label, _default: "reinstall")
    monkeypatch.setattr(app, "draw", lambda: calls.append("draw"))
    monkeypatch.setattr(curses, "endwin", lambda: calls.append("endwin"))
    monkeypatch.setattr("pocketnet.app.run_install_script_interactive", lambda: calls.append("install") or 0)
    monkeypatch.setattr(builtins, "input", lambda _prompt: calls.append("input") or "")
    monkeypatch.setattr("pocketnet.app.restart_process", lambda: calls.append("restart"))

    app.action_reinstall(prompt=True)

    assert calls == ["draw", "endwin", "install", "input", "restart"]


def test_prompt_escape_cancels_selected_task_input(monkeypatch):
    import curses

    screen = PromptScreen([27])
    app = PocketNetApp(stdscr=screen)
    monkeypatch.setattr(curses, "noecho", lambda: None)
    monkeypatch.setattr(curses, "curs_set", lambda _value: None)

    assert app.prompt("Target", "1.1.1.1") is None
    assert screen.nodelay_values == [False, True]
    assert screen.timeout_values == [-1, 100]


def test_dns_action_cancel_does_not_start_task(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    started: list[str] = []
    monkeypatch.setattr(app, "prompt", lambda _label, _default: None)
    monkeypatch.setattr(app, "start_task", lambda title, func: started.append(title))

    app.action_dns(prompt=True)

    assert app.status == "DNS lookup cancelled"
    assert started == []


def test_netbird_picker_defaults_to_status(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    choices: list[tuple[str, list[str], str]] = []
    captured: dict[str, str] = {}

    def fake_choose(title: str, options: list[str], hint: str) -> str:
        choices.append((title, options, hint))
        return options[0]

    def fake_start_task(title, func):
        captured["title"] = title
        captured["output"] = "\n".join(func())

    monkeypatch.setattr(app, "choose_from_list", fake_choose)
    monkeypatch.setattr(app, "start_task", fake_start_task)
    monkeypatch.setattr("pocketnet.app.netbird_control", lambda action: [f"action={action}"])

    app.action_netbird(prompt=True)

    assert choices[0][0] == "NetBird"
    assert choices[0][1][0] == "status"
    assert captured == {"title": "NetBird", "output": "action=status"}


def test_themes_picker_updates_config(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    choices: list[tuple[str, list[str], str]] = []

    def fake_choose(title: str, options: list[str], hint: str) -> str:
        choices.append((title, options, hint))
        return "contrast"

    monkeypatch.setattr(app, "choose_from_list", fake_choose)
    monkeypatch.setattr(app, "init_colors", lambda: None)

    app.action_themes(prompt=True)

    assert choices == [("Themes", list(COLOR_THEMES), "Choose color theme")]
    assert app.color_theme == "contrast"
    assert app.config["color_theme"] == "contrast"


def test_dark_theme_header_uses_white_text():
    import curses

    assert COLOR_THEME_PALETTES["dark"][CP_HEADER] == (curses.COLOR_WHITE, -1)


def test_wireless_interface_picker_handles_multiple_devices(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    choices: list[list[str]] = []

    monkeypatch.setattr("pocketnet.app.wireless_interfaces", lambda: ["wlan0", "wlan1"])

    def fake_choose(title: str, options: list[str], hint: str) -> str:
        choices.append(options)
        return "wlan1"

    monkeypatch.setattr(app, "choose_from_list", fake_choose)

    assert app.choose_wireless_interface("wlan0") == "wlan1"
    assert choices == [["wlan0", "wlan1", "auto"]]


def test_reboot_requires_typed_confirmation(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    calls: list[str] = []
    monkeypatch.setattr(app, "prompt", lambda label, default: "nope")
    monkeypatch.setattr("pocketnet.app.request_reboot", lambda: calls.append("reboot") or (True, "systemctl reboot"))

    app.action_reboot(prompt=True)

    assert app.status == "Reboot cancelled"
    assert calls == []


def test_reboot_confirmation_requests_reboot(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    calls: list[str] = []
    monkeypatch.setattr(app, "prompt", lambda label, default: "reboot")
    monkeypatch.setattr("pocketnet.app.curses.endwin", lambda: None)
    monkeypatch.setattr("pocketnet.app.request_reboot", lambda: calls.append("reboot") or (True, "systemctl reboot"))

    app.action_reboot(prompt=True)

    assert calls == ["reboot"]


def test_quick_shortcut_returns_to_all_category_when_needed():
    app = PocketNetApp(stdscr=DummyScreen())
    app.menu_category = "Wireless"
    assert app.select_quick_shortcut("1") == "Quick check"
    assert app.menu_category == "All"
    assert app.selected in app.visible_menu_indices()

def test_density_cycle_and_summary_filtering(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    app = PocketNetApp(stdscr=DummyScreen())
    assert app.output_density in DENSITY_LEVELS
    first = app.output_density
    app.cycle_output_density()
    assert app.output_density != first

    lines = ["✓ Ping OK", "", "== Details ==", "raw line 1", "raw line 2"]
    app.output_density = "summary"
    assert app.display_lines(lines) == ["✓ Ping OK"]
    app.output_density = "verbose"
    assert app.display_lines(lines) == lines
    app.output_density = "normal"
    assert app.display_lines(lines, large_text=True) == ["✓ Ping OK"]


def test_summary_first_lines_adds_status_before_details():
    result = summarize_result_lines("DNS lookup", ["DNS lookup at now", "Lookup failed: timeout"])
    assert result[0].startswith("✗ DNS lookup")
    assert "== Details ==" in result


def test_output_lines_truncate_instead_of_wrapping():
    app = PocketNetApp(stdscr=DummyScreen())
    line = "SSID                 Sig Sec    Ch  VeryLongAccessPointNameThatWouldNormallyWrap"
    wrapped = app.wrap_lines([line, "Long prose line that should still never wrap on the tiny screen"], 32)
    assert len(wrapped) == 2
    assert wrapped[0].endswith("…")
    assert wrapped[1].endswith("…")


def test_signal_history_keeps_six_newest_at_top():
    history = [{"ssid": "lab", "signal": value, "bssid": "aa:bb"} for value in range(10, 90, 10)]
    lines = signal_history_lines(history)
    assert "Min/Avg/Max: 10% / 45% / 80%" in lines
    assert any("Now: 10% ↓  SSID: lab" in line for line in lines)
    history_index = lines.index("== Signal history ==")
    samples = lines[history_index + 1 :]
    assert len(samples) == 6
    assert samples[0].startswith(" 10%")
    assert samples[-1].startswith(" 60%")
    assert " 70%" not in "\n".join(samples)


def test_signal_strength_color_thresholds():
    from pocketnet.app import CP_ERROR, CP_OK, CP_WARN

    assert signal_strength_pair(80) == CP_OK
    assert signal_strength_pair(40) == CP_WARN
    assert signal_strength_pair(39) == CP_ERROR


def test_visible_range_status_reports_footer_position():
    assert visible_range_status(0, 10, 30) == "Lines 1-10/30"
    assert visible_range_status(25, 10, 30) == "Lines 26-30/30"
    assert visible_range_status(0, 10, 0) == "Lines 0/0"


def test_compact_profile_bar_is_short_and_informative():
    bar = build_profile_bar("1.1.1.1", "Ready", "summary", compact=True, busy=False)
    assert bar.startswith("PN ")
    assert "tgt 1.1.1.1" in bar
    assert "summary" in bar
    assert len(bar) < 80
