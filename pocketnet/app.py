#!/usr/bin/env python3
"""
PocketNet TUI - compact network diagnostics for Raspberry Pi OS terminals.

Designed for small handheld terminals such as the Waveshare PocketTerm35.
Uses only the Python standard library plus common Linux commands such as
ip, ping, tracepath/traceroute, iw, nmcli, tcpdump, bluetoothctl, speedtest-cli, and getent when available.
"""

from __future__ import annotations

import codecs
from collections import deque
import curses
import datetime as _dt
import json
import os
import re
import select
import subprocess
import tempfile
import termios
import threading
import time
import traceback
import unicodedata
import zipfile
from pathlib import Path
from typing import Callable, Iterable, NamedTuple

from .bluetooth import (
    bluetooth_controllers,
    bluetooth_missing_text,
    bluetooth_setup_hint_text,
    bluetoothctl_preamble_commands,
    clean_terminal_line,
    format_bluetooth_controllers,
    is_useful_bluetooth_line,
)
from .commands import cancellation_scope, command_exists, run_cmd
from .comparison import COMPARISON_TITLE, compare_saved_runs, scan_saved_runs
from .profiles import PROFILE_FIELDS, decode_profiles, encode_profiles, validate_profile
from .config import (
    APP_NAME,
    COLOR_THEMES,
    CATEGORY_ORDER,
    COMPACT_LABELS,
    DEFAULT_HTTP_URL,
    DEFAULT_PORTS,
    DENSITY_LEVELS,
    MENU_CATEGORIES,
    MENU_WIDTH,
    QUICK_SHORTCUTS,
    VERSION,
    compact_mode_for_size,
    large_text_mode_for_size,
    load_config,
    save_config,
)
from .diagnostics import (
    collect_dashboard,
    default_gateway,
    default_interface,
    detect_default_cidr,
    dns_lookup,
    ethtool_status,
    ethernet_interfaces,
    ethernet_link_sample,
    ethernet_monitor_lines,
    help_text,
    http_check,
    local_dashboard,
    installed_tools,
    health_check,
    lan_scan,
    iperf3_client_test,
    netbird_control,
    normalize_dns_server,
    now_stamp,
    parse_ping_count,
    ping_test,
    scan_lan_hosts,
    quick_check,
    section,
    reverse_dns_lookup,
    redact_http_url,
    speedtest_cli_test,
    tcp_port_check,
    trace_route,
    ttyd_control,
    wifi_status,
)
from .results import DiagnosticResult, diagnostic_from_lines
from .serial_terminal import (
    COMMON_BAUDS,
    close_serial_device,
    list_serial_devices,
    open_serial_device,
    serial_permission_help,
)
from .updates import git_pull, repository_root, request_reboot, restart_process, run_install_script_interactive
from .wireless import (
    passive_signal_sample,
    scan_wifi_networks,
    tcpdump_has_capture_permission,
    tcpdump_permission_text,
    wifi_join_missing_text,
    wifi_join_network,
    wifi_ap_signal_sample,
    wifi_scan,
    wifi_signal_sample,
    wireless_interfaces,
)



# Curses color pair IDs. The app still works on monochrome terminals;
# color() falls back to the supplied text attribute when colors are unavailable.
CP_HEADER = 1
CP_MENU_TITLE = 2
CP_MENU_ITEM = 3
CP_MENU_SELECTED = 4
CP_PANEL_TITLE = 5
CP_OK = 6
CP_WARN = 7
CP_ERROR = 8
CP_INFO = 9
CP_DIM = 10
CP_BORDER = 11
CP_STATUS = 12
CP_PROMPT = 13
COMMON_TARGETS = ("1.1.1.1", "8.8.8.8")
COMMON_PORT_SETS = ("22,80,443", "22", "53", "80,443", DEFAULT_PORTS)
NETBIRD_ACTIONS = ("status", "up", "down", "toggle")
COLOR_THEME_PALETTES: dict[str, dict[int, tuple[int, int]]] = {
    "default": {
        CP_HEADER: (-1, -1),
        CP_MENU_TITLE: (-1, -1),
        CP_MENU_ITEM: (-1, -1),
        CP_MENU_SELECTED: (curses.COLOR_BLACK, curses.COLOR_CYAN),
        CP_PANEL_TITLE: (-1, -1),
        CP_OK: (curses.COLOR_GREEN, -1),
        CP_WARN: (curses.COLOR_YELLOW, -1),
        CP_ERROR: (curses.COLOR_RED, -1),
        CP_INFO: (-1, -1),
        CP_DIM: (-1, -1),
        CP_BORDER: (-1, -1),
        CP_STATUS: (-1, -1),
        CP_PROMPT: (curses.COLOR_BLACK, curses.COLOR_WHITE),
    },
    "dark": {
        CP_HEADER: (curses.COLOR_WHITE, -1),
        CP_MENU_TITLE: (curses.COLOR_WHITE, -1),
        CP_MENU_ITEM: (curses.COLOR_WHITE, -1),
        CP_MENU_SELECTED: (curses.COLOR_BLACK, curses.COLOR_GREEN),
        CP_PANEL_TITLE: (curses.COLOR_WHITE, -1),
        CP_OK: (curses.COLOR_GREEN, -1),
        CP_WARN: (curses.COLOR_YELLOW, -1),
        CP_ERROR: (curses.COLOR_RED, -1),
        CP_INFO: (curses.COLOR_WHITE, -1),
        CP_DIM: (curses.COLOR_WHITE, -1),
        CP_BORDER: (curses.COLOR_WHITE, -1),
        CP_STATUS: (curses.COLOR_WHITE, -1),
        CP_PROMPT: (curses.COLOR_BLACK, curses.COLOR_CYAN),
    },
    "contrast": {
        CP_HEADER: (curses.COLOR_YELLOW, -1),
        CP_MENU_TITLE: (curses.COLOR_YELLOW, -1),
        CP_MENU_ITEM: (curses.COLOR_WHITE, -1),
        CP_MENU_SELECTED: (curses.COLOR_BLACK, curses.COLOR_YELLOW),
        CP_PANEL_TITLE: (curses.COLOR_WHITE, -1),
        CP_OK: (curses.COLOR_GREEN, -1),
        CP_WARN: (curses.COLOR_YELLOW, -1),
        CP_ERROR: (curses.COLOR_RED, -1),
        CP_INFO: (curses.COLOR_WHITE, -1),
        CP_DIM: (curses.COLOR_WHITE, -1),
        CP_BORDER: (curses.COLOR_WHITE, -1),
        CP_STATUS: (curses.COLOR_BLACK, curses.COLOR_YELLOW),
        CP_PROMPT: (curses.COLOR_BLACK, curses.COLOR_WHITE),
    },
    "mono": {
        CP_HEADER: (curses.COLOR_WHITE, -1),
        CP_MENU_TITLE: (curses.COLOR_WHITE, -1),
        CP_MENU_ITEM: (curses.COLOR_WHITE, -1),
        CP_MENU_SELECTED: (curses.COLOR_BLACK, curses.COLOR_WHITE),
        CP_PANEL_TITLE: (curses.COLOR_WHITE, -1),
        CP_OK: (curses.COLOR_WHITE, -1),
        CP_WARN: (curses.COLOR_WHITE, -1),
        CP_ERROR: (curses.COLOR_WHITE, -1),
        CP_INFO: (curses.COLOR_WHITE, -1),
        CP_DIM: (curses.COLOR_WHITE, -1),
        CP_BORDER: (curses.COLOR_WHITE, -1),
        CP_STATUS: (curses.COLOR_BLACK, curses.COLOR_WHITE),
        CP_PROMPT: (curses.COLOR_BLACK, curses.COLOR_WHITE),
    },
}


# xterm 256-color indices; leave the terminal's own palette untouched.
FIELD_PALETTE = {
    CP_HEADER: (255, 235), CP_MENU_TITLE: (80, 233), CP_MENU_ITEM: (254, 233),
    CP_MENU_SELECTED: (233, 80), CP_PANEL_TITLE: (255, 233), CP_OK: (84, 233),
    CP_WARN: (222, 233), CP_ERROR: (210, 233), CP_INFO: (253, 233),
    CP_DIM: (250, 233), CP_BORDER: (67, 233), CP_STATUS: (253, 235),
    CP_PROMPT: (233, 159),
}


SIGNAL_POLLS = 30


class SignalFrame(NamedTuple):
    ssid: str
    details: str
    readings: tuple[int | None, ...]
    count: int
    total: int
    low: int
    high: int
    low_at: str
    sampled_at: str


def build_profile_bar(target: str, status: str, density: str, compact: bool, busy: bool) -> str:
    busy_mark = "*" if busy else ""
    status_suffix = f" | {status}" if status else ""
    if compact:
        return f"PN {VERSION}{busy_mark} | tgt {target} | {density}{status_suffix}"
    return f" {APP_NAME} {VERSION}{busy_mark} | target={target} | density={density}{status_suffix} "


def summarize_result_lines(title: str, lines: list[str]) -> list[str]:
    """Put a compact status summary before verbose command output."""
    if lines and lines[0].startswith(("✓ ", "! ", "✗ ")):
        return lines
    return diagnostic_from_lines(title, lines).as_display_lines()


def signal_strength_pair(percent: int) -> int:
    if percent >= 70:
        return CP_OK
    if percent >= 40:
        return CP_WARN
    return CP_ERROR


def _signal_details(sample: dict[str, str | int]) -> str:
    channel = sample.get("channel")
    parts = [f"ch {channel}" if channel else ""]
    parts.extend(str(sample.get(key, "")) for key in ("rate", "security", "iface", "bssid", "source"))
    return " ".join(filter(None, parts))


def signal_history_lines(
    history: list[dict[str, str | int] | None],
    aggregates: tuple[int, int, int, int] | None = None,
) -> list[str]:
    latest = history[0] if history else None
    samples = [int(sample.get("signal", 0)) for sample in history if sample]
    lines = [f"Wi-Fi signal monitor at {now_stamp()}"]
    if latest:
        ssid = str(latest.get("ssid", "unknown"))
        signal = int(latest.get("signal", 0))
        details = _signal_details(latest)
        trend = ""
        if len(samples) >= 2:
            trend = "↑" if samples[0] > samples[1] else "↓" if samples[0] < samples[1] else "→"
        lines.append(f"Now: {signal}% {trend}  SSID: {ssid}")
        if details:
            lines.append(details)
    else:
        lines.append("No current Wi-Fi signal sample.")
    if aggregates is None and samples:
        aggregates = (len(samples), sum(samples), min(samples), max(samples))
    if aggregates and aggregates[0]:
        count, total, minimum, maximum = aggregates
        lines.append(f"Min/Avg/Max: {minimum}% / {total / count:.0f}% / {maximum}%")
    lines.append("")
    lines.append("History newest at top; x stops.")
    lines += section("Signal history")
    for sample in history[:6]:
        if not sample:
            lines.append("--  no sample")
            continue
        signal = int(sample.get("signal", 0))
        bars = "█" * max(1, signal // 5)
        lines.append(f"{signal:3d}% {bars}")
    return lines


def _cell_width(char: str) -> int:
    if unicodedata.combining(char) or unicodedata.category(char) in ("Mn", "Me"):
        return 0
    return 2 if unicodedata.east_asian_width(char) in ("W", "F") else 1


def _cells(text: str) -> int:
    return len(text) if text.isascii() else sum(map(_cell_width, text))


def truncate_line(line: str, width: int) -> str:
    if width <= 0:
        return ""
    if line.isascii():
        if len(line) <= width:
            return line
        return line[:width - 1].rstrip() + "…"
    used = end = 0
    for index, char in enumerate(line):
        used += _cell_width(char)
        if used > width:
            return line[:end].rstrip() + "…"
        if used < width:
            end = index + 1
    return line


def _input_tail(text: str, width: int) -> str:
    if text.isascii():
        return text[-width:]
    for index in range(len(text) - 1, -1, -1):
        width -= _cell_width(text[index])
        if width < 0:
            return text[index + 1:]
    return text


def _field(text: str, width: int) -> str:
    text = truncate_line(text, width)
    return text + " " * (width - _cells(text))


def visible_range_status(scroll: int, visible_rows: int, total_rows: int) -> str:
    if total_rows <= 0:
        return "Lines 0/0"
    start = min(total_rows, max(1, scroll + 1))
    end = min(total_rows, scroll + max(1, visible_rows))
    return f"Lines {start}-{end}/{total_rows}"


def parse_history_values(raw: str | bool | None) -> list[str]:
    if not isinstance(raw, str) or not raw:
        return []
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = [item for item in raw.split("|") if item]
    if not isinstance(data, list):
        return []
    return [str(item) for item in data if str(item).strip()]


def encode_history_values(values: list[str]) -> str:
    return json.dumps(values[:8])


def mdns_summary_lines(
    sender_counts: dict[str, int],
    service_counts: dict[str, int],
    hostnames: list[str],
    latest_announcements: list[str],
) -> list[str]:
    lines = section("mDNS summary")
    if sender_counts:
        lines.append("Top senders:")
        for host, count in sorted(sender_counts.items(), key=lambda item: (-item[1], item[0]))[:5]:
            lines.append(f"- {host}: {count}")
    if service_counts:
        lines.append("Services:")
        for service, count in sorted(service_counts.items(), key=lambda item: (-item[1], item[0]))[:5]:
            lines.append(f"- {service}: {count}")
    if hostnames:
        lines.append("Hostnames: " + ", ".join(hostnames[:6]))
    if latest_announcements:
        lines.append("Latest:")
        lines.extend(f"- {item}" for item in latest_announcements[:4])
    return lines if len(lines) > 1 else lines + ["No mDNS packets summarized yet."]


def menu_scroll_start(total_items: int, selected: int, visible_rows: int) -> int:
    """Return the first visible menu index that keeps selected visible."""
    if total_items <= 0 or visible_rows <= 0:
        return 0
    selected = max(0, min(selected, total_items - 1))
    max_start = max(0, total_items - visible_rows)
    if selected >= visible_rows:
        return min(max_start, selected - visible_rows + 1)
    return 0


class PocketNetApp:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.selected = 0
        self.selected_menu_row = 0
        self.scroll = 0
        self.status = "Ready"
        self.busy = False
        self.lock = threading.Lock()
        self.task_thread: threading.Thread | None = None
        self.current_proc: subprocess.Popen | None = None
        self.busy_title = ""
        self.busy_started_at = 0.0
        self.stop_event = threading.Event()
        self.restart_requested = threading.Event()
        self.config_warning = ""
        self.log_error = ""
        self.picker_scanning = False
        self.has_colors = False
        self.signal_frame: SignalFrame | None = None
        self.blocks = getattr(stdscr, "encoding", "ascii").lower().replace("-", "") == "utf8"
        self.config = load_config()
        self.output_density = str(self.config["output_density"])
        self.menu_category = str(self.config.get("menu_category", "All"))
        self.compact_setting = self.config.get("compact_mode", "auto")
        self.large_text_setting = self.config.get("large_text_mode", "auto")
        self.color_theme = str(self.config.get("color_theme", "default"))
        menu_visible_config = self.config.get("menu_visible", False)
        self.menu_visible = menu_visible_config if isinstance(menu_visible_config, bool) else str(menu_visible_config).strip().lower() not in {"0", "false", "no", "off", "hidden"}
        expanded = str(self.config.get("expanded_categories", ""))
        self.expanded_categories = {item for item in expanded.split(",") if item in MENU_CATEGORIES and item != "All"}
        self.target = str(self.config.get("target", "1.1.1.1"))
        self.dns_host = str(self.config.get("dns_host", "raspberrypi.com"))
        self.dns_server = str(self.config.get("dns_server", ""))
        self.ports = str(self.config.get("ports", DEFAULT_PORTS))
        self.ping_count = str(self.config.get("ping_count", "6"))
        self.url = str(self.config.get("url", DEFAULT_HTTP_URL))
        default_cidr, self.output_lines = self._startup_view()
        self.cidr = str(self.config.get("cidr", "")) or default_cidr
        self.serial_device = str(self.config.get("serial_device", ""))
        self.serial_baud = str(self.config.get("serial_baud", "115200"))
        self.recent_targets = parse_history_values(self.config.get("recent_targets"))
        self.recent_ports = parse_history_values(self.config.get("recent_ports"))
        self.recent_urls = parse_history_values(self.config.get("recent_urls"))
        self.recent_cidrs = parse_history_values(self.config.get("recent_cidrs"))
        self.last_action_runner: Callable[[], None] | None = None
        self.title = "Dashboard"
        self.menu: list[tuple[str, Callable[[bool], None]]] = [
            ("Dashboard", self.action_dashboard),
            ("Quick check", self.action_quick_check),
            ("Ping", self.action_ping),
            ("DNS lookup", self.action_dns),
            ("TCP ports", self.action_tcp),
            ("HTTP check", self.action_http),
            ("Trace route", self.action_trace),
            ("LAN scan", self.action_lan),
            ("Speedtest", self.action_speedtest),
            ("iperf3", self.action_iperf3),
            ("ethtool", self.action_ethtool),
            ("Link monitor", self.action_link_monitor),
            ("Status", self.action_wifi),
            ("SSID list", self.action_wifi_scan),
            ("Signal", self.action_signal),
            ("Wi-Fi Join", self.action_join_wifi),
            ("NetBird", self.action_netbird),
            ("ttyd", self.action_ttyd),
            ("Bluetooth scan", self.action_bluetooth_scan),
            ("mDNS traffic", self.action_mdns_traffic),
            ("Tool check", self.action_tools),
            ("Health", self.action_health),
            ("Serial", self.action_serial),
            ("SSH", self.action_ssh),
            ("Themes", self.action_themes),
            ("Profiles", self.action_profiles),
            ("Compare runs", self.action_compare),
            ("Export", self.action_export),
            ("Help", self.action_help),
            ("Reinstall", self.action_reinstall),
            ("Update", self.action_update),
            ("Reboot", self.action_reboot),
        ]

    @staticmethod
    def _startup_view() -> tuple[str, list[str]]:
        cidr, lines = local_dashboard()
        link = passive_signal_sample()
        if link:
            lines.append(f"Wi-Fi       {link['signal']}% on {link['iface']}")
        lines += ["", "Connectivity not tested", "1, Enter: Quick check", "", "== Select a tool =="]
        choices = [f"{key} {COMPACT_LABELS.get(name, name)}" for key, name in QUICK_SHORTCUTS.items()]
        lines.extend(f"{first:<12}{second}" for first, second in zip(choices[:4], choices[4:]))
        return cidr, lines

    def run(self) -> None:
        curses.curs_set(0)
        curses.noecho()
        curses.cbreak()
        self.stdscr.keypad(True)
        self.stdscr.nodelay(True)
        self.stdscr.timeout(100)
        self.init_colors()
        try:
            self._event_loop()
        finally:
            self.stop_running_process()
            if self.task_thread:
                self.task_thread.join(timeout=2)

    def _event_loop(self) -> None:
        while True:
            if self.restart_requested.is_set():
                self.restart_requested.clear()
                if self.task_thread:
                    self.task_thread.join()
                try:
                    curses.endwin()
                    restart_process()
                except Exception as exc:
                    self.clear_busy_state(f"Restart failed: {exc}")
                    self.output_lines.append(self.status)
            self.draw()
            key = self.stdscr.getch()
            if key == -1:
                continue
            if key in (ord("?"), curses.KEY_F1):
                self.show_context_help("menu" if self.menu_visible else "output")
                continue
            if key in (ord("q"), ord("Q")):
                return
            if key in (ord("x"), ord("X")):
                self.stop_running_process()
            elif key in (curses.KEY_UP, ord("k"), ord("K")):
                if self.menu_visible:
                    self.move_selection(-1)
                else:
                    self.scroll = max(0, self.scroll - 1)
            elif key in (curses.KEY_DOWN, ord("j"), ord("J")):
                if self.menu_visible:
                    self.move_selection(1)
                else:
                    self.scroll += 1
            elif key in (ord("m"), ord("M")):
                self.toggle_menu_visible()
            elif key in (9,):
                self.cycle_menu_category(1)
            elif key in (ord("v"), ord("V")):
                self.cycle_output_density()
            elif ord("1") <= key <= ord("8"):
                selected = self.select_quick_shortcut(chr(key))
                if selected:
                    self.status = f"Selected: {selected}"
            elif key in (curses.KEY_NPAGE,):
                self.scroll += 10
            elif key in (curses.KEY_PPAGE,):
                self.scroll = max(0, self.scroll - 10)
            elif key in (curses.KEY_HOME,):
                self.scroll = 0
            elif key in (curses.KEY_END,):
                self.scroll = 10**6
            elif key in (ord("s"), ord("S")):
                self.save_output()
            elif key in (ord("c"), ord("C")):
                self.action_compare(True)
            elif key in (ord("p"), ord("P")):
                self.action_profiles(True)
            elif key in (ord("t"), ord("T")):
                if self.busy:
                    self.status = "A test is already running"
                    continue
                value = self.choose_target_value("Default")
                if value:
                    self.note_target(value)
                    self.save_recent_config()
                    self.status = f"Default target set to {value}"
            elif key in (ord("r"), ord("R")):
                self.repeat_last_action()
            elif key in (curses.KEY_ENTER, 10, 13):
                self.run_selected(prompt=True)


    def init_colors(self) -> None:
        """Initialize a bright but readable palette for small terminals."""
        self.has_colors = False
        try:
            curses.start_color()
            curses.use_default_colors()
            self.has_colors = curses.has_colors()
            if not self.has_colors:
                return
            palette = COLOR_THEME_PALETTES.get(self.color_theme, COLOR_THEME_PALETTES["default"])
            if self.color_theme == "default" and curses.COLORS >= 256:
                palette = FIELD_PALETTE
            for pair_id, (fg, bg) in palette.items():
                curses.init_pair(pair_id, fg, bg)
            self.stdscr.bkgd(" ", self.color(CP_MENU_ITEM))
        except curses.error:
            self.has_colors = False

    def color(self, pair_id: int, extra: int = curses.A_NORMAL) -> int:
        if getattr(self, "has_colors", False):
            return curses.color_pair(pair_id) | extra
        return extra | curses.A_REVERSE if pair_id == CP_MENU_SELECTED else extra

    def signal_percent_attr(self, percent: int) -> int:
        """Color-code Wi-Fi signal percentages and signal history rows."""
        return self.color(signal_strength_pair(percent), curses.A_BOLD)

    def line_attr(self, line: str) -> int:
        """Pick colors for output content without requiring ANSI escapes."""
        stripped = line.strip()
        if not stripped:
            return curses.A_NORMAL
        counter = re.match(r"(?:rx|tx)_(?:errors|dropped): (\d+)(?:\s|$)", stripped)
        if counter:
            return self.color(CP_WARN) if counter[1].lstrip("0") else curses.A_NORMAL
        if stripped.startswith("==") and stripped.endswith("=="):
            return self.color(CP_PANEL_TITLE, curses.A_BOLD)
        if re.search(r"(^|\s)(\d{1,3})%(?=\s+ch\s)", line):
            # SSID-list rows get the percentage itself highlighted by draw_output_line().
            # Keep the rest of the row readable and neutral.
            return curses.A_NORMAL
        signal_match = re.match(r"\s*(\d{1,3})%\s+", line)
        if signal_match:
            return self.signal_percent_attr(max(0, min(100, int(signal_match.group(1)))))
        if stripped.startswith("✓ "):
            return self.color(CP_OK, curses.A_BOLD)
        if stripped.startswith("✗ "):
            return self.color(CP_ERROR, curses.A_BOLD)
        if stripped.startswith("! "):
            return self.color(CP_WARN)
        if stripped.startswith(";; ->>HEADER<<-"):
            status = re.search(r"\bstatus: (\w+)(?:,|$)", stripped)
            return self.color(CP_ERROR, curses.A_BOLD) if status and status[1] != "NOERROR" else curses.A_NORMAL
        if stripped.startswith(("Error:", "Lookup failed:", "Invalid CIDR:", "Internal error:", "Save failed:")):
            return self.color(CP_ERROR, curses.A_BOLD)
        if stripped.startswith(("$", "sudo ", "ip ", "ping ", "trace", "speedtest", "nmcli ", "netbird ", "rfkill", "dig ")):
            return self.color(CP_INFO)
        if ":" in stripped[:24] or stripped.startswith(("Time", "Host", "Uptime", "Started")):
            return self.color(CP_INFO)
        return curses.A_NORMAL

    def draw_output_line(self, y: int, x: int, text: str, width: int) -> None:
        """Draw a result line, with special inline coloring for signal percentages."""
        base_attr = self.line_attr(text)
        if text.startswith("== ") and text.endswith(" ==") and self.busy_title != "Serial":
            text = text[3:-3]
        self.safe_addstr(y, x, text, base_attr)

        match = re.search(r"(^|\s)(\d{1,3})%(?=\s+ch\s)|Now:\s+(\d{1,3})%", text)
        if not match:
            return
        group_index = 2 if match.group(2) is not None else 3
        pct_text = match.group(group_index) or "0"
        try:
            pct = max(0, min(100, int(pct_text)))
        except ValueError:
            return

        start = _cells(text[:match.start(group_index)])
        token = pct_text + "%"
        if start >= width:
            return
        self.safe_addstr(y, x + start, token[: max(0, width - start)], self.signal_percent_attr(pct))

    def menu_label(self, label: str, compact: bool = False) -> str:
        return COMPACT_LABELS.get(label, label) if compact else label

    def menu_group_order(self) -> list[str]:
        if self.menu_category in MENU_CATEGORIES and self.menu_category != "All":
            return [self.menu_category]
        return [category for category in CATEGORY_ORDER if category != "All"]

    def category_for_label(self, label: str) -> str | None:
        for category, labels in MENU_CATEGORIES.items():
            if category != "All" and label in labels:
                return category
        return None

    def visible_menu_indices(self, category: str | None = None) -> list[int]:
        category = category or self.menu_category
        if category not in MENU_CATEGORIES or category == "All":
            return list(range(len(self.menu)))
        labels = set(MENU_CATEGORIES[category])
        return [idx for idx, (label, _action) in enumerate(self.menu) if label in labels]

    def uncategorized_menu_indices(self) -> list[int]:
        categorized = {
            label
            for category, labels in MENU_CATEGORIES.items()
            if category != "All"
            for label in labels
        }
        return [idx for idx, (label, _action) in enumerate(self.menu) if label not in categorized]

    def menu_rows(self) -> list[tuple[str, str, int]]:
        rows: list[tuple[str, str, int]] = []
        if self.menu_category == "All":
            rows.extend(("action", self.menu[idx][0], idx) for idx in self.uncategorized_menu_indices())
        for category in self.menu_group_order():
            labels = MENU_CATEGORIES.get(category, [])
            rows.append(("category", category, -1))
            if category in self.expanded_categories:
                label_set = set(labels)
                rows.extend(("action", label, idx) for idx, (label, _action) in enumerate(self.menu) if label in label_set)
        return rows

    def selected_menu_entry(self) -> tuple[str, str, int] | None:
        rows = self.menu_rows()
        if not rows:
            return None
        if self.selected_menu_row >= len(rows):
            self.selected_menu_row = len(rows) - 1
        return rows[self.selected_menu_row]

    def sync_menu_row_to_selected(self) -> None:
        rows = self.menu_rows()
        for row_index, (_kind, _label, idx) in enumerate(rows):
            if idx == self.selected:
                self.selected_menu_row = row_index
                return
        self.selected_menu_row = 0

    def selected_label(self) -> str:
        return self.menu[self.selected][0]

    def move_selection(self, delta: int) -> None:
        rows = self.menu_rows()
        if not rows:
            return
        self.selected_menu_row = (self.selected_menu_row + delta) % len(rows)
        kind, _label, idx = rows[self.selected_menu_row]
        if kind == "action":
            self.selected = idx

    def toggle_selected_category(self) -> bool:
        entry = self.selected_menu_entry()
        if not entry or entry[0] != "category":
            return False
        category = entry[1]
        if category in self.expanded_categories:
            self.expanded_categories.remove(category)
            self.status = f"Collapsed {category}"
        else:
            self.expanded_categories.add(category)
            self.status = f"Expanded {category}"
        self.save_recent_config()
        return True

    def select_quick_shortcut(self, key: str) -> str | None:
        if self.busy:
            self.status = "A test is already running"
            return None
        label = QUICK_SHORTCUTS.get(key)
        if not label:
            return None
        for idx, (menu_label, _action) in enumerate(self.menu):
            if menu_label == label:
                self.selected = idx
                category = self.category_for_label(label)
                if category:
                    self.expanded_categories.add(category)
                if idx not in self.visible_menu_indices():
                    self.menu_category = "All"
                self.sync_menu_row_to_selected()
                self.save_recent_config()
                return label
        return None

    def save_recent_config(self) -> None:
        self.config.update(
            {
                "output_density": self.output_density,
                "menu_category": self.menu_category,
                "menu_visible": self.menu_visible,
                "color_theme": self.color_theme,
                "expanded_categories": ",".join(category for category in CATEGORY_ORDER if category in self.expanded_categories),
                "target": self.target,
                "dns_host": self.dns_host,
                "dns_server": self.dns_server,
                "ports": self.ports,
                "ping_count": self.ping_count,
                "url": self.url,
                "cidr": self.cidr,
                "serial_device": self.serial_device,
                "serial_baud": self.serial_baud,
                "recent_targets": encode_history_values(self.recent_targets),
                "recent_ports": encode_history_values(self.recent_ports),
                "recent_urls": encode_history_values(self.recent_urls),
                "recent_cidrs": encode_history_values(self.recent_cidrs),
            }
        )
        try:
            save_config(self.config)
            self.config_warning = ""
        except OSError as exc:
            self.config_warning = f"Config save failed: {exc}"

    def remember_history_value(self, values: list[str], value: str, limit: int = 8) -> None:
        text = value.strip()
        if not text:
            return
        if text in values:
            values.remove(text)
        values.insert(0, text)
        del values[limit:]

    def note_target(self, value: str) -> None:
        self.target = value
        self.remember_history_value(self.recent_targets, value)

    def note_ports(self, value: str) -> None:
        self.ports = value
        self.remember_history_value(self.recent_ports, value)

    def note_url(self, value: str) -> None:
        self.url = value
        self.remember_history_value(self.recent_urls, value)

    def note_cidr(self, value: str) -> None:
        self.cidr = value
        self.remember_history_value(self.recent_cidrs, value)

    def session_log_dir(self) -> Path:
        path = Path.home() / "pocketnet_logs"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def record_result_snapshot(self, title: str, lines: list[str]) -> Path | None:
        try:
            slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_") or "session"
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.session_log_dir(),
                prefix=f"{_dt.datetime.now():%Y%m%d_%H%M%S}_{slug}_", suffix=".txt", delete=False,
            ) as handle:
                handle.write(f"{APP_NAME} {VERSION}\nTitle: {title}\nSaved: {now_stamp()}\n\n" + "\n".join(lines) + "\n")
            self.log_error = ""
            return Path(handle.name)
        except OSError as exc:
            self.log_error = f"Save failed: {exc}"
            return None

    def _publish_snapshot(self, title: str, lines: list[str]) -> None:
        path = self.record_result_snapshot(title, lines)
        message = f"Saved session log: {path}" if path else self.log_error
        with self.lock:
            self.output_lines = [*lines, "", message]
            self.scroll = 0

    def export_support_bundle(self, title: str | None = None, lines: list[str] | None = None) -> Path:
        if title is None or lines is None:
            with self.lock:
                title = self.title
                lines = list(self.output_lines)
        if title == "Profiles":
            lines = ["Profile details omitted for privacy."]
        root = self.session_log_dir()
        handle = tempfile.NamedTemporaryFile(
            dir=root, prefix="pocketnet_bundle_", suffix=".zip", delete=False,
        )
        zip_path = Path(handle.name)
        try:
            with handle, zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("current.txt", f"{APP_NAME} {VERSION}\nTitle: {title}\nSaved: {now_stamp()}\n\n" + "\n".join(lines) + "\n")
                for name, collect in (
                    ("dashboard", collect_dashboard),
                    ("tools", installed_tools),
                    ("health", health_check),
                    ("wifi_status", wifi_status),
                    ("netbird", lambda: netbird_control("status")),
                    ("ttyd", lambda: ttyd_control("status")),
                ):
                    archive.writestr(f"{name}.txt", "\n".join(collect()) + "\n")
        except BaseException:
            zip_path.unlink(missing_ok=True)
            raise
        return zip_path

    def maintenance_preview(self, title: str, description: str) -> list[str]:
        repo = repository_root()
        branch = "unknown"
        if repo and (repo / ".git").exists():
            branch = run_cmd(["git", "-C", str(repo), "--git-dir=.git", "rev-parse", "--abbrev-ref", "HEAD"], timeout=5).output.strip()
        return [
            title,
            "",
            description,
            "",
            f"Version: {VERSION}",
            f"Install path: {repo or 'no PocketNet checkout'}",
            f"Git branch: {branch}",
        ]

    def _show_result(self, title: str, lines: list[str], status: str) -> None:
        with self.lock:
            self.title = title
            self.output_lines = lines
            self.status = status
            self.scroll = 0

    def set_busy_state(self, title: str, status: str) -> None:
        self.busy = True
        self.busy_title = title
        self.busy_started_at = time.monotonic()
        self.title = title
        self.status = status
        self.scroll = 0

    def clear_busy_state(self, status: str) -> None:
        self.busy_title = ""
        self.busy_started_at = 0.0
        self.status = status
        self.busy = False

    def cycle_output_density(self) -> str:
        idx = DENSITY_LEVELS.index(self.output_density) if self.output_density in DENSITY_LEVELS else 1
        self.output_density = DENSITY_LEVELS[(idx + 1) % len(DENSITY_LEVELS)]
        self.status = f"Density: {self.output_density}"
        self.save_recent_config()
        return self.output_density

    def cycle_menu_category(self, delta: int = 1) -> str:
        idx = CATEGORY_ORDER.index(self.menu_category) if self.menu_category in CATEGORY_ORDER else 0
        self.menu_category = CATEGORY_ORDER[(idx + delta) % len(CATEGORY_ORDER)]
        if self.menu_category != "All":
            self.expanded_categories.add(self.menu_category)
        visible = self.visible_menu_indices(self.menu_category)
        if visible and self.selected not in visible:
            self.selected = visible[0]
        self.sync_menu_row_to_selected()
        self.status = f"Category: {self.menu_category}"
        self.save_recent_config()
        return self.menu_category

    def toggle_menu_visible(self) -> bool:
        self.menu_visible = not self.menu_visible
        self.status = "Menu shown" if self.menu_visible else "Menu hidden"
        self.save_recent_config()
        return self.menu_visible

    def repeat_last_action(self) -> bool:
        if self.busy:
            self.status = "A test is already running"
            return False
        if not self.last_action_runner:
            self.status = "No previous action to repeat"
            return False
        self.last_action_runner()
        return True

    def contextual_footer_hint(self) -> str:
        if self.picker_scanning:
            return "x cancel  q back  s save"
        if self.busy_title == "Serial":
            return "Esc/Ctrl-] exit"
        if self.busy:
            return "x stop  s save  m " + ("hide" if self.menu_visible else "menu")
        return ""

    def start_task(self, title: str, func: Callable[[], list[str]], *,
                   repeatable: bool = True, save_snapshot: bool = True) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if repeatable:
            self.last_action_runner = lambda: self.start_task(title, func)
        self.stop_event.clear()
        self.set_busy_state(title, f"Running {title}")
        with self.lock:
            self.output_lines = [f"{title}", f"Started: {now_stamp()}", "", "Working..."]

        def worker() -> None:
            try:
                try:
                    with cancellation_scope(self.stop_event):
                        result = summarize_result_lines(title, func())
                except Exception:
                    result = DiagnosticResult(title, "error", ["Internal error:", traceback.format_exc()]).as_display_lines()
                if self.stop_event.is_set():
                    result = [f"! {title}: cancelled (partial results)", *result[1:]]
                if save_snapshot:
                    self._publish_snapshot(title, result)
                else:
                    with self.lock:
                        self.output_lines = result
                        self.scroll = 0
            finally:
                self.clear_busy_state(f"Stopped: {title}" if self.stop_event.is_set() else f"Done: {title}")

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def display_lines(self, lines: list[str], large_text: bool = False) -> list[str]:
        if self.busy_title == "Serial" or self.output_density == "verbose":
            return lines
        if self.output_density == "summary" and "== Details ==" in lines:
            end = lines.index("== Details ==")
            return [line for line in lines[:end] if line.strip()] + ["v Details"]
        visible = lines if len(lines) <= 80 else lines[:80] + ["v Details"]
        if large_text or self.output_density == "summary":
            return [line for line in visible if line.strip() and line != "== Details =="]
        return visible

    def run_selected(self, prompt: bool) -> None:
        if self.menu_visible and self.toggle_selected_category():
            return
        if self.busy:
            self.status = "A test is already running"
            return
        entry = self.selected_menu_entry()
        if entry and entry[0] == "action":
            self.selected = entry[2]
        _, action = self.menu[self.selected]
        action(prompt)
        h, w = self.stdscr.getmaxyx()
        if large_text_mode_for_size(h, w, self.large_text_setting):
            self.menu_visible = False
            self.save_recent_config()

    def stop_running_process(self) -> None:
        """Stop an active long-running task."""
        self.stop_event.set()
        proc = self.current_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                self.status = "Stopping..."
            except OSError as exc:
                self.status = f"Stop failed: {exc}"
        elif self.busy:
            self.status = "Stop requested..."

    def _stream_lines(self, proc: subprocess.Popen, duration: int = 0) -> Iterable[str | None]:
        """Read bounded chunks; a readable pipe does not guarantee a complete line."""
        assert proc.stdout is not None
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        pending = ""
        started = time.monotonic()
        while not self.stop_event.is_set():
            if duration and time.monotonic() - started >= duration:
                break
            ready, _, _ = select.select([proc.stdout], [], [], 0.1)
            if not ready:
                if proc.poll() is not None:
                    break
                yield None
                continue
            data = os.read(proc.stdout.fileno(), 4096)
            pending += decoder.decode(data, final=not data)
            parts = pending.split("\n")
            pending = parts.pop()
            yield from parts
            if len(pending) >= 4096 or not data:
                if pending:
                    yield pending
                pending = ""
            if not data:
                break

    def _reap_process(self) -> int:
        proc = self.current_proc
        assert proc is not None
        try:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except ProcessLookupError:
                    pass
            try:
                return proc.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                proc.kill()
                return proc.wait()
        finally:
            self.current_proc = None
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()

    def _finish_stream(self) -> None:
        try:
            if self.current_proc is not None:
                self._reap_process()
        except OSError as exc:
            with self.lock:
                self.output_lines.append(f"Process cleanup failed: {exc}")
        finally:
            self.clear_busy_state(self.status)

    def start_continuous_ping(self, target: str) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not command_exists("ping"):
            with self.lock:
                self.title = "Ping"
                self.output_lines = ["Ping", f"Started: {now_stamp()}", "", "ping command not found."]
                self.status = "Missing ping"
                self.scroll = 0
            return

        self.last_action_runner = lambda: self.start_continuous_ping(target)
        self.set_busy_state("Ping", "Ping continuous running; press x to stop")
        self.stop_event.clear()
        cmd = ["ping", "-n", target]
        with self.lock:
            self.output_lines = [
                f"Ping continuous at {now_stamp()}",
                f"Target: {target}",
                "Stop: press x",
                "",
                "== Command ==",
                " ".join(cmd),
                "",
                "== Live output ==",
            ]

        def worker() -> None:
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                self.current_proc = proc
                assert proc.stdout is not None
                for line in self._stream_lines(proc):
                    if line is None:
                        continue
                    clean = line.rstrip()
                    with self.lock:
                        self.output_lines.append(clean)
                        if len(self.output_lines) > 450:
                            header = self.output_lines[:8]
                            tail = self.output_lines[-380:]
                            self.output_lines = header + ["... older ping output trimmed ..."] + tail
                rc = self._reap_process()
                self._publish_snapshot("Ping", [*self.output_lines, "", "== Stopped ==", f"Ended: {now_stamp()}", f"Return code: {rc}"])
                self.status = "Ping continuous stopped"
            except FileNotFoundError:
                with self.lock:
                    self.output_lines.append("ping command not found.")
                    self.status = "Missing ping"
            except Exception:
                with self.lock:
                    self.output_lines += ["", "Internal error:", traceback.format_exc()]
                    self.status = "Ping continuous error"
            finally:
                self._finish_stream()

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def action_bluetooth_scan(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        display_title = "Bluetooth scan"
        if not command_exists("bluetoothctl"):
            with self.lock:
                self.title = display_title
                self.output_lines = bluetooth_missing_text(display_title)
                self.status = "Missing bluetoothctl"
                self.scroll = 0
            return

        duration = 0
        adapter_mac = ""
        adapter_name = "default"

        controllers = bluetooth_controllers()
        if len(controllers) > 1 and prompt:
            with self.lock:
                self.title = display_title
                self.output_lines = [
                    f"{display_title} at {now_stamp()}",
                    "Multiple Bluetooth adapters were found.",
                    "Choose which controller to use for scanning.",
                    "",
                    "== Bluetooth controllers ==",
                ] + format_bluetooth_controllers(controllers)
                self.status = "Choose Bluetooth adapter"
                self.scroll = 0
            default_idx = next((i + 1 for i, c in enumerate(controllers) if c.get("default")), 1)
            value = self.prompt("Bluetooth adapter number/MAC", str(default_idx))
            if value is None:
                self.status = f"{display_title} cancelled"
                return
            choice = value.strip()
            selected_ctrl = None
            if choice.isdigit():
                idx = int(choice) - 1
                if 0 <= idx < len(controllers):
                    selected_ctrl = controllers[idx]
            else:
                choice_upper = choice.upper()
                selected_ctrl = next((c for c in controllers if str(c.get("mac", "")).upper() == choice_upper), None)
            if selected_ctrl is None:
                self.status = "Invalid Bluetooth adapter choice"
                return
            adapter_mac = str(selected_ctrl.get("mac", ""))
            adapter_name = f"{selected_ctrl.get('name')} ({adapter_mac})"
        elif len(controllers) == 1:
            adapter_mac = str(controllers[0].get("mac", ""))
            adapter_name = f"{controllers[0].get('name')} ({adapter_mac})"

        if prompt:
            value = self.prompt(f"{display_title} seconds 0=live", "0")
            if value is None:
                self.status = f"{display_title} cancelled"
                return
            value = value.strip()
            if value:
                try:
                    duration = max(0, min(300, int(value)))
                except ValueError:
                    duration = 0

        self.start_bluetooth_scan(duration, adapter_mac, adapter_name, display_title)

    def start_bluetooth_scan(self, duration: int = 0, adapter_mac: str = "", adapter_name: str = "default", display_title: str = "Bluetooth scan") -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        self.last_action_runner = lambda: self.start_bluetooth_scan(duration, adapter_mac, adapter_name, display_title)
        self.set_busy_state(display_title, f"{display_title} running; press x to stop")
        self.stop_event.clear()
        duration = max(0, min(300, int(duration or 0)))

        cmd = ["bluetoothctl"]
        preamble = bluetoothctl_preamble_commands()
        select_commands = [f"select {adapter_mac}"] if adapter_mac else []

        with self.lock:
            self.output_lines = [
                f"{display_title} at {now_stamp()}",
                "Mode: live text scan" if duration == 0 else f"Mode: {duration}s timed scan",
                f"Adapter: {adapter_name}",
                "Shows nearby discoverable Bluetooth/BLE devices reported by BlueZ.",
                "Stop: press x",
                "",
                "== Setup hints ==",
                "If needed: rfkill unblock bluetooth",
                "If needed: bluetoothctl power on",
                "Phones often need their Bluetooth settings screen open to appear.",
                "",
                "== Command ==",
                "interactive bluetoothctl session",
                "Output is cleaned to hide bluetoothctl prompts/control codes.",
                "Commands: " + "; ".join(select_commands + preamble),
                "",
                "== Live output ==",
            ]

        def worker() -> None:
            try:
                if command_exists("rfkill"):
                    with cancellation_scope(self.stop_event):
                        run_cmd(["rfkill", "unblock", "bluetooth"], timeout=5)

                bt_env = os.environ.copy()
                bt_env.setdefault("NO_COLOR", "1")
                bt_env.setdefault("TERM", "dumb")
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env=bt_env,
                )
                self.current_proc = proc
                assert proc.stdout is not None
                assert proc.stdin is not None

                for bt_cmd in select_commands + preamble:
                    if self.stop_event.is_set():
                        break
                    try:
                        proc.stdin.write(bt_cmd + "\n")
                        proc.stdin.flush()
                        self.stop_event.wait(0.15)
                    except BrokenPipeError:
                        break

                seen: set[str] = set()
                next_wait_note = time.monotonic() + 8
                for line in self._stream_lines(proc, duration):
                    if line is not None:
                        clean = clean_terminal_line(line.rstrip())
                        compact = re.sub(r"^\[[A-Z]+\]\s+", "", clean)
                        if compact.startswith("Device "):
                            parts = compact.split(maxsplit=2)
                            if len(parts) >= 2:
                                seen.add(parts[1])
                        if is_useful_bluetooth_line(clean):
                            with self.lock:
                                self.output_lines.append(clean)
                                if len(self.output_lines) > 650:
                                    header = self.output_lines[:15]
                                    tail = self.output_lines[-520:]
                                    self.output_lines = header + ["... older Bluetooth output trimmed ..."] + tail
                    elif not seen and time.monotonic() >= next_wait_note:
                        with self.lock:
                            self.output_lines.append("Waiting for discoverable/advertising Bluetooth devices...")
                        next_wait_note += 10

                failed = proc.poll() not in (None, 0)
                rc = self._reap_process()

                result = list(self.output_lines) + ["", "== Stopped ==", f"Ended: {now_stamp()}", f"Devices seen: {len(seen)}", f"Return code: {rc}"]
                if len(seen) == 0:
                    result += [
                        "",
                        "== No devices seen ==",
                        "The scan command ran, but BlueZ did not report any devices.",
                        "Put a phone/headphones/sensor in pairing or discoverable mode and scan again.",
                        "For phones, keep the Bluetooth settings page open during the scan.",
                    ]
                if failed and not self.stop_event.is_set():
                    with cancellation_scope(self.stop_event):
                        result += ["", "== Bluetooth status =="] + bluetooth_setup_hint_text()[1:]
                self._publish_snapshot(display_title, result)
                self.status = f"{display_title} stopped"
            except FileNotFoundError:
                with self.lock:
                    self.output_lines = bluetooth_missing_text(display_title)
                    self.status = "Missing bluetoothctl"
            except PermissionError:
                with cancellation_scope(self.stop_event):
                    hints = bluetooth_setup_hint_text()
                self._show_result(display_title, hints, "Bluetooth permission/setup issue")
            except Exception:
                with self.lock:
                    self.output_lines += ["", "Internal error:", traceback.format_exc()]
                    self.status = f"{display_title} error"
            finally:
                self._finish_stream()
        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()


    def action_mdns_traffic(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not command_exists("tcpdump"):
            with self.lock:
                self.title = "mDNS traffic"
                self.output_lines = [
                    f"mDNS traffic at {now_stamp()}",
                    "",
                    "tcpdump is required to view live mDNS traffic.",
                    "Install it with:",
                    "  sudo apt update",
                    "  sudo apt install tcpdump",
                    "",
                    "Then reopen PocketNet and choose mDNS traffic again.",
                ]
                self.status = "Missing tcpdump"
                self.scroll = 0
            return

        iface = default_interface() or "any"
        if prompt:
            default = iface or "any"
            value = self.prompt("Interface any/wlan0/eth0", default)
            if value is None:
                self.status = "mDNS traffic cancelled"
                return
            iface = value.strip() or default

        if not tcpdump_has_capture_permission() and os.geteuid() != 0:
            with self.lock:
                self.title = "mDNS traffic"
                self.output_lines = tcpdump_permission_text()
                self.status = "tcpdump needs capture permission"
                self.scroll = 0
            return

        self.start_mdns_capture(iface)

    def start_mdns_capture(self, iface: str) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        self.last_action_runner = lambda: self.start_mdns_capture(iface)
        self.set_busy_state("mDNS traffic", "mDNS capture running; press x to stop")
        self.stop_event.clear()
        iface = iface.strip() or "any"
        cmd = [
            "tcpdump",
            "-l",
            "-n",
            "-vv",
            "-i",
            iface,
            "udp",
            "port",
            "5353",
        ]
        with self.lock:
            self.output_lines = [
                f"mDNS traffic at {now_stamp()}",
                f"Interface: {iface}",
                "Filter: UDP port 5353 / multicast DNS",
                "Stop: press x",
                "",
                "== Command ==",
                " ".join(cmd),
                "",
            ]

        def worker() -> None:
            raw_lines: list[str] = []
            sender_counts: dict[str, int] = {}
            service_counts: dict[str, int] = {}
            hostnames: list[str] = []
            latest_announcements: list[str] = []
            try:
                proc = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                self.current_proc = proc
                assert proc.stdout is not None
                for line in self._stream_lines(proc):
                    if line is None:
                        continue
                    clean = line.rstrip()
                    sender_match = re.search(r"IP6?\s+([^ ]+)\.\d+\s+>\s+", clean)
                    if sender_match:
                        sender = sender_match.group(1)
                        sender_counts[sender] = sender_counts.get(sender, 0) + 1
                    for service in re.findall(r"([A-Za-z0-9_-]+\._(?:tcp|udp)\.local)", clean):
                        service_counts[service] = service_counts.get(service, 0) + 1
                    for host in re.findall(r"([A-Za-z0-9._-]+\.local)", clean):
                        if len(hostnames) < 6 and host not in hostnames:
                            hostnames.append(host)
                    if clean:
                        latest_announcements.insert(0, clean[:120])
                        del latest_announcements[4:]
                    raw_lines.append(clean)
                    raw_lines = raw_lines[-460:]
                    with self.lock:
                        self.output_lines = [
                            f"mDNS traffic at {now_stamp()}",
                            f"Interface: {iface}",
                            "Filter: UDP port 5353 / multicast DNS",
                            "Stop: press x",
                            *mdns_summary_lines(sender_counts, service_counts, hostnames, latest_announcements),
                            "",
                            "== Live output ==",
                            *raw_lines,
                        ]
                rc = self._reap_process()
                self._publish_snapshot("mDNS traffic", [*self.output_lines, "", "== Stopped ==", f"Ended: {now_stamp()}", f"Return code: {rc}"])
                self.status = "mDNS capture stopped"
            except FileNotFoundError:
                with self.lock:
                    self.output_lines.append("tcpdump command not found.")
                    self.status = "Missing tcpdump"
            except PermissionError:
                with self.lock:
                    self.output_lines = tcpdump_permission_text()
                    self.status = "tcpdump needs capture permission"
            except Exception:
                with self.lock:
                    self.output_lines += ["", "Internal error:", traceback.format_exc()]
                    self.status = "mDNS capture error"
            finally:
                self._finish_stream()

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def action_quick_check(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            value = self.choose_target_value("Quick check")
            if value is None:
                self.status = "Quick check cancelled"
                return
            self.note_target(value)
        self.save_recent_config()
        self.start_task("Quick check", lambda target=self.target: quick_check(target))

    def action_dashboard(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not prompt:
            _, lines = self._startup_view()
            self._show_result("Dashboard", lines, "Ready")
            return
        self.start_task("Dashboard", collect_dashboard)

    def action_ping(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            value = self.choose_target_value("Ping")
            if value is None:
                self.status = "Ping cancelled"
                return
            count = self.prompt("Ping count or c=continuous", self.ping_count)
            if count is None:
                self.status = "Ping cancelled"
                return
        else:
            count = self.ping_count
        continuous = count.strip().lower() == "c"
        try:
            count_value = None if continuous else parse_ping_count(count)
        except ValueError as exc:
            self.status = str(exc)
            with self.lock:
                self.title = "Ping"
                self.output_lines = ["Ping", f"Started: {now_stamp()}", "", str(exc), "Use a number from 1-100 or c for continuous."]
                self.scroll = 0
            return
        if prompt:
            self.note_target(value)
        self.ping_count = "c" if continuous else str(count_value)
        self.save_recent_config()
        if count_value is None:
            self.start_continuous_ping(self.target)
        else:
            self.start_task("Ping", lambda target=self.target: ping_test(target, count_value))

    def common_target_options(self) -> list[str]:
        gateway = default_gateway()
        options = [self.target, *self.recent_targets, *COMMON_TARGETS]
        if gateway:
            options.append(gateway)
        return options

    def _choose_recent(self, title: str, options: list[str], hint: str, label: str) -> str | None:
        choice = self.choose_from_list(title, list(dict.fromkeys([*options, "Custom..."])), hint)
        return self.prompt(label, options[0]) if choice == "Custom..." else choice

    def choose_target_value(self, title: str) -> str | None:
        return self._choose_recent(title, self.common_target_options(),
                                   "Pick target, or choose Custom to type one", f"{title} target")

    def choose_ports_value(self) -> str | None:
        return self._choose_recent("TCP ports", [self.ports, *self.recent_ports, *COMMON_PORT_SETS],
                                   "Pick common port set, or choose Custom", "Ports")

    def choose_url_value(self) -> str | None:
        return self._choose_recent("HTTP URL", [self.url, *self.recent_urls, DEFAULT_HTTP_URL],
                                   "Pick recent URL, or choose Custom", "HTTP URL")

    def choose_cidr_value(self) -> str | None:
        return self._choose_recent("LAN CIDR", [self.cidr, *self.recent_cidrs, detect_default_cidr()],
                                   "Pick recent CIDR, or choose Custom", "IPv4 CIDR /24 or smaller")

    def action_dns(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            value = self.prompt("DNS hostname", self.dns_host)
            if value is None:
                self.status = "DNS lookup cancelled"
                return
            server = self.prompt("DNS server blank=system", self.dns_server or "system")
            if server is None:
                self.status = "DNS lookup cancelled"
                return
            self.dns_host = value or self.dns_host
            self.dns_server = normalize_dns_server(server)
        title = "DNS lookup" if not self.dns_server else f"DNS lookup @{self.dns_server}"
        self.save_recent_config()
        self.start_task(title, lambda host=self.dns_host, server=self.dns_server: dns_lookup(host, server))

    def action_trace(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            value = self.choose_target_value("Trace route")
            if value is None:
                self.status = "Trace route cancelled"
                return
            self.note_target(value)
        self.save_recent_config()
        self.start_task("Trace route", lambda target=self.target: trace_route(target))

    def action_tcp(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            host = self.choose_target_value("TCP")
            if host is None:
                self.status = "TCP ports cancelled"
                return
            ports = self.choose_ports_value()
            if ports is None:
                self.status = "TCP ports cancelled"
                return
            self.note_target(host)
            self.note_ports(ports)
        self.save_recent_config()
        self.start_task("TCP ports", lambda target=self.target, ports=self.ports: tcp_port_check(target, ports))

    def action_http(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            value = self.choose_url_value()
            if value is None:
                self.status = "HTTP check cancelled"
                return
            if value:
                self.note_url(value)
        self.save_recent_config()
        self.start_task("HTTP check", lambda url=self.url: http_check(url))

    def action_lan(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            self.choose_lan_host_and_scan()
            return
        self.save_recent_config()
        self.start_task("LAN scan", lambda cidr=self.cidr: lan_scan(cidr))

    def action_wifi(self, prompt: bool) -> None:
        self.start_task("Status", wifi_status)

    def start_signal_monitor(self, title: str, sample_func: Callable[[], dict[str, str | int] | None]) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        self.last_action_runner = lambda: self.start_signal_monitor(title, sample_func)
        self.set_busy_state(title, f"Monitoring: {title}")
        self.stop_event.clear()

        def worker() -> None:
            history: list[dict[str, str | int] | None] = []
            readings: deque[int | None] = deque(maxlen=SIGNAL_POLLS)
            low_at = ""
            count = total = minimum = maximum = 0
            status = f"{title} monitor stopped"
            result: list[str] = []
            try:
                with cancellation_scope(self.stop_event):
                    while not self.stop_event.is_set():
                        sample = sample_func()
                        history.insert(0, sample)
                        del history[6:]
                        sampled_at = time.strftime("%H:%M:%S")
                        value = int(sample["signal"]) if sample else None
                        readings.append(value)
                        if value is not None:
                            if not count or value < minimum:
                                minimum, low_at = value, sampled_at
                            maximum = max(maximum, value)
                            count += 1
                            total += value
                        frame = SignalFrame(
                            str(sample.get("ssid", "Unknown SSID")) if sample else "No current Wi-Fi signal sample.",
                            _signal_details(sample) if sample else "", tuple(readings),
                            count, total, minimum, maximum, low_at, sampled_at,
                        )
                        lines = signal_history_lines(history, (count, total, minimum, maximum))
                        with self.lock:
                            self.signal_frame = frame
                            self.output_lines = lines
                            self.scroll = 0
                        self.stop_event.wait(2)
                result = signal_history_lines(history, (count, total, minimum, maximum)) + ["", "Stopped."]
            except Exception:
                result = ["Signal monitor failed:", traceback.format_exc()]
                status = f"{title} monitor failed"
            finally:
                try:
                    with self.lock:
                        self.signal_frame = None
                    self._publish_snapshot(title, result)
                finally:
                    self.clear_busy_state(status)

        with self.lock:
            self.output_lines = [title, f"Started: {now_stamp()}", "", "Collecting Wi-Fi signal samples..."]
        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def action_signal(self, prompt: bool) -> None:
        self.start_signal_monitor("Signal", wifi_signal_sample)

    def draw_choice_picker(self, title: str, options: list[str], selected: int, hint: str) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        self.draw_bar(0, f" {title}", f"PocketNet {VERSION}", CP_HEADER)
        self.safe_addstr(1, 1, truncate_line(hint, w - 2), self.color(CP_INFO))
        max_rows = max(1, h - 5)
        start = selected - max_rows + 1 if selected >= max_rows else 0
        for screen_idx, option in enumerate(options[start : start + max_rows]):
            idx = start + screen_idx
            y = 2 + screen_idx
            prefix = ">" if idx == selected else " "
            row = f"{prefix} {idx + 1}. {option}"
            attr = self.color(CP_MENU_SELECTED) if idx == selected else curses.A_NORMAL
            self.safe_addstr(y, 1, _field(row, w - 2), attr)
        self.draw_bar(h - 2, " Up/Down move", visible_range_status(start, max_rows, len(options)))
        self.draw_bar(h - 1, " Enter select | 1-9 quick", "? help  q back")
        self.stdscr.refresh()

    def choose_from_list(self, title: str, options: list[str], hint: str, selected: int = 0) -> str | None:
        if not options:
            return None
        selected = max(0, min(selected, len(options) - 1))
        while True:
            self.draw_choice_picker(title, options, selected, hint)
            key = self.stdscr.getch()
            if key == -1:
                time.sleep(0.05)
                continue
            if key in (ord("?"), curses.KEY_F1):
                self.show_context_help("choice", title)
                continue
            if key in (ord("q"), ord("Q"), 27):
                return None
            if ord("1") <= key <= ord("9"):
                idx = key - ord("1")
                if idx < len(options):
                    return options[idx]
            if key in (curses.KEY_UP, ord("k"), ord("K")):
                selected = (selected - 1) % len(options)
            elif key in (curses.KEY_DOWN, ord("j"), ord("J")):
                selected = (selected + 1) % len(options)
            elif key in (curses.KEY_ENTER, 10, 13):
                return options[selected]

    def choose_serial_settings(self) -> tuple[str, str] | None:
        devices = list_serial_devices()
        serial_presets = [self.serial_device, "/dev/ttyUSB0", "/dev/ttyUSB1", "/dev/ttyAMA0", "/dev/ttyS0", "Custom..."]
        options = [*devices, *serial_presets] if devices else serial_presets
        device = self.choose_from_list("Serial device", list(dict.fromkeys(option for option in options if option)), "Choose USB/TTL serial device")
        if device is None:
            self.status = "Serial cancelled"
            return None
        if device == "Custom...":
            device = self.prompt("Serial device", self.serial_device or "/dev/ttyUSB0") or ""
        if not device:
            self.status = "Serial cancelled"
            return None

        baud_presets = [*COMMON_BAUDS, "Custom..."]
        if self.serial_baud.isdecimal() and self.serial_baud != "0" and hasattr(termios, f"B{self.serial_baud}"):
            baud_presets.insert(0, self.serial_baud)
        baud = self.choose_from_list("Serial baud", list(dict.fromkeys(baud_presets)), "Choose baud rate")
        if baud is None:
            self.status = "Serial cancelled"
            return None
        if baud == "Custom...":
            baud = self.prompt("Baud rate", self.serial_baud or "115200") or ""
        if not baud:
            self.status = "Serial cancelled"
            return None
        return device, baud

    def choose_link_interface(self) -> str | None:
        default = default_interface() or "eth0"
        options = [default, "eth0", "end0", "enp1s0", "Custom..."]
        choice = self.choose_from_list("Link interface", list(dict.fromkeys(options)), "Choose interface for ethtool")
        if choice is None:
            self.status = "ethtool cancelled"
            return None
        if choice == "Custom...":
            choice = self.prompt("Link interface", default) or ""
        if not choice:
            self.status = "ethtool cancelled"
            return None
        return choice

    def choose_wireless_interface(self, suggested: str = "") -> str | None:
        ifaces = wireless_interfaces()
        suggested = suggested.strip()
        if suggested and suggested not in ifaces:
            ifaces.insert(0, suggested)
        if len(ifaces) > 1:
            options = list(dict.fromkeys([*ifaces, "auto"]))
            choice = self.choose_from_list("Wi-Fi device", options, "Choose WLAN device for this scan/join")
            return "" if choice == "auto" else choice
        if len(ifaces) == 1:
            return ifaces[0]
        return self.prompt("Wireless interface blank=auto", "")

    def _draw_empty_scan(self, title: str, empty: str, lines: list[str]) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        self.draw_bar(0, f" {title}", f"PocketNet {VERSION}", CP_HEADER)
        failed = lines and lines[0].startswith("✗ ")
        message = "Scan failed" if failed else empty
        self.safe_addstr(2, 1, message, self.color(CP_ERROR if failed else CP_WARN, curses.A_BOLD))
        if lines and lines[0].startswith(("✗ ", "! ")):
            for y, line in enumerate(lines[1:h - 5], 4):
                if line == "== Details ==":
                    break
                self.safe_addstr(y, 1, truncate_line(line, w - 2))
        self.draw_bar(h - 1, " r rescan", "? help  q results")
        self.stdscr.refresh()

    def draw_lan_host_picker(self, hosts: list[str], selected: int, lines: list[str] | None = None) -> None:
        if not hosts:
            self._draw_empty_scan("LAN hosts", "No selectable IPs were found.", lines or [])
            return
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        self.draw_bar(0, " LAN hosts", f"PocketNet {VERSION}", CP_HEADER)
        self.safe_addstr(1, 1, truncate_line("Select a discovered host to scan TCP ports", w - 2), self.color(CP_INFO))

        self.safe_addstr(3, 1, "  IP address", self.color(CP_INFO, curses.A_BOLD))
        max_rows = max(1, h - 7)
        start = max(0, selected - max_rows + 1)
        for idx, host in enumerate(hosts[start:start + max_rows], start):
            prefix = ">" if idx == selected else " "
            attr = self.color(CP_MENU_SELECTED) if idx == selected else curses.A_NORMAL
            self.safe_addstr(4 + idx - start, 1, _field(f"{prefix} {host}", w - 2), attr)

        self.draw_bar(h - 2, f" Ports {self.ports}", f"{selected + 1}/{len(hosts)}")
        controls = " Enter scan  d DNS  r rescan" if w >= 46 else " Enter scan d DNS r scan"
        if w >= 80:
            controls += " | Up/Down move"
        self.draw_bar(h - 1, controls, "? help  q back")
        self.stdscr.refresh()

    def _scan_for_picker(self, title: str, scan: Callable, *, transient: bool = False) -> tuple | None:
        result = None

        def collect() -> list[str]:
            nonlocal result
            result = scan()
            return result[0]

        self.start_task(title, collect, repeatable=not transient, save_snapshot=not transient)
        self.picker_scanning = True
        try:
            while self.busy:
                self.draw()
                key = self.stdscr.getch()
                if key in (ord("?"), curses.KEY_F1):
                    self.show_context_help("scan")
                    continue
                if key in (ord("q"), ord("Q"), ord("x"), ord("X"), 27):
                    self.stop_running_process()
                    return None
                if key in (ord("s"), ord("S")):
                    self.save_output()
                elif key in (curses.KEY_DOWN, ord("j")):
                    self.scroll += 1
                elif key in (curses.KEY_UP, ord("k")):
                    self.scroll = max(0, self.scroll - 1)
            return None if self.stop_event.is_set() else result
        finally:
            self.picker_scanning = False

    def choose_lan_host_and_scan(self) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        value = self.choose_cidr_value()
        if value is None:
            self.status = "LAN scan cancelled"
            return
        if value:
            self.note_cidr(value)
        self.save_recent_config()

        selected = 0
        scan_lines: list[str] = []
        hosts: list[str] = []
        while True:
            result = self._scan_for_picker("LAN scan", lambda cidr=self.cidr: scan_lan_hosts(cidr))
            if result is None:
                return
            scan_lines, hosts = result
            if selected >= len(hosts):
                selected = max(0, len(hosts) - 1)

            while True:
                self.draw_lan_host_picker(hosts, selected, scan_lines)
                key = self.stdscr.getch()
                if key == -1:
                    time.sleep(0.05)
                    continue
                if key in (ord("?"), curses.KEY_F1):
                    self.show_context_help("lan" if hosts else "empty")
                    continue
                if key in (ord("q"), ord("Q"), 27):
                    with self.lock:
                        self.title = "LAN scan"
                        self.output_lines = scan_lines
                        self.status = "LAN scan closed"
                        self.scroll = 0
                    return
                if key in (ord("r"), ord("R")):
                    break
                if key in (curses.KEY_UP, ord("k"), ord("K")) and hosts:
                    selected = (selected - 1) % len(hosts)
                elif key in (curses.KEY_DOWN, ord("j"), ord("J")) and hosts:
                    selected = (selected + 1) % len(hosts)
                elif key in (ord("d"), ord("D")) and hosts:
                    host = hosts[selected]
                    self.note_target(host)
                    self.save_recent_config()
                    self.start_task("Reverse DNS", lambda host=host: reverse_dns_lookup(host))
                    return
                elif key in (curses.KEY_ENTER, 10, 13) and hosts:
                    host = hosts[selected]
                    ports = self.choose_ports_value()
                    if ports is None:
                        self.status = "TCP ports cancelled"
                        return
                    self.note_ports(ports)
                    self.note_target(host)
                    self.save_recent_config()
                    self.start_task("TCP ports", lambda host=host, ports=self.ports: tcp_port_check(host, ports))
                    return

    def draw_ssid_picker(self, networks: list[dict[str, str | int | bool]], selected: int,
                         lines: list[str] | None = None, can_join: bool = True) -> None:
        if not networks:
            self._draw_empty_scan("Wi-Fi networks", "No selectable SSIDs were found.", lines or [])
            return
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        self.draw_bar(0, " Wi-Fi networks", f"PocketNet {VERSION}", CP_HEADER)
        hint = "Select a network to join or monitor" if can_join else "Monitor only: joining requires nmcli"
        self.safe_addstr(1, 1, hint, self.color(CP_INFO))

        ssid_width = max(8, w - (12 if w < 64 else 32))
        header = f"  {'SSID':<{ssid_width}}  {'Sig':>4}"
        if w >= 64:
            header += f"  {'Ch/freq':<7} Security"
        self.safe_addstr(3, 1, header, self.color(CP_INFO, curses.A_BOLD))
        max_rows = max(1, h - 7)
        start = max(0, selected - max_rows + 1)
        for idx, ap in enumerate(networks[start:start + max_rows], start):
            y = 4 + idx - start
            pct = int(ap.get("signal_percent", -1))
            pct_text = "  ?%" if pct < 0 else f"{pct:3d}%"
            ssid = str(ap.get("ssid") or "<hidden>")
            prefix = ">" if idx == selected else " "
            row = f"{prefix} {_field(ssid, ssid_width)}  {pct_text}"
            if w >= 64:
                chan = str(ap.get("channel") or ap.get("frequency") or "?")
                row += f"  {_field(chan, 7)} {ap.get('security') or 'open'}"
            attr = self.color(CP_MENU_SELECTED) if idx == selected else curses.A_NORMAL
            self.safe_addstr(y, 1, _field(row, w - 2), attr)
            if idx != selected and pct >= 0:
                self.safe_addstr(y, ssid_width + 5, pct_text, self.signal_percent_attr(pct))

        ap = networks[selected]
        detail = f" {ap.get('bssid', '')}  {ap.get('iface', '')}  {ap.get('source', '')}"
        if w < 64:
            detail = f" {ap.get('security') or 'open'} ch {ap.get('channel') or ap.get('frequency') or '?'}" + detail
        self.draw_bar(h - 2, detail, f"{selected + 1}/{len(networks)}")
        controls = " Enter join  m monitor  r rescan" if w >= 48 else " Enter join m view r scan"
        if not can_join:
            controls = " m monitor  r rescan"
        if w >= 80:
            controls += " | Up/Down move"
        self.draw_bar(h - 1, controls, "? help  q back" if w >= 48 else "q back")
        self.stdscr.refresh()

    def monitor_selected_ssid(self, ap: dict[str, str | int | bool]) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        ssid = str(ap.get("ssid", ""))
        if not ssid or ssid == "<hidden>":
            self.status = "Cannot monitor hidden SSID by name"
            return
        iface = self.choose_wireless_interface(str(ap.get("iface") or ""))
        if iface is None:
            self.status = "Signal cancelled"
            return
        bssid = str(ap.get("bssid") or "")
        title = f"Signal {ssid}"
        self.start_signal_monitor(title, lambda ssid=ssid, bssid=bssid, iface=iface: wifi_ap_signal_sample(ssid, bssid, iface))

    def choose_ssid_and_join(self) -> None:
        if self.busy:
            self.status = "A test is already running"
            return

        selected = 0
        scan_lines: list[str] = []
        networks: list[dict[str, str | int | bool]] = []
        while True:
            result = self._scan_for_picker("SSID list", scan_wifi_networks)
            if result is None:
                return
            scan_lines, networks = result
            # Hidden SSIDs cannot be joined reliably from a picker; the manual Wi-Fi Join
            # screen can still be used when the exact hidden SSID is known.
            selectable = [ap for ap in networks if str(ap.get("ssid", "")) and str(ap.get("ssid")) != "<hidden>"]
            networks = selectable
            can_join = command_exists("nmcli")
            if selected >= len(networks):
                selected = max(0, len(networks) - 1)

            while True:
                self.draw_ssid_picker(networks, selected, scan_lines, can_join)
                key = self.stdscr.getch()
                if key == -1:
                    time.sleep(0.05)
                    continue
                if key in (ord("?"), curses.KEY_F1):
                    self.show_context_help("empty" if not networks else "wifi" if can_join else "monitor")
                    continue
                if key in (ord("q"), ord("Q"), 27):
                    with self.lock:
                        self.title = "SSID list"
                        self.output_lines = scan_lines
                        self.status = "SSID picker closed"
                        self.scroll = 0
                    return
                if key in (ord("r"), ord("R")):
                    break
                if key in (ord("m"), ord("M")) and networks:
                    self.monitor_selected_ssid(networks[selected])
                    return
                if key in (curses.KEY_UP, ord("k"), ord("K")) and networks:
                    selected = (selected - 1) % len(networks)
                elif key in (curses.KEY_DOWN, ord("j"), ord("J")) and networks:
                    selected = (selected + 1) % len(networks)
                elif key in (curses.KEY_ENTER, 10, 13) and networks:
                    ap = networks[selected]
                    if not can_join:
                        self._show_result("Wi-Fi Join", wifi_join_missing_text(), "Missing nmcli")
                        return
                    iface = self.choose_wireless_interface(str(ap.get("iface") or ""))
                    if iface is None:
                        self.status = "Wi-Fi Join cancelled"
                        return
                    ssid = str(ap.get("ssid", ""))
                    password = self.prompt_secret(f"Password for {ssid} blank=open")
                    if password is None:
                        self.status = "Wi-Fi Join cancelled"
                        return
                    self.start_task("Wi-Fi Join", lambda: wifi_join_network(ssid, password, iface), repeatable=False)
                    return

    def action_wifi_scan(self, prompt: bool) -> None:
        if prompt:
            self.choose_ssid_and_join()
        else:
            self.start_task("SSID list", wifi_scan)


    def action_join_wifi(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not prompt:
            with self.lock:
                self.title = "Wi-Fi Join"
                self.output_lines = [
                    f"Wi-Fi Join at {now_stamp()}",
                    "",
                    "Press Enter on Wi-Fi Join to enter an SSID and password.",
                    "PocketNet uses nmcli/NetworkManager for joining networks.",
                    "Use SSID list first if you want to copy the exact network name.",
                ]
                self.status = "Press Enter to join Wi-Fi"
                self.scroll = 0
            return

        if not command_exists("nmcli"):
            self._show_result("Wi-Fi Join", wifi_join_missing_text(), "Missing nmcli")
            return

        iface = self.choose_wireless_interface()
        if iface is None:
            self.status = "Wi-Fi Join cancelled"
            return
        ssid = self.prompt_text("SSID", "", secret=False, preserve_whitespace=True)
        if ssid is None or not ssid:
            self.status = "Wi-Fi Join cancelled: no SSID"
            return
        visibility = self.choose_from_list("Network visibility", ["Visible", "Hidden"], "Choose Hidden only for an unadvertised SSID")
        if visibility is None:
            self.status = "Wi-Fi Join cancelled"
            return
        password = self.prompt_secret("Password blank=open")
        if password is None:
            self.status = "Wi-Fi Join cancelled"
            return
        self.start_task("Wi-Fi Join", lambda: wifi_join_network(
            ssid, password, iface, hidden=visibility == "Hidden",
        ), repeatable=False)

    def action_netbird(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        action = "status"
        if prompt:
            value = self.choose_from_list("NetBird", list(NETBIRD_ACTIONS), "Pick status unless you need to change state")
            if value is None:
                self.status = "NetBird cancelled"
                return
            action = value
        self.start_task("NetBird", lambda: netbird_control(action), repeatable=action == "status")

    def action_serial(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not prompt:
            with self.lock:
                self.title = "Serial"
                self.output_lines = [
                    "Serial terminal",
                    "",
                    "Press Enter to choose a serial device and baud rate.",
                    "Ctrl-] or Esc exits the live terminal.",
                    "Installer adds the user to the dialout group for USB serial adapters.",
                ]
                self.status = "Press Enter to open serial terminal"
                self.scroll = 0
            return

        settings = self.choose_serial_settings()
        if settings is None:
            return
        device, baud = settings
        try:
            fd, original_attrs = open_serial_device(device, baud)
        except (OSError, ValueError, termios.error) as exc:
            with self.lock:
                self.title = "Serial"
                self.output_lines = ["Serial", f"{device} @ {baud}", "", str(exc), "", *serial_permission_help(device)]
                self.status = "Serial open failed"
                self.scroll = 0
            return

        self.set_busy_state("Serial", f"Serial {device} @ {baud}; Ctrl-] exits")
        lines = [f"Serial {device} @ {baud}", "Ctrl-] or Esc exits.", ""]
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        try:
            self.serial_device, self.serial_baud = device, baud
            self.save_recent_config()
            self.stdscr.nodelay(True)
            self.stdscr.timeout(50)
            while True:
                try:
                    readable, _writable, _errors = select.select([fd], [], [], 0)
                    if readable:
                        data = os.read(fd, 4096)
                        if data:
                            text = decoder.decode(data).replace("\r", "")
                            chunks = text.split("\n")
                            lines[-1] = (lines[-1] + chunks[0])[-160:]
                            lines.extend(chunk[-160:] for chunk in chunks[1:])
                            lines = lines[-200:]
                        else:
                            break
                except OSError as exc:
                    lines.append(f"Serial read failed: {exc}")
                    break

                with self.lock:
                    self.output_lines = list(lines)
                    self.scroll = max(0, len(lines) - 8)
                self.draw()
                key = self.stdscr.getch()
                if key == -1:
                    continue
                if key in (27, 29):
                    break
                payload: bytes | None = None
                if key in (curses.KEY_ENTER, 10, 13):
                    payload = b"\r\n"
                elif key in (curses.KEY_BACKSPACE, 127, 8):
                    payload = b"\x7f"
                elif 0 <= key <= 255:
                    payload = bytes([key])
                if payload:
                    try:
                        os.write(fd, payload)
                    except OSError as exc:
                        lines.append(f"Serial write failed: {exc}")
                        break
        finally:
            lines[-1] += decoder.decode(b"", final=True)
            try:
                close_serial_device(fd, original_attrs)
            except (OSError, termios.error) as exc:
                lines.extend(["", f"Serial close failed: {exc}"])
            finally:
                self.clear_busy_state("Serial closed")
                self.stdscr.timeout(100)
                self._publish_snapshot("Serial", [*lines, "", "Closed."])

    def action_reinstall(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if repository_root() is None:
            self._show_result("Reinstall", ["Reinstall requires a PocketNet source checkout."], "Reinstall unavailable")
            return
        if not prompt:
            lines = self.maintenance_preview("Reinstall", "Runs install.sh to update packages, permissions, services, and launchers.")
            self._show_result("Reinstall", lines + ["", "Type reinstall when prompted to continue."], "Press Enter to confirm reinstall")
            return
        confirm = self.prompt("Type reinstall to run install.sh", "")
        if confirm != "reinstall":
            self.status = "Reinstall cancelled"
            return

        with self.lock:
            self.title = "Reinstall"
            self.output_lines = [
                "Reinstall",
                f"Started: {now_stamp()}",
                "",
                "Leaving PocketNet to run install.sh in the terminal...",
            ]
            self.status = "Running install.sh outside TUI"
            self.scroll = 0
        self.draw()
        try:
            curses.endwin()
        except curses.error:
            pass
        print()
        print("PocketNet reinstall: running install.sh")
        print("Sudo/password prompts will appear here.")
        rc = run_install_script_interactive()
        print()
        print(f"install.sh exited with status {rc}.")
        try:
            input("Press Enter to restart PocketNet...")
        except EOFError:
            pass
        restart_process()

    def action_speedtest(self, prompt: bool) -> None:
        self.start_task("Speedtest", speedtest_cli_test)

    def action_iperf3(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if prompt:
            server = self.choose_target_value("iperf3")
            if server is None:
                self.status = "iperf3 cancelled"
                return
            self.note_target(server)
        self.save_recent_config()
        self.start_task("iperf3", lambda target=self.target: iperf3_client_test(target))

    def action_ethtool(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        iface = self.choose_link_interface() if prompt else (default_interface() or "eth0")
        if iface is None:
            return
        self.start_task("ethtool", lambda iface=iface: ethtool_status(iface))


    def action_link_monitor(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        interfaces = ethernet_interfaces()
        if not interfaces:
            with self.lock:
                self.title = "Link monitor"
                self.output_lines = ["No wired Ethernet interfaces found.", "Connect an Ethernet adapter and try again."]
                self.scroll = 0
            self.status = "No Ethernet adapter"
            return
        interface = self.choose_from_list("Link monitor", interfaces, "Watch cable state, speed and error counters")
        if interface is not None:
            self.start_link_monitor(interface)

    def start_link_monitor(self, interface: str) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        title = "Link monitor"
        self.last_action_runner = lambda: self.start_link_monitor(interface)
        self.stop_event.clear()
        self.set_busy_state(title, "Monitoring Ethernet; x stops")
        with self.lock:
            self.output_lines = [f"Interface: {interface}", "Collecting Ethernet sample..."]

        def worker() -> None:
            previous = None
            history: list[str] = []
            result = [f"Interface: {interface}", "No sample collected."]
            status = "Link monitor stopped"
            try:
                with cancellation_scope(self.stop_event):
                    while not self.stop_event.is_set():
                        sample = ethernet_link_sample(interface)
                        if self.stop_event.is_set():
                            break
                        if previous is None or any(sample[key] != previous[key] for key in ("link", "speed", "duplex")):
                            history.insert(0, f"{now_stamp()} {sample['link']} {sample['speed'] or 'unknown'} {sample['duplex'] or 'unknown'}")
                            del history[10:]
                        result = ethernet_monitor_lines(sample, previous) + ["", "== Link history ==", *history]
                        previous = sample
                        with self.lock:
                            self.output_lines = result
                        self.stop_event.wait(1)
            except Exception:
                result = ["Link monitor failed:", traceback.format_exc()]
                status = "Link monitor failed"
            finally:
                try:
                    self._publish_snapshot(title, [*result, "", "Stopped."])
                finally:
                    self.clear_busy_state(status)

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def action_tools(self, prompt: bool) -> None:
        self.start_task("Tool check", installed_tools)

    def action_health(self, prompt: bool) -> None:
        self.start_task("Health", health_check)

    def action_ssh(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not prompt:
            with self.lock:
                self.title = "SSH"
                self.output_lines = [
                    "SSH",
                    "",
                    "Press Enter to choose a host and username.",
                    "PocketNet temporarily leaves the TUI for an interactive ssh session.",
                    "After ssh exits, press Enter to restart PocketNet.",
                ]
                self.status = "Press Enter to open SSH"
                self.scroll = 0
            return
        if not command_exists("ssh"):
            with self.lock:
                self.title = "SSH"
                self.output_lines = ["SSH", "", "ssh command not found.", "Install openssh-client and try again."]
                self.status = "Missing ssh"
                self.scroll = 0
            return
        host = self.choose_target_value("SSH")
        if host is None:
            self.status = "SSH cancelled"
            return
        user = self.prompt("SSH username", os.environ.get("USER", "pi"))
        if user is None or not user.strip():
            self.status = "SSH cancelled"
            return
        self.note_target(host)
        self.save_recent_config()
        self.draw()
        try:
            curses.endwin()
        except curses.error:
            pass
        print()
        print(f"PocketNet SSH: connecting to {user}@{host}")
        subprocess.call(["ssh", f"{user}@{host}"])
        print()
        try:
            input("Press Enter to restart PocketNet...")
        except EOFError:
            pass
        restart_process()

    def action_export(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        with self.lock:
            title, lines = self.title, list(self.output_lines)

        def export() -> list[str]:
            try:
                path = self.export_support_bundle(title, lines)
            except OSError as exc:
                return DiagnosticResult("Export", "error", [f"Export failed: {exc}"]).as_display_lines()
            return DiagnosticResult("Export", "ok", [
                f"Bundle saved: {path}",
                "Includes current output, dashboard, tool check, health, Wi-Fi status, NetBird, and ttyd status; excludes config, history, and profiles.",
            ]).as_display_lines()

        self.start_task("Export", export, repeatable=False)

    def action_ttyd(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        action = "status"
        if prompt:
            value = self.choose_from_list("ttyd", ["status", "start", "stop", "restart"], "Control web terminal service")
            if value is None:
                self.status = "ttyd cancelled"
                return
            action = value
        self.start_task("ttyd", lambda: ttyd_control(action), repeatable=action == "status")

    def action_themes(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not prompt:
            with self.lock:
                self.title = "Themes"
                self.output_lines = [
                    "Themes",
                    "",
                    f"Current: {self.color_theme}",
                    "Press Enter to choose a color theme.",
                    "",
                    "Available:",
                    *[f"- {theme}" for theme in COLOR_THEMES],
                ]
                self.status = f"Theme: {self.color_theme}"
                self.scroll = 0
            return
        choice = self.choose_from_list("Themes", list(COLOR_THEMES), "Choose color theme")
        if choice is None:
            self.status = "Theme unchanged"
            return
        self.color_theme = choice
        self.save_recent_config()
        self.init_colors()
        with self.lock:
            self.title = "Themes"
            self.output_lines = [
                "Themes",
                "",
                f"Theme set to {self.color_theme}.",
                "Colors update immediately when the terminal supports curses colors.",
            ]
            self.status = f"Theme: {self.color_theme}"
            self.scroll = 0

    def action_reboot(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not prompt:
            lines = self.maintenance_preview("Reboot", "Restarts the full operating system. Active captures, serial sessions, and unsaved output will be lost.")
            self._show_result("Reboot", lines + ["", "Type reboot when prompted to continue."], "Press Enter to confirm reboot")
            return
        confirm = self.prompt("Type reboot to restart OS", "")
        if confirm != "reboot":
            self.status = "Reboot cancelled"
            return
        with self.lock:
            self.title = "Reboot"
            self.output_lines = ["Reboot", f"Requested: {now_stamp()}", "", "Sending reboot request..."]
            self.status = "Requesting reboot"
            self.scroll = 0
        try:
            curses.endwin()
        except curses.error:
            pass
        ok, message = request_reboot()
        if not ok:
            with self.lock:
                self.output_lines = ["Reboot failed", "", message]
                self.status = "Reboot failed"
                self.scroll = 0

    def action_update(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if repository_root() is None:
            self._show_result("Update", ["Update requires a PocketNet Git checkout."], "Update unavailable")
            return
        if not prompt:
            lines = self.maintenance_preview("Update", "Runs git pull in the install directory and restarts PocketNet on success.")
            self._show_result("Update", lines + ["", "Press Enter to run git pull."], "Press Enter to update")
            return
        self.stop_event.clear()
        self.set_busy_state("Update", "Running git pull")
        with self.lock:
            self.output_lines = ["Update", f"Started: {now_stamp()}", "", "Running git pull..."]
        def worker() -> None:
            try:
                with cancellation_scope(self.stop_event):
                    rc, lines = git_pull()
                with self.lock:
                    self.output_lines = DiagnosticResult("Update", "ok" if rc == 0 else "error", lines).as_display_lines()
                    self.scroll = 0
                if rc == 0 and not self.stop_event.is_set():
                    self.status = "Restarting PocketNet"
                    self.restart_requested.set()
                else:
                    self.clear_busy_state("Update stopped" if self.stop_event.is_set() else "Update failed")
            except Exception:
                with self.lock:
                    self.output_lines = ["Update failed:", traceback.format_exc()]
                    self.clear_busy_state("Update failed")

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def action_compare(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        root = Path.home() / "pocketnet_logs"
        current_title = self.title

        def discover():
            scan = scan_saved_runs(root)
            return ["Saved diagnostic runs", *sorted(scan.by_title)], scan

        selection = self._scan_for_picker(COMPARISON_TITLE, discover, transient=True)
        if selection is None:
            return
        labels, scan = selection
        if not scan.by_title:
            result = compare_saved_runs(root, current_title, scan=scan)
            self._show_result(COMPARISON_TITLE, result, "No saved runs")
            return
        title = self.choose_from_list(COMPARISON_TITLE, labels[1:], "Compare the latest two saved runs")
        if title is not None:
            self.last_action_runner = lambda: self.start_task(COMPARISON_TITLE, lambda: compare_saved_runs(root, title))
            self.start_task(COMPARISON_TITLE, lambda: compare_saved_runs(root, title, scan=scan), repeatable=False)

    def action_profiles(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        try:
            profiles = decode_profiles(self.config.get("network_profiles", "{}"))
            action = self.choose_from_list("Profiles", ["Load profile", "Save current", "Delete profile"], "Test settings only; no network connection changes", selected=0 if profiles else 1)
            if action is None:
                return
            if action == "Save current":
                name = self.prompt("Profile name", "")
                if name is None:
                    return
                if name in profiles and self.choose_from_list("Replace profile", ["Cancel", "Overwrite"], name) != "Overwrite":
                    return
                profiles[name] = validate_profile({field: getattr(self, field) for field in PROFILE_FIELDS})
            else:
                if not profiles:
                    self.status = "No profiles saved; choose Save current"
                    return
                name = self.choose_from_list(action, sorted(profiles), "Choose a saved set of test settings")
                if name is None:
                    return
                if action == "Delete profile":
                    if self.choose_from_list("Delete profile", ["Cancel", "Delete"], name) != "Delete":
                        return
                    del profiles[name]
            candidate = dict(self.config)
            candidate["network_profiles"] = encode_profiles(profiles)
            if action == "Load profile":
                candidate.update(profiles[name])
            save_config(candidate)
        except ValueError as exc:
            self.status = f"Profiles unchanged: {exc}"
            return
        except OSError as exc:
            self.config_warning = f"Profile save failed: {exc}"
            return
        self.config = candidate
        self.config_warning = ""
        if action == "Load profile":
            for field, value in profiles[name].items():
                setattr(self, field, value)
        with self.lock:
            self.title = "Profiles"
            self.status = f"{action}: {name}"
            self.output_lines = [self.status, "No network connection changed."]
            if action != "Delete profile":
                for field, value in profiles[name].items():
                    if field == "url":
                        value = redact_http_url(value if "://" in value else "https://" + value)
                    self.output_lines.append(f"{field}: {value or '(automatic)'}")
            self.scroll = 0

    def show_context_help(self, context: str, title: str = "") -> None:
        """A local overlay; background results and picker selections stay intact."""
        instructions = {
            "menu": ["Up/Down or j/k: select tool", "Enter: expand group or run tool", "Tab: next menu category", "m: hide menu"],
            "output": ["Up/Down or j/k: scroll output", "m: show menu", "Enter: run selected tool"],
            "choice": ["Up/Down or j/k: select option", "Enter: accept selection", "1-9: accept numbered option", "q or Esc: cancel picker"],
            "lan": ["Up/Down or j/k: select host", "Enter: choose ports and scan", "d: reverse DNS for selected host", "r: rescan LAN", "q or Esc: return to scan results"],
            "wifi": ["Up/Down or j/k: select network", "Enter: join selected network", "m: monitor selected network", "r: rescan Wi-Fi", "q or Esc: return to scan results"],
            "empty": ["r: rescan", "q or Esc: return to scan results"],
            "monitor": ["Up/Down or j/k: select network", "m: monitor selected network", "r: rescan Wi-Fi", "q or Esc: return to scan results"],
            "scan": ["x, q or Esc: cancel scan", "Up/Down or j/k: scroll output", "s: save visible scan results"],
            "prompt": ["Enter: accept input or default", "Backspace: delete character", "Esc, Ctrl-C, Ctrl-G: cancel", "F1: show this help", "?: type a literal question mark"],
        }
        lines = list(instructions[context])
        if context in ("menu", "output"):
            lines += ["PgUp/PgDn: scroll 10 lines", "Home/End: first/last output", "1-8: select quick shortcut", "v: cycle output density", "t: change default target", "r: repeat last action", "s: save current output", "c: compare saved diagnostic runs", "p: load/save network profiles", "x: stop active task", "q: stop task and quit"]
        if self.busy:
            lines += ["", "Task continues while help is open.", "x: stop task and return"]
        offset = 0
        while True:
            h, w = self.stdscr.getmaxyx()
            rows = max(1, h - 2)
            offset = max(0, min(offset, len(lines) - rows))
            self.stdscr.erase()
            self.draw_bar(0, f" Help: {title or context}", pair_id=CP_HEADER)
            for index, line in enumerate(lines[offset:offset + rows]):
                self.safe_addstr(index + 1, 0, truncate_line(line, w - 1))
            self.draw_bar(h - 1, " Up/Down scroll", "q/Esc back")
            self.stdscr.refresh()
            key = self.stdscr.getch()
            if key in (ord("q"), ord("Q"), 27, ord("?"), curses.KEY_F1):
                return
            if key in (curses.KEY_UP, ord("k")):
                offset -= 1
            elif key in (curses.KEY_DOWN, ord("j")):
                offset += 1
            elif key == curses.KEY_NPAGE:
                offset += rows
            elif key == curses.KEY_PPAGE:
                offset -= rows
            elif key in (ord("x"), ord("X")) and self.busy:
                self.stop_running_process()
                return

    def action_help(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        with self.lock:
            self.title = "Help"
            self.output_lines = help_text()
            self.status = "Ready"
            self.scroll = 0

    def prompt(self, label: str, default: str) -> str | None:
        return self.prompt_text(label, default=default, secret=False)

    def prompt_secret(self, label: str) -> str | None:
        return self.prompt_text(label, default="", secret=True)

    def prompt_text(self, label: str, default: str, secret: bool, preserve_whitespace: bool = False) -> str | None:
        curses.noecho()
        curses.curs_set(1)
        self.stdscr.nodelay(False)
        self.stdscr.timeout(-1)
        value = ""
        try:
            while True:
                h, w = self.stdscr.getmaxyx()
                if h < 5 or w < 40:
                    self.status = "Terminal too small for prompt"
                    return None
                hint = "F1 help Esc=cancel"
                prompt_text = f" {label}"
                if default and not secret:
                    if _cells(prompt_text) + _cells(default) + len(hint) + 5 > w:
                        self.draw_bar(h - 3, prompt_text, pair_id=CP_HEADER)
                        prompt_text = ""
                    available = w - len(hint) - _cells(prompt_text) - 5
                    prompt_text += f" [{truncate_line(default, available)}]"
                self.draw_bar(h - 2, prompt_text, hint, CP_HEADER)
                shown = "*" * min(len(value), w - 4) if secret else _input_tail(value, w - 4)
                self.safe_addstr(h - 1, 0, " " * (w - 1), self.color(CP_PROMPT))
                self.safe_addstr(h - 1, 0, "> " + shown, self.color(CP_PROMPT))
                self.stdscr.refresh()
                key = self.stdscr.get_wch()
                if key == curses.KEY_RESIZE:
                    self.draw()
                    continue
                if key == curses.KEY_F1:
                    self.show_context_help("prompt", label)
                    self.draw()
                    continue
                if key in ("\x1b", "\x03", "\x07"):
                    return None
                if key in (curses.KEY_ENTER, "\n", "\r"):
                    if secret:
                        return value
                    return (value if preserve_whitespace else value.strip()) or default
                if key in (curses.KEY_BACKSPACE, "\x7f", "\b"):
                    value = value[:-1]
                    continue
                if isinstance(key, str) and key.isprintable():
                    value += key
        except (curses.error, KeyboardInterrupt):
            return None
        finally:
            curses.noecho()
            curses.curs_set(0)
            self.stdscr.nodelay(True)
            self.stdscr.timeout(100)

    def save_output(self) -> None:
        with self.lock:
            lines = list(self.output_lines)
            title = self.title
        path = self.record_result_snapshot(title, lines)
        self.status = f"Saved {path}" if path else self.log_error

    def draw_signal_graph(self, frame: SignalFrame, x: int, y: int, width: int, height: int) -> None:
        """One column per poll, oldest on the left. Missing is not zero."""
        current = frame.readings[-1]
        now = "No sample" if current is None else f"{current}% now"
        attr = self.color(CP_WARN) if current is None else self.signal_percent_attr(current)
        self.safe_addstr(y, x, now, attr)
        if frame.count:
            stats = f"{frame.low}% low   {frame.total / frame.count:.0f}% avg   {frame.high}% high"
            self.safe_addstr(y, x + width - len(stats), stats, self.color(CP_INFO))
        # An even number of intervals puts the halfway tick exactly at 50%.
        rows = min(10, (height - 6) // 2 * 2)
        bottom = y + rows + 2
        plot = width - 6
        for offset, label in ((0, "  0%"), (rows // 2, " 50%"), (rows, "100%")):
            self.safe_addstr(bottom - offset, x, label, self.color(CP_DIM))
            self.safe_addstr(bottom - offset, x + 6, "-" * plot, self.color(CP_BORDER))
        bar = max(1, plot // SIGNAL_POLLS - 1)
        glyphs = "▁▂▃▄▅▆▇█" if plot >= SIGNAL_POLLS * 2 else "▌"
        if not self.blocks:
            glyphs = "#"
        steps = len(glyphs)
        for index, value in enumerate(reversed(frame.readings)):
            col = x + width - bar - round(index * (plot - bar) / (SIGNAL_POLLS - 1))
            if value is None or value == 0:
                self.safe_addstr(bottom, col, "?" if value is None else "0", self.color(CP_DIM if value is None else CP_ERROR))
                continue
            units = max(1, round(value * rows * steps / 100))
            color = self.color(CP_MENU_TITLE if value >= 70 else signal_strength_pair(value), curses.A_BOLD)
            for offset in range(0, units, steps):
                glyph = glyphs[min(steps, units - offset) - 1]
                self.safe_addstr(bottom - 1 - offset // steps, col, glyph * bar, color)
        history = "First poll" if len(frame.readings) == 1 else f"Last {len(frame.readings)} polls"
        self.safe_addstr(bottom + 1, x + 6, history, self.color(CP_DIM))
        self.safe_addstr(bottom + 1, x + width - 3, "Now", self.color(CP_DIM))
        self.safe_addstr(bottom + 2, x, "<40 weak", self.color(CP_ERROR))
        self.safe_addstr(bottom + 2, x + 12, "40-69 fair", self.color(CP_WARN))
        self.safe_addstr(bottom + 2, x + 26, "70+ strong", self.color(CP_MENU_TITLE))
        detail = f"Last poll {frame.sampled_at}"
        if frame.count:
            detail += f"   Low at {frame.low_at}"
        self.safe_addstr(bottom + 3, x, detail, self.color(CP_DIM))

    def draw(self) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        if h < 12 or w < 40:
            self.safe_addstr(0, 0, f"{APP_NAME}: terminal too small", self.color(CP_ERROR, curses.A_BOLD))
            self.safe_addstr(2, 0, "Use at least 40x12.", self.color(CP_WARN))
            self.stdscr.refresh()
            return

        large_text = large_text_mode_for_size(h, w, self.large_text_setting)
        compact = large_text or compact_mode_for_size(h, w, self.compact_setting)
        warning = self.log_error or self.config_warning
        brand = " POCKETNET " if w >= 54 else " PN "
        if warning:
            self.draw_bar(0, f" {warning}", pair_id=CP_WARN)
        else:
            clock = time.strftime("%H:%M:%S")
            self.draw_bar(0, f"{brand}  Target  {self.target}", f"{self.output_density}   {clock}", CP_HEADER)

        full_menu_width = 14 if large_text else min(MENU_WIDTH, max(20, w // 4))
        menu_width = full_menu_width if self.menu_visible else 0
        footer_rows = 2
        output_y = 3 if h >= 23 else 2 if h >= 16 else 1

        if menu_width > 0:
            rows = self.menu_rows()
            if not rows:
                rows = [("category", "All", -1)]
            if self.selected_menu_row >= len(rows):
                self.selected_menu_row = len(rows) - 1
            menu_y = output_y
            menu_rows_available = max(1, h - menu_y - footer_rows)
            menu_start = menu_scroll_start(len(rows), self.selected_menu_row, menu_rows_available)
            visible_rows = rows[menu_start : menu_start + menu_rows_available]
            menu_end = min(len(rows), menu_start + menu_rows_available)
            title = "Tools" if self.menu_category == "All" else self.menu_category
            if menu_start > 0 or menu_end < len(rows):
                position = f"{menu_start + 1}-{menu_end}/{len(rows)}"
                title = f"{title} {position}" if len(title) + len(position) + 1 <= menu_width - 2 else position
            if menu_y > 1:
                self.safe_addstr(menu_y - 1, 1, title[: menu_width - 2], self.color(CP_PANEL_TITLE, curses.A_BOLD))
            for screen_idx, (kind, label, idx) in enumerate(visible_rows):
                y = menu_y + screen_idx
                row_index = menu_start + screen_idx
                selected = row_index == self.selected_menu_row
                attr = self.color(CP_MENU_SELECTED) if selected else self.color(CP_MENU_ITEM)
                prefix = ">" if selected else " "
                if kind == "category":
                    marker = "-" if label in self.expanded_categories else "+"
                    text = f"{prefix}{marker} {label}"
                    if not selected and marker == "-":
                        attr = self.color(CP_MENU_TITLE, curses.A_BOLD)
                else:
                    name = label if len(label) <= menu_width - 5 else self.menu_label(label, compact)
                    text = f"{prefix}  {name}"
                self.safe_addstr(y, 1, text.ljust(max(1, menu_width - 2))[: max(1, menu_width - 2)], attr)
            for y in range(1, h - footer_rows):
                self.safe_addstr(y, menu_width, "|", self.color(CP_BORDER))
            out_x = menu_width + 1 if large_text else menu_width + 2
        else:
            out_x = 0
        out_w = max(10, w - out_x - 1)
        out_h = max(1, h - output_y - footer_rows)
        with self.lock:
            frame = self.signal_frame if out_w >= 44 and out_h >= 13 else None
            if frame:
                visible = [frame.ssid, frame.details]
                self.scroll = 0
            else:
                lines = self.display_lines(self.output_lines, large_text)
                total = len(lines)
                self.scroll = min(self.scroll, max(0, total - out_h))
                visible = lines[self.scroll : self.scroll + out_h]
        if output_y > 1:
            title = "Wi-Fi signal" if frame else self.title
            state = ""
            if self.busy:
                state = "Stopping" if self.stop_event.is_set() else "Live" if frame else "Running"
                if self.busy_started_at:
                    state += f" {int(time.monotonic() - self.busy_started_at)}s"
            elif not self.menu_visible:
                state = f"Enter: {self.selected_label()}"
            if state:
                self.safe_addstr(output_y - 1, out_x + out_w - len(state), state, self.color(CP_MENU_TITLE, curses.A_BOLD))
            self.safe_addstr(output_y - 1, out_x, truncate_line(title, out_w - len(state) - 1),
                             self.color(CP_PANEL_TITLE, curses.A_BOLD))
        for i, line in enumerate(self.wrap_lines(visible, out_w)):
            self.draw_output_line(output_y + i, out_x, line, out_w)

        if frame:
            self.draw_signal_graph(frame, out_x, output_y + 3, out_w, out_h - 3)
            scroll_info = f"{frame.count} valid  ? unavailable"
        else:
            scroll_info = visible_range_status(self.scroll, out_h, total)
        self.draw_bar(h - 2, f" {self.status}", scroll_info)
        context = self.contextual_footer_hint()
        if context:
            bottom = f" {context}"
        else:
            if self.menu_visible:
                kind, label, _ = rows[self.selected_menu_row]
                action = "run" if kind == "action" else "fold" if label in self.expanded_categories else "open"
                bottom = f" Enter {action}  m hide"
                if w >= 54:
                    bottom += "  Tab group"
            elif output_y == 1:
                bottom = f" Enter {self.menu_label(self.selected_label(), True)}  m menu"
            else:
                bottom = " m menu  1-8 select"
            for hint in ("v view", "r repeat" if self.last_action_runner else "", "s save", "t target"):
                if hint and len(bottom) + len(hint) + 2 <= w - 16:
                    bottom += "  " + hint
        help_hint = "" if self.busy_title == "Serial" else ("? help" if self.picker_scanning else "? help  q quit")
        self.draw_bar(h - 1, bottom, help_hint)
        self.stdscr.refresh()

    @staticmethod
    def wrap_lines(lines: Iterable[str], width: int) -> list[str]:
        return [truncate_line(line.replace("\t", "    "), width) for line in lines]

    def draw_bar(self, y: int, left: str, right: str = "", pair_id: int = CP_STATUS) -> None:
        """Reserve the right-hand field before truncating status or key hints."""
        width = max(0, self.stdscr.getmaxyx()[1] - 1)
        right = truncate_line(right, width)
        left_width = max(0, width - _cells(right) - bool(right))
        text = _field(left, left_width)
        if right:
            text += (" " if left_width else "") + right
        self.safe_addstr(y, 0, text, self.color(pair_id, curses.A_BOLD if pair_id == CP_HEADER else curses.A_NORMAL))
        if pair_id == CP_STATUS and y == self.stdscr.getmaxyx()[0] - 1 and self.has_colors:
            for match in re.finditer(r"(?<!\S)(?:Enter|Up/Down|Tab|1-8|1-9|[a-z?])(?= )", text):
                self.safe_addstr(y, match.start(), match[0], self.color(CP_STATUS, curses.A_BOLD))

    def safe_addstr(self, y: int, x: int, text: str, attr: int = curses.A_NORMAL) -> None:
        h, w = self.stdscr.getmaxyx()
        if y < 0 or y >= h or x < 0 or x >= w:
            return
        try:
            if not text.isprintable():
                text = "".join(c if c.isprintable() else " " for c in text)
            text = truncate_line(text, w - x - 1)
            self.stdscr.addnstr(y, x, text, len(text), attr)
        except UnicodeEncodeError:
            fallback = text.encode(self.stdscr.encoding, "replace").decode(self.stdscr.encoding)
            self.safe_addstr(y, x, fallback, attr)
        except curses.error:
            pass


def main() -> None:
    curses.wrapper(lambda stdscr: PocketNetApp(stdscr).run())


if __name__ == "__main__":
    main()
