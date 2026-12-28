import json
import io
import os
import subprocess
import sys
import threading
import zipfile
from pathlib import Path
from contextlib import nullcontext

import pytest
import pocketnet.app as app_module
import pocketnet.diagnostics as diagnostics

from pocketnet.commands import CmdResult
from pocketnet.app import (
    COLOR_THEME_PALETTES,
    COLOR_THEMES,
    CP_HEADER,
    DENSITY_LEVELS,
    MENU_CATEGORIES,
    PocketNetApp,
    build_profile_bar,
    compact_mode_for_size,
    large_text_mode_for_size,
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
            key = self.keys.pop(0)
            if isinstance(key, BaseException):
                raise key
            return key
        return 10

    def get_wch(self):
        key = self.getch()
        return chr(key) if isinstance(key, int) and 0 <= key < 256 else key


def test_hidden_menu_leaves_full_width_for_output(monkeypatch):
    screen = PromptScreen([])
    screen.erase = lambda: None
    app = PocketNetApp(stdscr=screen)
    app.menu_visible = False
    monkeypatch.setattr(app, "has_colors", False, raising=False)

    app.draw()

    assert any(x == 0 and "PocketNet ready" in text for _, x, text in screen.writes)
    assert not any("Network" in text or "Wireless" in text for _, _, text in screen.writes)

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
    assert "Connectivity not tested" in app.output_lines
    assert any("8 Tools" in line for line in app.output_lines)


def test_config_loader_uses_pocketterm35_defaults_and_user_overrides(tmp_path, monkeypatch):
    home = tmp_path
    cfg_dir = home / ".config" / "pocketnet"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.json").write_text(json.dumps({"output_density": "verbose", "menu_category": "Wireless"}))
    monkeypatch.setenv("HOME", str(home))

    cfg = load_config()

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


@pytest.mark.parametrize("size", [(24, 80), (20, 64)])
def test_handheld_menu_shows_selected_tool_and_output_separately(size):
    screen = PromptScreen([])
    screen.getmaxyx = lambda: size
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    app.menu_visible = True
    app.expanded_categories.add("Network")
    app.selected_menu_row = 3
    app.draw()
    assert any(text.rstrip() == ">  Ping" for _, _, text in screen.writes)
    separator = next(x for _, x, text in screen.writes if text == "|")
    assert all(x + len(text) <= separator for _, x, text in screen.writes if x == 1)
    assert any(x > separator and "PocketNet ready" in text for _, x, text in screen.writes)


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


@pytest.mark.parametrize("prompt", [True, False])
def test_busy_actions_do_not_prompt_or_mutate_state(monkeypatch, prompt):
    app = PocketNetApp(stdscr=DummyScreen())
    app.busy = True
    original = (app.title, list(app.output_lines), dict(app.config), app.target)
    monkeypatch.setattr(app, "prompt", lambda *args: pytest.fail("prompt while busy"))
    monkeypatch.setattr(app, "choose_from_list", lambda *args: pytest.fail("picker while busy"))
    for _label, action in app.menu:
        action(prompt)
        assert (app.title, app.output_lines, app.config, app.target) == original
    assert app.select_quick_shortcut("1") is None
    assert app.repeat_last_action() is False
    app.run_selected(prompt)
    assert (app.title, app.output_lines, app.config, app.target) == original


def finish_task(app):
    app.task_thread.join(timeout=3)
    assert not app.task_thread.is_alive()
    assert app.busy is False
    assert app.busy_title == ""


@pytest.mark.parametrize(
    ("action", "backend", "expected"),
    [
        ("quick_check", "quick_check", ("192.0.2.5",)),
        ("ping", "ping_test", ("192.0.2.5", 6)),
        ("dns", "dns_lookup", ("example.org", "192.0.2.53")),
        ("tcp", "tcp_port_check", ("192.0.2.5", "22,443")),
        ("http", "http_check", ("https://example.org",)),
        ("trace", "trace_route", ("192.0.2.5",)),
        ("lan", "lan_scan", ("192.0.2.0/28",)),
        ("iperf3", "iperf3_client_test", ("192.0.2.5",)),
    ],
)
def test_repeat_runs_real_action_with_original_inputs(monkeypatch, action, backend, expected):
    app = PocketNetApp(stdscr=DummyScreen())
    app.target, app.ports = "192.0.2.5", "22,443"
    app.dns_host, app.dns_server = "example.org", "192.0.2.53"
    app.url, app.cidr = "https://example.org", "192.0.2.0/28"
    calls = []
    monkeypatch.setattr(app_module, backend, lambda *args: calls.append(args) or ["OK"])
    getattr(app, f"action_{action}")(False)
    finish_task(app)
    app.target = app.ports = app.dns_host = app.dns_server = app.url = app.cidr = "changed"
    assert app.repeat_last_action() is True
    finish_task(app)
    assert calls == [expected, expected]


@pytest.mark.parametrize("action", ["join_wifi", "netbird", "ttyd", "export"])
def test_repeat_does_not_replay_side_effects(monkeypatch, action):
    app = PocketNetApp(DummyScreen())
    calls = []
    monkeypatch.setattr(app_module, "command_exists", lambda name: True)
    monkeypatch.setattr(app, "choose_wireless_interface", lambda: "wlan0")
    monkeypatch.setattr(app, "prompt_text", lambda *a, **kw: "Network")
    monkeypatch.setattr(app, "prompt_secret", lambda *a: "private")
    monkeypatch.setattr(app, "choose_from_list", lambda title, options, hint: options[1])
    for name in ("wifi_join_network", "netbird_control", "ttyd_control"):
        monkeypatch.setattr(app_module, name, lambda *a, **kw: calls.append(action) or ["done"])
    monkeypatch.setattr(app, "export_support_bundle", lambda *a: calls.append(action) or "archive.zip")
    getattr(app, f"action_{action}")(True)
    finish_task(app)
    assert calls == [action]
    assert not app.repeat_last_action()
    assert calls == [action]


def test_cancelled_task_never_saves_a_successful_summary():
    app = PocketNetApp(DummyScreen())

    def partial():
        app.stop_event.set()
        return ["✓ LAN scan: complete", "", "== Details ==", "192.0.2.1"]

    app.start_task("LAN scan", partial)
    finish_task(app)
    saved = next(app.session_log_dir().glob("*.txt")).read_text()
    assert "192.0.2.1" in saved and "complete" not in saved
    assert "cancelled" in app.output_lines[0].lower()
    assert app.output_lines[0] in saved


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
    assert screen.nodelay_values[-1] is True
    assert screen.timeout_values[-1] == 100


@pytest.mark.parametrize("secret", [False, True])
@pytest.mark.parametrize("in_help", [False, True])
def test_prompt_keyboard_interrupt_cancels_and_restores_ui(monkeypatch, secret, in_help):
    keys = ["é", app_module.curses.KEY_F1] if in_help else ["é"]
    screen = PromptScreen([*keys, KeyboardInterrupt()])
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    cursor = []
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", cursor.append)

    assert app.prompt_text("Input", "", secret) is None
    assert screen.nodelay_values[-1] is True
    assert screen.timeout_values[-1] == 100
    assert cursor[-1] == 0
    assert app.title == "Dashboard"
    if secret:
        assert all("é" not in text for _, _, text in screen.writes)


@pytest.mark.parametrize("secret", [False, True])
def test_unicode_prompt_preserves_characters_and_key_semantics(monkeypatch, secret):
    screen = PromptScreen([*"Café界", app_module.curses.KEY_LEFT, "\b", "?", "\t", "\n"])
    app = PocketNetApp(screen)
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)

    assert app.prompt_text("Input", "default", secret) == "Café?"
    rendered = "\n".join(text for _, _, text in screen.writes)
    if secret:
        assert "Café" not in rendered and "界" not in rendered
        assert "> *****" in rendered
    else:
        assert "Café界" in rendered


@pytest.mark.parametrize("key", ["\x1b", "\x03", "\x07"])
def test_wide_character_prompt_cancel_keys(monkeypatch, key):
    app = PocketNetApp(PromptScreen(["é", key]))
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    assert app.prompt("Input", "default") is None


def test_dns_action_cancel_does_not_start_task(monkeypatch):
    app = PocketNetApp(stdscr=PromptScreen([KeyboardInterrupt()]))
    started: list[str] = []
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    monkeypatch.setattr(app, "start_task", lambda title, func: started.append(title))

    app.action_dns(prompt=True)

    assert app.status == "DNS lookup cancelled"
    assert started == []


@pytest.mark.parametrize("action", ["ping", "tcp", "dns", "ssh"])
def test_cancel_second_prompt_leaves_settings_and_history_unchanged(monkeypatch, action):
    app = PocketNetApp(DummyScreen())
    original = app.target, app.dns_host, app.ping_count, list(app.recent_targets)
    monkeypatch.setattr(app_module, "command_exists", lambda name: True)
    monkeypatch.setattr(app, "choose_target_value", lambda title: "new.example")
    monkeypatch.setattr(app, "choose_ports_value", lambda: None)
    monkeypatch.setattr(app, "prompt", lambda label, default: "new.example" if label == "DNS hostname" else None)
    getattr(app, f"action_{action}")(True)
    assert "cancelled" in app.status
    assert (app.target, app.dns_host, app.ping_count, app.recent_targets) == original
    assert app.task_thread is None


def test_netbird_picker_defaults_to_status(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    choices: list[tuple[str, list[str], str]] = []
    captured: dict[str, str] = {}

    def fake_choose(title: str, options: list[str], hint: str) -> str:
        choices.append((title, options, hint))
        return options[0]

    def fake_start_task(title, func, **kwargs):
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

    assert [(title, options) for title, options, _hint in choices] == [("Themes", list(COLOR_THEMES))]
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
    assert app.display_lines(lines) == ["✓ Ping OK", "v Details"]
    app.output_density = "verbose"
    assert app.display_lines(lines) == lines
    app.output_density = "normal"
    assert app.display_lines(lines, large_text=True) == ["✓ Ping OK", "raw line 1", "raw line 2"]


def test_diagnostic_colors_respect_explicit_outcomes(monkeypatch):
    app = PocketNetApp(DummyScreen())
    monkeypatch.setattr(app, "color", lambda pair, extra=0: pair)
    header = ";; ->>HEADER<<- opcode: QUERY, status: "
    for text in (header + "NOERROR, id: 123", "0 errors", "SSID: Failed OK", "No errors detected"):
        assert app.line_attr(text) not in (app_module.CP_ERROR, app_module.CP_OK)
    assert app.line_attr(header + "NXDOMAIN, id: 123") == app_module.CP_ERROR
    assert app.line_attr("✗ Missing OK") == app_module.CP_ERROR
    assert app.line_attr("! Failed OK") == app_module.CP_WARN


def test_compact_dns_shows_records_and_failures_before_raw_output(monkeypatch):
    app = PocketNetApp(DummyScreen())
    monkeypatch.setattr(diagnostics, "command_exists", lambda name: name == "dig")

    def query(cmd, timeout):
        reply = "NOERROR, id: 1\nexample.test. 300 IN A 192.0.2.1" if cmd[3] == "A" else "REFUSED, id: 2"
        return CmdResult(0, ";; ->>HEADER<<- opcode: QUERY, status: " + reply)

    monkeypatch.setattr(diagnostics, "run_cmd", query)
    result = diagnostics.dns_lookup("example.test", "192.0.2.53")
    app.output_density = "summary"
    compact = app.display_lines(result, large_text=True)
    assert "A: 192.0.2.1" in compact and "✗ AAAA: REFUSED" in compact
    assert "v Details" in compact
    app.cycle_output_density()
    normal = app.display_lines(result, large_text=True)
    assert "A: 192.0.2.1" in normal and "✗ AAAA: REFUSED" in normal
    assert any("dig @" in line for line in normal)


@pytest.mark.parametrize("secret", [True, False])
def test_resize_moves_active_prompt_and_preserves_input(monkeypatch, secret):
    screen = PromptScreen([])
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)

    def keys():
        yield "界"
        screen.getmaxyx = lambda: (12, 40)
        yield app_module.curses.KEY_RESIZE
        yield "x"
        yield "\n"

    screen.get_wch = keys().__next__
    assert app.prompt_text("Long DNS hostname label", "example.test", secret) == "界x"
    assert screen.writes[-1] == (11, 0, "> **" if secret else "> 界x")
    label = screen.writes[-3]
    assert label[0] == 10 and label[2].endswith("Esc=cancel")
    if secret:
        assert all("界" not in text and "example.test" not in text for _, _, text in screen.writes)
    else:
        assert "[example.test]" in label[2]
        assert any(y == 9 and "Long DNS hostname label" in line for y, _, line in screen.writes)


def test_wide_wifi_names_keep_signal_and_security_aligned():
    screen = PromptScreen([])
    screen.erase = lambda: None
    screen.getmaxyx = lambda: (20, 64)
    app = PocketNetApp(screen)
    app.draw_ssid_picker([{"ssid": "界" * 16, "signal_percent": 75, "security": "WPA2"},
                          {"ssid": "e\u0301" * 32, "signal_percent": 86, "security": "WPA3"}], 0)
    rows = {y: text for y, x, text in screen.writes if x == 1}
    assert rows[4].startswith("> " + "界" * 16 + "   75%") and "WPA2" in rows[4]
    assert rows[5].startswith("  " + "e\u0301" * 32 + "   86%") and "WPA3" in rows[5]
    assert app_module.truncate_line("測試網", 5) == "測試…"


@pytest.mark.parametrize("picker", ["draw_ssid_picker", "draw_lan_host_picker"])
def test_empty_and_failed_picker_only_offer_recovery(picker):
    screen = PromptScreen([])
    screen.erase = lambda: None
    screen.getmaxyx = lambda: (12, 40)
    app = PocketNetApp(screen)
    for lines, expected in [([], "No selectable"), (["✗ Scan: needs attention", "Permission denied"], "Permission denied")]:
        screen.writes.clear()
        getattr(app, picker)([], 0, lines)
        text = "\n".join(line for _, _, line in screen.writes)
        assert expected in text and "r rescan" in text and "q results" in text
        assert "Enter" not in text and "monitor" not in text


def test_small_workspace_shows_whole_range_selection_and_busy_feedback():
    screen = PromptScreen([])
    screen.erase = lambda: None
    screen.getmaxyx = lambda: (20, 64)
    app = PocketNetApp(screen)
    app.menu_visible = True
    app.expanded_categories.add("Network")
    app.draw()
    assert (1, 1, f"1-16/{len(app.menu_rows())}") in screen.writes
    app.menu_visible = False
    app.select_quick_shortcut("4")
    app.draw()
    assert any(text == "Enter: DNS lookup" for _, _, text in screen.writes)
    app.set_busy_state("DNS lookup", "Waiting for reply")
    app.draw()
    assert any(text.startswith("Running ") for _, _, text in screen.writes)
    assert any(y == 18 and "Waiting for reply" in text for y, _, text in screen.writes)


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


@pytest.mark.parametrize("height,width,encoding,bar", [(24, 80, "UTF-8", "▌"), (20, 64, "ascii", "#")])
def test_live_signal_panel_tracks_missing_zero_and_recent_polls(monkeypatch, height, width, encoding, bar):
    screen = PromptScreen([])
    screen.encoding = encoding
    screen.getmaxyx = lambda: (height, width)
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    app.menu_visible = True
    values = iter([10] * 30 + [100, 0, None])
    ready = threading.Event()

    def sample():
        value = next(values)
        return {"ssid": "Workshop", "signal": value} if value is not None else None

    def wait(timeout):
        if app.signal_frame.readings[-1] is None:
            ready.set()
            threading.Event.wait(app.stop_event, 3)

    monkeypatch.setattr(app.stop_event, "wait", wait)
    app.start_signal_monitor("Signal", sample)
    try:
        assert ready.wait(2)
        app.draw()
        texts = [text for _, _, text in screen.writes]
        assert any(t.startswith("Live ") for t in texts) and "No sample" in texts
        assert "Last 30 polls" in texts and "40-69 fair" in texts
        left = next(x for _, x, text in screen.writes if text == "Last 30 polls")
        assert any(x == left and text == bar for _, x, text in screen.writes)
        assert "0% low   12% avg   100% high" in texts
        assert any(text.startswith(bar) for text in texts)
        marks = [(x, text) for _, x, text in screen.writes if text in ("0", "?")]
        assert [text for _, text in sorted(marks)] == ["0", "?"]
        assert len(app.signal_frame.readings) == 30
        assert all(x + len(text) < width and y < height for y, x, text in screen.writes)
    finally:
        app.stop_event.set()
        finish_task(app)
    assert app.signal_frame is None
    assert "Stopped." in app.output_lines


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


def test_signal_history_does_not_present_old_sample_as_current():
    lines = signal_history_lines([None, {"ssid": "lab", "signal": 80}])
    assert "No current Wi-Fi signal sample." in lines
    assert not any(line.startswith("Now:") for line in lines)
    assert "Min/Avg/Max: 80% / 80% / 80%" in lines
    history = lines[lines.index("== Signal history ==") + 1:]
    assert history[0] == "--  no sample"
    assert history[1].startswith(" 80%")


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


@pytest.mark.parametrize("raw", ["null", "true", "42", '"host"', '{"host":"example.org"}'])
def test_history_rejects_non_list_json(raw):
    assert app_module.parse_history_values(raw) == []


def test_history_pickers_keep_recent_values(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    app.recent_targets = ["192.0.2.7"]
    app.recent_ports = ["8443"]
    monkeypatch.setattr(app_module, "default_gateway", lambda: "")
    assert "192.0.2.7" in app.common_target_options()
    monkeypatch.setattr(app, "choose_from_list", lambda title, options, hint: "8443" if "8443" in options else None)
    assert app.choose_ports_value() == "8443"
    assert app_module.parse_history_values('["192.0.2.7"]') == ["192.0.2.7"]
    assert app_module.parse_history_values("old|host") == ["old", "host"]


def test_generic_task_cancellation_reaches_command_runner(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    entered = threading.Event()
    results = []

    def command():
        entered.set()
        result = app_module.run_cmd([sys.executable, "-c", "import time; time.sleep(30)"], timeout=40)
        results.append(result)
        return [result.output]

    app.start_task("Slow command", command)
    try:
        assert entered.wait(2)
        app.stop_running_process()
    finally:
        app.stop_running_process()
        finish_task(app)
    assert results[0].returncode == 130
    assert app.status == "Stopped: Slow command"
    app.start_task("Next", lambda: ["OK"])
    finish_task(app)
    assert not app.stop_event.is_set()


def test_signal_exception_clears_busy_and_allows_next_task():
    app = PocketNetApp(stdscr=DummyScreen())

    def fail():
        raise OSError("radio disappeared")

    app.start_signal_monitor("Signal", fail)
    finish_task(app)
    assert "radio disappeared" in "\n".join(app.output_lines)
    assert app.status == "Signal monitor failed"
    app.start_task("Next", lambda: ["OK"])
    finish_task(app)


def test_signal_bounds_history_but_keeps_session_aggregates(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    count = 0
    sizes = []
    render = app_module.signal_history_lines

    def sample():
        nonlocal count
        count += 1
        if count == 50:
            app.stop_event.set()
        return {"ssid": "lab", "signal": count}

    def capture(history, aggregates=None):
        sizes.append(len(history))
        return render(history, aggregates)

    monkeypatch.setattr(app.stop_event, "wait", lambda timeout: None)
    monkeypatch.setattr(app_module, "signal_history_lines", capture)
    app.start_signal_monitor("Signal", sample)
    finish_task(app)
    assert max(sizes) == 6
    assert "Min/Avg/Max: 1% / 26% / 50%" in app.output_lines


class FakeProcess:
    def __init__(self):
        self.stdin = io.StringIO()
        self.stdout = io.BytesIO()
        self.stderr = None
        self.returncode = None
        self.terminated = False
        self.waited = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True

    def kill(self):
        self.terminated = True

    def wait(self, timeout=None):
        self.waited = True
        self.returncode = 0
        return 0


@pytest.mark.parametrize("starter,args", [
    ("start_continuous_ping", ("192.0.2.1",)),
    ("start_bluetooth_scan", ()),
    ("start_mdns_capture", ("any",)),
])
@pytest.mark.parametrize("stop_before_publish", [True, False])
def test_live_workers_reap_on_stop_race_and_read_failure(monkeypatch, starter, args, stop_before_publish):
    app = PocketNetApp(stdscr=DummyScreen())
    proc = FakeProcess()

    def spawn(*args, **kwargs):
        if stop_before_publish:
            app.stop_running_process()
        return proc

    def fail_read(*args):
        raise OSError("pipe failed")

    monkeypatch.setattr(app_module, "command_exists", lambda name: name != "rfkill")
    monkeypatch.setattr(app_module.subprocess, "Popen", spawn)
    monkeypatch.setattr(app.stop_event, "wait", lambda timeout: None)
    if not stop_before_publish:
        monkeypatch.setattr(app, "_stream_lines", fail_read)
    getattr(app, starter)(*args)
    finish_task(app)
    assert proc.terminated and proc.waited
    assert proc.stdin.closed and proc.stdout.closed
    assert app.current_proc is None
    if not stop_before_publish:
        assert "pipe failed" in "\n".join(app.output_lines)


def test_stream_partial_line_does_not_block_stop():
    app = PocketNetApp(stdscr=DummyScreen())
    read_fd, write_fd = os.pipe()
    proc = FakeProcess()
    proc.stdout.close()
    proc.stdout = os.fdopen(read_fd, "rb")
    try:
        os.write(write_fd, b"partial without newline")
        stream = iter(app._stream_lines(proc))
        assert next(stream) is None
        app.stop_event.set()
        assert list(stream) == []
    finally:
        os.close(write_fd)
        proc.stdout.close()


def test_stream_cleanup_kills_after_terminate_timeout():
    proc = FakeProcess()
    calls = []

    def wait(timeout=None):
        calls.append(timeout)
        if timeout is not None:
            raise subprocess.TimeoutExpired("child", timeout)
        proc.returncode = -9
        return -9

    proc.wait = wait
    proc.kill = lambda: calls.append("kill")
    app = PocketNetApp(DummyScreen())
    app.current_proc = proc
    assert app._reap_process() == -9
    assert app.current_proc is None
    assert calls == [0.5, "kill", None]
    assert proc.stdout.closed


@pytest.mark.parametrize("devices", [[], ["wlan0", "wlan1"]])
def test_interface_cancel_differs_from_auto(monkeypatch, devices):
    app = PocketNetApp(stdscr=DummyScreen())
    monkeypatch.setattr(app_module, "wireless_interfaces", lambda: list(devices))
    monkeypatch.setattr(app, "choose_from_list", lambda *args: None)
    monkeypatch.setattr(app, "prompt", lambda *args: None)
    assert app.choose_wireless_interface() is None
    monkeypatch.setattr(app, "choose_from_list", lambda *args: "auto")
    monkeypatch.setattr(app, "prompt", lambda *args: "")
    assert app.choose_wireless_interface() == ""


@pytest.mark.parametrize("action", ["join", "monitor", "picker"])
def test_interface_cancellation_stops_all_wifi_callers(monkeypatch, action):
    app = PocketNetApp(stdscr=PromptScreen([10]))
    monkeypatch.setattr(app_module, "command_exists", lambda name: True)
    monkeypatch.setattr(app, "choose_wireless_interface", lambda *args, **kwargs: None)
    monkeypatch.setattr(app, "prompt_text", lambda *args, **kwargs: pytest.fail("SSID prompt after cancellation"))
    monkeypatch.setattr(app, "prompt_secret", lambda *args: pytest.fail("password prompt after cancellation"))
    monkeypatch.setattr(app, "start_task", lambda *args: pytest.fail("task after cancellation"))
    monkeypatch.setattr(app, "start_signal_monitor", lambda *args: pytest.fail("monitor after cancellation"))
    monkeypatch.setattr(app, "_scan_for_picker", lambda *args: ([], [{"ssid": " lab "}]))
    monkeypatch.setattr(app, "draw_ssid_picker", lambda *args: None)
    if action == "join":
        app.action_join_wifi(True)
    elif action == "monitor":
        app.monitor_selected_ssid({"ssid": " lab "})
    else:
        app.choose_ssid_and_join()
    assert "cancelled" in app.status


@pytest.mark.parametrize("key", ["m", "\n"])
def test_iw_only_picker_allows_monitoring_but_not_join(monkeypatch, key):
    app = PocketNetApp(PromptScreen([ord(key)]))
    monitored = []
    monkeypatch.setattr(app_module, "command_exists", lambda name: name == "iw")
    monkeypatch.setattr(app, "_scan_for_picker", lambda *a: ([], [{"ssid": "Lab"}]))
    monkeypatch.setattr(app, "draw_ssid_picker", lambda *a: None)
    monkeypatch.setattr(app, "monitor_selected_ssid", lambda ap: monitored.append(ap["ssid"]))
    monkeypatch.setattr(app, "prompt_secret", lambda *a: pytest.fail("password requested without nmcli"))
    app.choose_ssid_and_join()
    if key == "m":
        assert monitored == ["Lab"]
    else:
        assert app.status == "Missing nmcli"
        assert not monitored


def test_bluetooth_permission_hints_do_not_hold_display_lock(monkeypatch):
    app = PocketNetApp(DummyScreen())
    monkeypatch.setattr(app_module, "command_exists", lambda name: False)

    def denied(*args, **kwargs):
        raise PermissionError("denied")

    def hints():
        assert not app.lock.locked()
        app.stop_running_process()
        assert app_module.run_cmd(["unused"]).returncode == 130
        return ["Bluetooth unavailable"]

    monkeypatch.setattr(app_module.subprocess, "Popen", denied)
    monkeypatch.setattr(app_module, "bluetooth_setup_hint_text", hints)
    app.start_bluetooth_scan()
    finish_task(app)
    assert app.output_lines == ["Bluetooth unavailable"]


def test_serial_invalid_custom_baud_keeps_last_settings(monkeypatch):
    app = PocketNetApp(DummyScreen())
    initial = app.serial_device, app.serial_baud
    monkeypatch.setattr(app_module, "list_serial_devices", lambda: ["/dev/test"])
    monkeypatch.setattr(app, "choose_from_list", lambda title, options, hint: options[0] if title == "Serial device" else "Custom...")
    monkeypatch.setattr(app, "prompt", lambda *a: "RKINT")
    app.action_serial(True)
    assert "Unsupported baud rate" in "\n".join(app.output_lines)
    assert (app.serial_device, app.serial_baud) == initial
    assert load_config()["serial_baud"] == initial[1]


def test_ssid_prompt_and_monitor_preserve_whitespace(monkeypatch):
    screen = PromptScreen([ord(c) for c in " lab "] + [10])
    app = PocketNetApp(stdscr=screen)
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    assert app.prompt_text("SSID", "", False, preserve_whitespace=True) == " lab "
    calls = []
    monkeypatch.setattr(app, "choose_wireless_interface", lambda *args, **kwargs: "")
    monkeypatch.setattr(app_module, "wifi_ap_signal_sample", lambda *args: calls.append(args))
    monkeypatch.setattr(app, "start_signal_monitor", lambda title, sample: sample())
    app.monitor_selected_ssid({"ssid": " lab ", "bssid": "aa:bb"})
    assert calls == [(" lab ", "aa:bb", "")]


@pytest.mark.parametrize("visibility", ["Visible", "Hidden", None])
def test_manual_wifi_join_requires_explicit_hidden_selection(monkeypatch, visibility):
    screen = PromptScreen([*" Café ", "\n"])
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    monkeypatch.setattr(app_module, "command_exists", lambda name: True)
    monkeypatch.setattr(app, "choose_wireless_interface", lambda *args, **kwargs: "wlan0")
    choices = []

    def choose(title, options, hint):
        choices.extend(options)
        return visibility

    monkeypatch.setattr(app, "choose_from_list", choose)
    monkeypatch.setattr(app, "prompt_secret", lambda *args: "secret" if visibility else pytest.fail("password after cancellation"))
    monkeypatch.setattr(app, "start_task", lambda title, task, **kwargs: task())
    joined = []
    monkeypatch.setattr(app_module, "wifi_join_network", lambda *args, **kwargs: joined.append((args, kwargs)))
    app.action_join_wifi(True)
    assert choices == ["Visible", "Hidden"]
    if visibility is None:
        assert not joined
        assert "cancelled" in app.status
    else:
        assert joined == [((" Café ", "secret", "wlan0"), {"hidden": visibility == "Hidden"})]


def test_scanned_wifi_join_keeps_visible_backend_contract(monkeypatch):
    app = PocketNetApp(PromptScreen([10]))
    monkeypatch.setattr(app_module, "command_exists", lambda name: True)
    monkeypatch.setattr(app, "_scan_for_picker", lambda *args: ([], [{"ssid": "Café"}]))
    monkeypatch.setattr(app, "draw_ssid_picker", lambda *args: None)
    monkeypatch.setattr(app, "choose_wireless_interface", lambda *args, **kwargs: "wlan0")
    monkeypatch.setattr(app, "choose_from_list", lambda *args: pytest.fail("visibility picker for scanned SSID"))
    monkeypatch.setattr(app, "prompt_secret", lambda *args: "secret")
    joined = []
    monkeypatch.setattr(app_module, "wifi_join_network", lambda *args, **kwargs: joined.append((args, kwargs)) or ["Connected"])
    app.choose_ssid_and_join()
    finish_task(app)
    assert joined == [(("Café", "secret", "wlan0"), {})]
    assert not app.repeat_last_action()


@pytest.mark.parametrize("density", DENSITY_LEVELS)
@pytest.mark.parametrize("size", [(20, 64), (24, 80)])
def test_live_serial_renders_newest_prompt_without_density_filtering(monkeypatch, density, size):
    screen = PromptScreen([27])
    screen.getmaxyx = lambda: size
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    app.output_density = density
    data = "\n".join(["== Details ==", *[f"boot {i}" for i in range(100)], "", "login: "]).encode()
    monkeypatch.setattr(app, "choose_serial_settings", lambda: ("/dev/fake", "115200"))
    monkeypatch.setattr(app_module, "open_serial_device", lambda *args: (99, []))
    monkeypatch.setattr(app_module.select, "select", lambda *args: ([99], [], []))
    monkeypatch.setattr(app_module.os, "read", lambda *args: data)
    monkeypatch.setattr(app_module, "close_serial_device", lambda *args: None)

    app.action_serial(True)

    assert any(text.startswith("login: ") for _, _, text in screen.writes)
    assert app.output_density == density
    assert not app.busy and app.busy_title == ""


@pytest.mark.parametrize("close_error", [None, OSError, app_module.termios.error])
def test_serial_preserves_lines_and_split_utf8_and_restores_ui(monkeypatch, close_error):
    screen = PromptScreen([-1, -1, 27])
    app = PocketNetApp(stdscr=screen)
    chunks = iter([b"first\nsec", b"ond\r\ncaf\xc3", b"\xa9\n\nlast"])
    monkeypatch.setattr(app, "choose_serial_settings", lambda: ("/dev/fake", "115200"))
    monkeypatch.setattr(app_module, "open_serial_device", lambda *args: (99, []))
    monkeypatch.setattr(app_module.select, "select", lambda *args: ([99], [], []))
    monkeypatch.setattr(app_module.os, "read", lambda *args: next(chunks))
    monkeypatch.setattr(app, "draw", lambda: None)
    closed = []

    def close(*args):
        closed.append(args)
        if close_error is not None:
            raise close_error("restore failed")

    monkeypatch.setattr(app_module, "close_serial_device", close)
    app.action_serial(True)
    assert app.output_lines[2:8] == ["first", "second", "café", "", "last", ""]
    assert closed == [(99, [])]
    assert screen.timeout_values == [50, 100]
    assert not app.busy and app.busy_title == ""
    assert ("Serial close failed: restore failed" in app.output_lines) is (close_error is not None)


@pytest.mark.parametrize("operation", ["read", "write"])
def test_serial_io_failure_closes_device_and_clears_busy(monkeypatch, operation):
    app = PocketNetApp(stdscr=PromptScreen([ord("a")]))
    closed = []
    monkeypatch.setattr(app, "choose_serial_settings", lambda: ("/dev/fake", "115200"))
    monkeypatch.setattr(app_module, "open_serial_device", lambda *args: (99, []))
    monkeypatch.setattr(app_module, "close_serial_device", lambda *args: closed.append(args))
    monkeypatch.setattr(app_module.select, "select", lambda *args: ([99] if operation == "read" else [], [], []))
    monkeypatch.setattr(app, "draw", lambda: None)

    def fail(*args):
        raise OSError("disconnected")

    monkeypatch.setattr(app_module.os, operation, fail)
    app.action_serial(True)
    assert closed == [(99, [])]
    assert not app.busy
    assert any(f"Serial {operation} failed: disconnected" in line for line in app.output_lines)


def test_footer_uses_active_mode_not_old_result_title():
    app = PocketNetApp(stdscr=DummyScreen())
    for title in ("LAN scan", "SSID list", "Serial", "Signal lab", "ttyd"):
        app.title = title
        assert app.contextual_footer_hint() == ""
    app.set_busy_state("Serial", "Open")
    assert app.contextual_footer_hint() == "Esc/Ctrl-] exit"
    app.clear_busy_state("Closed")
    app.picker_scanning = True
    assert "q back" in app.contextual_footer_hint()


def test_snapshot_names_are_unique_and_save_errors_visible(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    first = app.record_result_snapshot("Ping", ["first"])
    second = app.record_result_snapshot("Ping", ["second"])
    assert first != second
    assert "first" in first.read_text()
    assert "second" in second.read_text()

    def fail():
        raise OSError("disk full")

    monkeypatch.setattr(app, "session_log_dir", fail)
    app.save_output()
    assert app.status == "Save failed: disk full"


def test_export_runs_in_worker_and_preserves_original_output(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    app.title, app.output_lines = "Original", ["important result"]
    entered, release = threading.Event(), threading.Event()
    threads = []

    def dashboard():
        threads.append(threading.current_thread())
        entered.set()
        assert release.wait(2)
        return ["dashboard"]

    monkeypatch.setattr(app_module, "collect_dashboard", dashboard)
    for name in ("installed_tools", "health_check", "wifi_status", "netbird_control", "ttyd_control"):
        monkeypatch.setattr(app_module, name, lambda *args: ["details"])
    app.action_export(True)
    try:
        assert entered.wait(2)
        assert app.busy
    finally:
        release.set()
        finish_task(app)
    assert threads == [app.task_thread]
    archives = list(app.session_log_dir().glob("pocketnet_bundle_*.zip"))
    assert len(archives) == 1
    with zipfile.ZipFile(archives[0]) as archive:
        current = archive.read("current.txt").decode()
    assert "Title: Original" in current and "important result" in current
    other = app.export_support_bundle()
    assert other != archives[0]


@pytest.mark.parametrize("failure", [None, "collect", "write"])
def test_export_is_private_without_config_or_staging(monkeypatch, failure):
    app = PocketNetApp(stdscr=DummyScreen())
    secret = "support-config-secret"
    app.config.update(url=f"https://example.com/?token={secret}", recent_urls=secret, network_profiles=secret)
    root = app.session_log_dir()
    original_write = zipfile.ZipFile.writestr

    def write(archive, *args, **kwargs):
        assert os.fstat(archive.fp.fileno()).st_mode & 0o777 == 0o600
        if failure == "write":
            raise OSError("write failed")
        return original_write(archive, *args, **kwargs)

    def dashboard():
        if failure == "collect":
            raise OSError("collection failed")
        return ["dashboard"]

    monkeypatch.setattr(zipfile.ZipFile, "writestr", write)
    monkeypatch.setattr(app_module, "collect_dashboard", dashboard)
    for name in ("installed_tools", "health_check", "wifi_status", "netbird_control", "ttyd_control"):
        monkeypatch.setattr(app_module, name, lambda *args: ["details"])
    previous_umask = os.umask(0)
    try:
        if failure:
            with pytest.raises(OSError, match="failed"):
                app.export_support_bundle("Original", ["result"])
            assert list(root.iterdir()) == []
            return
        path = app.export_support_bundle("Original", ["result"])
    finally:
        os.umask(previous_umask)
    assert list(root.iterdir()) == [path]
    assert path.stat().st_mode & 0o777 == 0o600
    with zipfile.ZipFile(path) as archive:
        assert set(archive.namelist()) == {
            "current.txt", "dashboard.txt", "tools.txt", "health.txt",
            "wifi_status.txt", "netbird.txt", "ttyd.txt",
        }
        assert all(secret.encode() not in archive.read(name) for name in archive.namelist())
    assert secret in app.config["url"]


@pytest.mark.parametrize("outcome", ["success", "http_error", "fallback", "failure"])
def test_http_snapshots_redact_urls_without_changing_request_or_local_config(monkeypatch, outcome):
    app = PocketNetApp(stdscr=DummyScreen())
    url = "https://request-user:request-password@example.com/check?token=request-token#request-fragment"
    final_url = "https://final-user:final-password@example.com/done?token=final-token#final-fragment"
    location = ("https://location-user:location-password@example.com" if outcome == "success" else "") + "/next?token=location-token#location-fragment"
    calls = []

    def urlopen(request, timeout):
        calls.append((request.method, request.full_url))
        if outcome == "failure" or (outcome == "fallback" and request.method == "HEAD"):
            raise ValueError(f"Rejected {url} redirected to {final_url}")
        if outcome == "http_error":
            raise diagnostics.urllib.error.HTTPError(final_url, 403, "Forbidden", {"location": location}, io.BytesIO())
        response = type("Response", (), {
            "status": 200, "url": final_url, "headers": {"location": location},
            "read": lambda self, count: b"body",
        })()
        return nullcontext(response)

    monkeypatch.setattr(diagnostics.urllib.request.OpenerDirector, "open", staticmethod(urlopen))
    app.note_url(url)
    app.action_http(False)
    finish_task(app)
    expected_methods = ["HEAD", "GET"] if outcome in {"fallback", "failure"} else ["HEAD"]
    assert calls == [(method, url) for method in expected_methods]
    logs = list(app.session_log_dir().glob("*_http_check_*.txt"))
    assert len(logs) == 1
    for text in ("\n".join(app.output_lines), logs[0].read_text()):
        for secret in ("request-user", "request-password", "request-token", "request-fragment",
                       "final-user", "final-password", "final-token", "final-fragment",
                       "location-user", "location-password", "location-token", "location-fragment"):
            assert secret not in text
        assert "URL: https://example.com/check?[redacted]#[redacted]" in text
        if outcome != "failure":
            assert "Final URL: https://example.com/done?[redacted]#[redacted]" in text
            expected_location = ("https://example.com" if outcome == "success" else "") + "/next?[redacted]#[redacted]"
            assert f"location: {expected_location}" in text
        else:
            assert "GET failed: ValueError" in text
    assert app.url == url
    assert load_config()["url"] == url
    assert url in json.loads(load_config()["recent_urls"])


def test_export_failure_is_displayed(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())

    def fail(*args):
        raise OSError("disk full")

    monkeypatch.setattr(app, "export_support_bundle", fail)
    app.action_export(True)
    finish_task(app)
    assert "Export failed: disk full" in "\n".join(app.output_lines)


@pytest.mark.parametrize("kind", ["LAN", "SSID"])
def test_picker_scan_runs_off_ui_and_can_cancel(monkeypatch, kind):
    screen = PromptScreen([ord("x")])
    app = PocketNetApp(stdscr=screen)
    entered = threading.Event()
    calls = []

    def scan(*args):
        calls.append(threading.current_thread())
        entered.set()
        assert app.stop_event.wait(2)
        return (["cancelled"], [])

    def draw():
        assert entered.wait(2)

    monkeypatch.setattr(app, "draw", draw)
    monkeypatch.setattr(app_module, "command_exists", lambda name: True)
    monkeypatch.setattr(app, "choose_cidr_value", lambda: "192.0.2.0/28")
    monkeypatch.setattr(app_module, "scan_lan_hosts", scan)
    monkeypatch.setattr(app_module, "scan_wifi_networks", scan)
    if kind == "LAN":
        app.choose_lan_host_and_scan()
    else:
        app.choose_ssid_and_join()
    finish_task(app)
    assert calls == [app.task_thread]
    assert app.stop_event.is_set()
    assert not app.picker_scanning


def test_config_save_warning_does_not_replace_action_status(monkeypatch):
    screen = PromptScreen([])
    screen.erase = lambda: None
    app = PocketNetApp(stdscr=screen)
    app.status = "Theme: contrast"

    def fail(config):
        raise OSError("read only")

    monkeypatch.setattr(app_module, "save_config", fail)
    app.save_recent_config()
    app.draw()
    assert app.status == "Theme: contrast"
    assert any("Config save failed: read only" in text for y, x, text in screen.writes if y == 0)
    monkeypatch.setattr(app_module, "save_config", lambda config: None)
    app.save_recent_config()
    assert app.config_warning == ""


@pytest.mark.parametrize("action", ["update", "reinstall"])
def test_no_source_checkout_disables_maintenance_without_handoff(monkeypatch, action):
    app = PocketNetApp(DummyScreen())
    monkeypatch.setattr(app_module, "repository_root", lambda: None)
    monkeypatch.setattr(app, "prompt", lambda *a: pytest.fail("maintenance prompt"))
    monkeypatch.setattr(app_module, "git_pull", lambda: pytest.fail("unexpected pull"))
    getattr(app, f"action_{action}")(True)
    assert "unavailable" in app.status
    assert "checkout" in app.output_lines[0]
    assert app.task_thread is None


def test_comparison_discovers_off_ui_and_repeat_includes_new_snapshots(monkeypatch):
    screen = PromptScreen([])
    app = PocketNetApp(screen)
    entered = threading.Event()
    release = threading.Event()
    scan = app_module.scan_saved_runs
    main_thread = threading.current_thread()

    def delayed_scan(root):
        assert threading.current_thread() is not main_thread
        entered.set()
        assert release.wait(2)
        return scan(root)

    def draw():
        assert entered.wait(2)
        release.set()

    monkeypatch.setattr(app_module, "scan_saved_runs", delayed_scan)
    monkeypatch.setattr(app, "draw", draw)
    monkeypatch.setattr(app, "choose_from_list", lambda title, options, hint: options[0])
    for i in (1, 2):
        path = app.record_result_snapshot("Ping", [f"answer {i}"])
        os.utime(path, (i, i))
    app.action_compare(True)
    finish_task(app)
    assert "+answer 2" in app.output_lines
    path = app.record_result_snapshot("Ping", ["answer 3"])
    os.utime(path, (3, 3))
    assert app.repeat_last_action()
    finish_task(app)
    assert "-answer 2" in app.output_lines and "+answer 3" in app.output_lines


def test_maintenance_preview_uses_repository_directory(monkeypatch, tmp_path):
    app = PocketNetApp(stdscr=DummyScreen())
    (tmp_path / ".git").mkdir()
    calls = []
    monkeypatch.setattr(app_module, "repository_root", lambda: tmp_path)
    monkeypatch.setattr(app_module, "run_cmd", lambda cmd, timeout: calls.append(cmd) or CmdResult(0, "main"))
    app.maintenance_preview("Update", "description")
    assert calls == [["git", "-C", str(tmp_path), "--git-dir=.git", "rev-parse", "--abbrev-ref", "HEAD"]]


@pytest.mark.parametrize("outcome", ["success", "failure", "exception"])
def test_update_worker_requests_restart_without_touching_curses(monkeypatch, outcome):
    app = PocketNetApp(stdscr=DummyScreen())
    called = []

    def update():
        if outcome == "exception":
            raise OSError("update broke")
        return (0 if outcome == "success" else 1), ["update output"]

    monkeypatch.setattr(app_module, "git_pull", update)
    monkeypatch.setattr(app_module.curses, "endwin", lambda: called.append("curses"))
    monkeypatch.setattr(app_module, "restart_process", lambda: called.append("restart"))
    app.action_update(True)
    app.task_thread.join(timeout=3)
    assert not app.task_thread.is_alive()
    assert called == []
    assert app.restart_requested.is_set() is (outcome == "success")
    if outcome != "exception":
        assert app.output_lines[0].startswith("✓" if outcome == "success" else "✗")
    assert app.busy is (outcome == "success")
    if outcome != "success":
        assert app.busy_title == ""
        assert app.status == "Update failed"


def test_main_loop_owns_restart_and_recovers_exec_failure(monkeypatch):
    screen = PromptScreen([ord("q")])
    screen.keypad = lambda value: None
    app = PocketNetApp(stdscr=screen)
    app.restart_requested.set()
    app.set_busy_state("Update", "Restarting")
    calls = []
    for name in ("curs_set", "noecho", "cbreak"):
        monkeypatch.setattr(app_module.curses, name, lambda *args: None)
    monkeypatch.setattr(app, "init_colors", lambda: None)
    monkeypatch.setattr(app, "draw", lambda: None)
    monkeypatch.setattr(app_module.curses, "endwin", lambda: calls.append(threading.current_thread()))

    def fail():
        calls.append(threading.current_thread())
        raise OSError("exec failed")

    monkeypatch.setattr(app_module, "restart_process", fail)
    app.run()
    assert calls == [threading.current_thread()] * 2
    assert not app.busy and not app.restart_requested.is_set()
    assert "Restart failed: exec failed" in app.output_lines


@pytest.mark.parametrize("interrupted", [False, True])
def test_quit_stops_and_joins_active_worker(monkeypatch, interrupted):
    screen = PromptScreen([KeyboardInterrupt() if interrupted else ord("q")])
    screen.keypad = lambda value: None
    app = PocketNetApp(stdscr=screen)
    entered = threading.Event()

    def work():
        entered.set()
        assert app.stop_event.wait(2)
        return ["stopped"]

    for name in ("curs_set", "noecho", "cbreak"):
        monkeypatch.setattr(app_module.curses, name, lambda *args: None)
    monkeypatch.setattr(app, "init_colors", lambda: None)
    monkeypatch.setattr(app, "draw", lambda: None)
    app.start_task("Wait", work)
    try:
        assert entered.wait(2)
        if interrupted:
            with pytest.raises(KeyboardInterrupt):
                app.run()
        else:
            app.run()
        assert not app.task_thread.is_alive()
        assert not app.busy
    finally:
        app.stop_running_process()
        app.task_thread.join(timeout=3)


def test_repeat_without_history_does_not_launch_selected_action(monkeypatch):
    screen = PromptScreen([ord("r"), ord("q")])
    screen.keypad = lambda value: None
    app = PocketNetApp(screen)
    for name in ("curs_set", "noecho", "cbreak"):
        monkeypatch.setattr(app_module.curses, name, lambda *args: None)
    monkeypatch.setattr(app, "init_colors", lambda: None)
    monkeypatch.setattr(app, "draw", lambda: None)
    monkeypatch.setattr(app, "run_selected", lambda **kw: pytest.fail("unexpected dispatch"))
    app.run()
    assert "No previous action" in app.status


def test_busy_category_navigation_remains_available():
    app = PocketNetApp(stdscr=DummyScreen())
    app.busy = True
    app.menu_visible = True
    app.selected_menu_row = 2
    app.run_selected(True)
    assert "Network" in app.expanded_categories
    assert app.busy


def test_timed_bluetooth_stop_does_not_report_setup_failure(monkeypatch):
    app = PocketNetApp(stdscr=DummyScreen())
    proc = FakeProcess()
    hints = []

    def wait(timeout=None):
        proc.waited = True
        proc.returncode = -15
        return -15

    proc.wait = wait
    monkeypatch.setattr(app_module, "command_exists", lambda name: False)
    monkeypatch.setattr(app_module.subprocess, "Popen", lambda *args, **kwargs: proc)
    monkeypatch.setattr(app.stop_event, "wait", lambda timeout: None)
    monkeypatch.setattr(app, "_stream_lines", lambda *args: iter(()))
    monkeypatch.setattr(app_module, "bluetooth_setup_hint_text", lambda: hints.append("setup") or ["hint"])
    app.start_bluetooth_scan(duration=1)
    finish_task(app)
    assert proc.terminated and proc.waited
    assert hints == []


def test_serial_non_tty_initialization_reports_failure(tmp_path, monkeypatch):
    device = tmp_path / "not-a-terminal"
    device.touch()
    app = PocketNetApp(stdscr=PromptScreen([]))
    monkeypatch.setattr(app, "choose_serial_settings", lambda: (str(device), "115200"))
    app.action_serial(True)
    assert not app.busy
    assert app.title == "Serial"
    assert str(device) in "\n".join(app.output_lines)
    assert "dialout" in "\n".join(app.output_lines)


@pytest.mark.parametrize("height,width", [(12, 40), (20, 64), (24, 80), (40, 120)])
def test_workspace_keeps_stop_exit_and_scroll_position_visible(height, width):
    screen = PromptScreen([])
    screen.getmaxyx = lambda: (height, width)
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    app.has_colors = False
    app.busy = True
    app.busy_title = "Ping"
    app.status = "Waiting for " + "a long diagnostic target " * 10
    app.output_density = "verbose"
    app.output_lines = [f"Result {i}" for i in range(100)]
    app.draw()
    rows = {y: text for y, x, text in screen.writes if x == 0}
    assert rows[height - 2].startswith(" Waiting for ")
    assert "Lines 1-" in rows[height - 2]
    assert rows[height - 2].endswith("/100")
    assert "x stop" in rows[height - 1]
    assert rows[height - 1].endswith("q quit")
    assert app.color(app_module.CP_MENU_SELECTED) & app_module.curses.A_REVERSE


def test_narrow_wifi_picker_prioritizes_name_and_signal():
    screen = PromptScreen([])
    screen.getmaxyx = lambda: (12, 40)
    screen.erase = lambda: None
    app = PocketNetApp(screen)
    app.draw_ssid_picker(
        [{"ssid": "Workshop network", "signal_percent": 72, "channel": "6", "security": "WPA2"}],
        0,
    )
    rows = {y: text for y, x, text in screen.writes}
    assert "Workshop network" in rows[4]
    assert "72%" in rows[4]
    assert "WPA2 ch 6" in rows[10]
    assert rows[11].endswith("q back")


def test_long_secret_prompt_keeps_label_and_cancel_visible(monkeypatch):
    screen = PromptScreen([ord("z")] * 100 + [27])
    screen.getmaxyx = lambda: (12, 40)
    app = PocketNetApp(screen)
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    assert app.prompt_secret("Wi-Fi password") is None
    assert "Wi-Fi password" in screen.writes[-3][2]
    assert screen.writes[-3][2].endswith("Esc=cancel")
    assert screen.writes[-1][2].startswith("> ***")
    assert all("z" not in text for _, _, text in screen.writes)
