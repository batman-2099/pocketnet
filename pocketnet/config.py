"""Configuration defaults and validation for PocketNet."""

from __future__ import annotations

import json
from pathlib import Path

APP_NAME = "PocketNet TUI"
VERSION = "1.25.20"
MENU_WIDTH = 30
DEFAULT_PORTS = "22,53,80,443"
DEFAULT_HTTP_URL = "https://example.com"
POCKETTERM35_MAX_WIDTH = 80
POCKETTERM35_MAX_HEIGHT = 24
CONFIG_PATH = Path("~/.config/pocketnet/config.json")
DENSITY_LEVELS = ("summary", "normal", "verbose")
MENU_CATEGORIES: dict[str, list[str]] = {
    "All": [],
    "Connectivity": ["Dashboard", "Quick check", "Ping"],
    "Network": ["DNS lookup", "TCP ports", "HTTP check", "Trace route", "LAN scan", "mDNS traffic", "Speedtest"],
    "Wireless": ["Status", "SSID list", "Signal", "Wi-Fi Join"],
    "Bluetooth": ["Bluetooth scan"],
    "System": ["NetBird", "Tool check", "Help", "Update", "Reboot"],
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
    "Bluetooth scan": "Bluetooth scan",
    "Dashboard": "Dashboard",
    "DNS lookup": "DNS lookup",
    "HTTP check": "HTTP check",
    "LAN scan": "LAN scan",
    "mDNS traffic": "mDNS traffic",
    "NetBird": "NetBird",
    "Ping": "Ping",
    "Quick check": "Quick check",
    "Reboot": "Reboot",
    "Speedtest": "Speedtest",
    "SSID list": "SSID list",
    "Signal": "Signal",
    "TCP ports": "TCP ports",
    "Tool check": "Tool check",
    "Trace route": "Trace route",
    "Update": "Update",
    "Wi-Fi Join": "Wi-Fi Join",
    "Status": "Status",
}
DEFAULT_CONFIG: dict[str, str | bool] = {
    "profile": "pocketterm35",
    "compact_mode": "auto",
    "menu_category": "All",
    "output_density": "summary",
    "large_text_mode": "auto",
    "menu_style": "categories",
    "menu_visible": False,
    "expanded_categories": "",
    "target": "1.1.1.1",
    "dns_host": "raspberrypi.com",
    "dns_server": "",
    "ports": DEFAULT_PORTS,
    "ping_count": "6",
    "url": DEFAULT_HTTP_URL,
    "cidr": "",
}
_VALID_COMPACT_STRINGS = {"auto", "1", "true", "yes", "on", "compact", "0", "false", "no", "off", "full"}
_VALID_LARGE_TEXT_STRINGS = {"auto", "1", "true", "yes", "on", "large", "0", "false", "no", "off", "normal"}


def normalize_config(raw: dict[str, object] | None = None) -> dict[str, str | bool]:
    config = dict(DEFAULT_CONFIG)
    if raw:
        for key in config:
            value = raw.get(key)
            if isinstance(value, (str, bool)):
                config[key] = value
    if str(config.get("output_density")) not in DENSITY_LEVELS:
        config["output_density"] = "summary"
    if str(config.get("menu_category")) not in MENU_CATEGORIES:
        config["menu_category"] = "All"
    compact_mode = config.get("compact_mode")
    if not isinstance(compact_mode, bool) and str(compact_mode).strip().lower() not in _VALID_COMPACT_STRINGS:
        config["compact_mode"] = "auto"
    large_text_mode = config.get("large_text_mode")
    if not isinstance(large_text_mode, bool) and str(large_text_mode).strip().lower() not in _VALID_LARGE_TEXT_STRINGS:
        config["large_text_mode"] = "auto"
    return config


def load_config(path: Path = CONFIG_PATH) -> dict[str, str | bool]:
    """Load PocketTerm35-oriented UI defaults with optional user overrides."""
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return normalize_config()
    return normalize_config(data if isinstance(data, dict) else None)


def save_config(config: dict[str, str | bool], path: Path = CONFIG_PATH) -> None:
    target = path.expanduser()
    target.parent.mkdir(parents=True, exist_ok=True)
    serializable = {key: config[key] for key in DEFAULT_CONFIG if key in config}
    target.write_text(json.dumps(serializable, indent=2, sort_keys=True) + "\n", encoding="utf-8")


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
