"""Configuration defaults and validation for PocketNet."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile

APP_NAME = "PocketNet TUI"
VERSION = "1.25.51"
MENU_WIDTH = 35
DEFAULT_PORTS = "22,53,80,443"
DEFAULT_HTTP_URL = "https://example.com"
POCKETTERM35_MAX_WIDTH = 80
POCKETTERM35_MAX_HEIGHT = 24
CONFIG_PATH = Path("~/.config/pocketnet/config.json")
DENSITY_LEVELS = ("summary", "normal", "verbose")
COLOR_THEMES = ("default", "dark", "contrast", "mono")
MENU_CATEGORIES: dict[str, list[str]] = {
    "All": [],
    "Network": ["Ping", "DNS lookup", "TCP ports", "HTTP check", "Trace route", "LAN scan", "mDNS traffic", "Speedtest", "iperf3", "ethtool", "Link monitor"],
    "Wireless": ["Status", "SSID list", "Signal", "Wi-Fi Join"],
    "Bluetooth": ["Bluetooth scan"],
    "System": ["NetBird", "ttyd", "Tool check", "Health", "Serial", "SSH", "Themes", "Profiles", "Compare runs", "Export", "Help", "Reinstall", "Update", "Reboot"],
}
CATEGORY_ORDER = tuple(MENU_CATEGORIES)
QUICK_SHORTCUTS = {
    "1": "Quick check",
    "2": "Dashboard",
    "3": "Ping",
    "4": "DNS lookup",
    "5": "Status",
    "6": "SSID list",
    "7": "NetBird",
    "8": "Tool check",
}
COMPACT_LABELS = {
    "Bluetooth scan": "BT scan",
    "Dashboard": "Dash",
    "DNS lookup": "DNS",
    "HTTP check": "HTTP",
    "LAN scan": "LAN",
    "mDNS traffic": "mDNS",
    "NetBird": "NetBird",
    "Ping": "Ping",
    "Quick check": "Quick",
    "Reboot": "Reboot",
    "Reinstall": "Reinstall",
    "Speedtest": "Speed",
    "iperf3": "iperf3",
    "SSID list": "SSIDs",
    "Signal": "Signal",
    "TCP ports": "TCP",
    "Health": "Health",
    "Tool check": "Tools",
    "Serial": "Serial",
    "Trace route": "Trace",
    "SSH": "SSH",
    "ethtool": "ethtool",
    "Link monitor": "Link live",
    "Profiles": "Profiles",
    "Compare runs": "Compare",
    "Themes": "Themes",
    "Update": "Update",
    "Export": "Export",
    "ttyd": "ttyd",
    "Wi-Fi Join": "Join",
    "Status": "Status",
}
DEFAULT_CONFIG: dict[str, str | bool] = {
    "compact_mode": "auto",
    "menu_category": "All",
    "output_density": "normal",
    "large_text_mode": "auto",
    "menu_visible": False,
    "color_theme": "default",
    "expanded_categories": "",
    "target": "1.1.1.1",
    "dns_host": "raspberrypi.com",
    "dns_server": "",
    "ports": DEFAULT_PORTS,
    "ping_count": "6",
    "url": DEFAULT_HTTP_URL,
    "cidr": "",
    "serial_device": "",
    "serial_baud": "115200",
    "recent_targets": "[]",
    "recent_ports": "[]",
    "recent_urls": "[]",
    "recent_cidrs": "[]",
    "network_profiles": "{}",
}
_VALID_COMPACT_STRINGS = {"auto", "1", "true", "yes", "on", "compact", "0", "false", "no", "off", "full"}
_VALID_LARGE_TEXT_STRINGS = {"auto", "1", "true", "yes", "on", "large", "0", "false", "no", "off", "normal"}
_VALID_COLOR_THEMES = set(COLOR_THEMES)


def normalize_config(raw: dict[str, object] | None = None) -> dict[str, str | bool]:
    config = dict(DEFAULT_CONFIG)
    if raw:
        for key in config:
            value = raw.get(key)
            if isinstance(value, (str, bool)):
                config[key] = value
    if str(config.get("output_density")) not in DENSITY_LEVELS:
        config["output_density"] = DEFAULT_CONFIG["output_density"]
    if str(config.get("menu_category")) not in MENU_CATEGORIES:
        config["menu_category"] = "All"
    compact_mode = config.get("compact_mode")
    if not isinstance(compact_mode, bool) and str(compact_mode).strip().lower() not in _VALID_COMPACT_STRINGS:
        config["compact_mode"] = "auto"
    large_text_mode = config.get("large_text_mode")
    if not isinstance(large_text_mode, bool) and str(large_text_mode).strip().lower() not in _VALID_LARGE_TEXT_STRINGS:
        config["large_text_mode"] = "auto"
    if str(config.get("color_theme")) not in _VALID_COLOR_THEMES:
        config["color_theme"] = "default"
    return config


def load_config(path: Path = CONFIG_PATH) -> dict[str, str | bool]:
    """Load PocketTerm35-oriented UI defaults with optional user overrides."""
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return normalize_config()
    return normalize_config(data if isinstance(data, dict) else None)


def save_config(config: dict[str, str | bool], path: Path = CONFIG_PATH) -> None:
    target = path.expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    serializable = {key: config[key] for key in DEFAULT_CONFIG if key in config}
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=target.parent, prefix=f".{target.name}.", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(json.dumps(serializable, indent=2, sort_keys=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def compact_mode_for_size(height: int, width: int, setting: str | bool = "auto") -> bool:
    if isinstance(setting, bool):
        return setting
    value = str(setting).strip().lower()
    if value in {"1", "true", "yes", "on", "compact"}:
        return True
    if value in {"0", "false", "no", "off", "full"}:
        return False
    return height <= POCKETTERM35_MAX_HEIGHT or width <= POCKETTERM35_MAX_WIDTH


def large_text_mode_for_size(height: int, width: int, setting: str | bool = "auto") -> bool:
    if isinstance(setting, bool):
        return setting
    value = str(setting).strip().lower()
    if value in {"1", "true", "yes", "on", "large"}:
        return True
    if value in {"0", "false", "no", "off", "normal"}:
        return False
    return height <= 20 or width <= 64
