"""Configuration defaults and validation for PocketNet."""

from __future__ import annotations

import json
from pathlib import Path

APP_NAME = "PocketNet TUI"
VERSION = "1.25.0"
MENU_WIDTH = 22
DEFAULT_PORTS = "22,53,80,443"
DEFAULT_HTTP_URL = "https://example.com"
POCKETTERM35_MAX_WIDTH = 80
POCKETTERM35_MAX_HEIGHT = 24
CONFIG_PATH = Path("~/.config/pocketnet/config.json")
DENSITY_LEVELS = ("summary", "normal", "verbose")
MENU_CATEGORIES: dict[str, list[str]] = {
    "All": [],
    "Bluetooth": ["Bluetooth list", "Bluetooth scan"],
    "Connectivity": ["Continuous ping", "Dashboard", "Ping", "Quick check"],
    "Network": ["DNS lookup", "HTTP check", "LAN sweep", "mDNS traffic", "TCP ports", "Trace route"],
    "System": ["Help", "NetBird", "Speedtest", "Tool check", "Update"],
    "Wireless": ["Join Wi-Fi", "SSID list", "SSID scan", "Wi-Fi/link"],
}
CATEGORY_ORDER = tuple(MENU_CATEGORIES)
QUICK_SHORTCUTS = {
    "1": "Quick check",
    "2": "Dashboard",
    "3": "Ping",
    "4": "DNS lookup",
    "5": "Wi-Fi/link",
    "6": "SSID list",
    "7": "NetBird",
    "8": "Tool check",
}
COMPACT_LABELS = {
    "Bluetooth list": "BT list",
    "Bluetooth scan": "BT scan",
    "Continuous ping": "Cont ping",
    "DNS lookup": "DNS",
    "HTTP check": "HTTP",
    "Join Wi-Fi": "Join WiFi",
    "mDNS traffic": "mDNS",
    "Quick check": "Quick",
    "Trace route": "Trace",
    "Update": "Update",
    "Wi-Fi/link": "WiFi",
}
DEFAULT_CONFIG: dict[str, str | bool] = {
    "profile": "pocketterm35",
    "compact_mode": "auto",
    "menu_category": "All",
    "output_density": "normal",
    "menu_style": "categories",
}
_VALID_COMPACT_STRINGS = {"auto", "1", "true", "yes", "on", "compact", "0", "false", "no", "off", "full"}


def normalize_config(raw: dict[str, object] | None = None) -> dict[str, str | bool]:
    config = dict(DEFAULT_CONFIG)
    if raw:
        for key in config:
            value = raw.get(key)
            if isinstance(value, (str, bool)):
                config[key] = value
    if str(config.get("output_density")) not in DENSITY_LEVELS:
        config["output_density"] = "normal"
    if str(config.get("menu_category")) not in MENU_CATEGORIES:
        config["menu_category"] = "All"
    compact_mode = config.get("compact_mode")
    if not isinstance(compact_mode, bool) and str(compact_mode).strip().lower() not in _VALID_COMPACT_STRINGS:
        config["compact_mode"] = "auto"
    return config


def load_config(path: Path = CONFIG_PATH) -> dict[str, str | bool]:
    """Load PocketTerm35-oriented UI defaults with optional user overrides."""
    try:
        data = json.loads(path.expanduser().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return normalize_config()
    return normalize_config(data if isinstance(data, dict) else None)


def compact_mode_for_size(height: int, width: int, setting: str | bool = "auto") -> bool:
    if isinstance(setting, bool):
        return setting
    value = str(setting).strip().lower()
    if value in {"1", "true", "yes", "on", "compact"}:
        return True
    if value in {"0", "false", "no", "off", "full"}:
        return False
    return height <= POCKETTERM35_MAX_HEIGHT or width <= POCKETTERM35_MAX_WIDTH
