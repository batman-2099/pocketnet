"""Bluetooth helpers backed by BlueZ/bluetoothctl."""

from __future__ import annotations

import re

from .commands import command_exists, run_cmd
from .diagnostics import now_stamp, section
from .results import DiagnosticResult


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def bluetooth_status_lines() -> list[str]:
    """Return Bluetooth adapter status using bluetoothctl/rfkill when available."""
    lines = [f"Bluetooth scan at {now_stamp()}"]
    failed = False
    if command_exists("rfkill"):
        lines += section("rfkill")
        result = run_cmd(["rfkill", "list", "bluetooth"], timeout=5)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No rfkill Bluetooth output. rc={result.returncode}"])
    if command_exists("bluetoothctl"):
        lines += section("Bluetooth controllers")
        result = run_cmd(["bluetoothctl", "list"], timeout=5)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No controllers listed. rc={result.returncode}"])
        lines += section("Bluetooth show")
        result = run_cmd(["bluetoothctl", "show"], timeout=5)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No bluetoothctl show output. rc={result.returncode}"])
    return DiagnosticResult("Bluetooth status", "error" if failed else "ok", lines).as_display_lines()


def bluetooth_controllers() -> list[dict[str, str | bool]]:
    """Return Bluetooth controllers from bluetoothctl list."""
    if not command_exists("bluetoothctl"):
        return []
    result = run_cmd(["bluetoothctl", "list"], timeout=5)
    controllers: list[dict[str, str | bool]] = []
    for raw in result.output.splitlines():
        line = raw.strip()
        match = re.match(r"^Controller\s+([0-9A-Fa-f:]{17})\s*(.*)$", line)
        if not match:
            continue
        mac = match.group(1).upper()
        rest = match.group(2).strip()
        is_default = "[default]" in rest.lower()
        name = re.sub(r"\s*\[default\]\s*", "", rest, flags=re.IGNORECASE).strip() or "Bluetooth adapter"
        controllers.append({"mac": mac, "name": name, "default": is_default})
    return controllers


def format_bluetooth_controllers(controllers: list[dict[str, str | bool]]) -> list[str]:
    lines = []
    for idx, ctrl in enumerate(controllers, start=1):
        marker = " default" if ctrl.get("default") else ""
        lines.append(f"{idx}. {ctrl.get('mac')}  {ctrl.get('name')}{marker}")
    return lines


def clean_terminal_line(line: str) -> str:
    """Remove terminal control sequences from interactive tool output."""
    line = ANSI_ESCAPE_RE.sub("", line)
    line = line.replace("\r", "")
    line = CONTROL_CHAR_RE.sub("", line)
    return line.strip()


def is_useful_bluetooth_line(line: str) -> bool:
    """Keep Bluetooth scan output readable by hiding prompts/echoes/noisy setup lines."""
    if not line:
        return False
    lower = line.lower()
    if line.startswith("[bluetoothctl]>") or line.startswith("[bluetooth]#"):
        return False
    if lower.startswith(("select ", "power on", "agent on", "default-agent", "discoverable off", "pairable off", "menu scan", "clear", "back", "scan on")):
        return False
    if lower in {"agent registered", "agent is already registered", "default agent request successful", "changing power on succeeded", "changing discoverable off succeeded", "changing pairable off succeeded", "menu scan:"}:
        return False
    if "new_settings:" in lower:
        return False
    return True


def bluetooth_missing_text(title: str = "Bluetooth scan") -> list[str]:
    lines = [f"{title} at {now_stamp()}"]
    lines += section("Missing tool")
    lines.append("bluetoothctl was not found. PocketNet uses BlueZ/bluetoothctl for Bluetooth text scanning.")
    lines.append("Install it with:")
    lines.append("  sudo apt update")
    lines.append("  sudo apt install bluez bluetooth")
    lines.append("  sudo systemctl enable --now bluetooth")
    lines.append("")
    lines.append("Then reopen PocketNet and choose Bluetooth scan again.")
    return DiagnosticResult(title, "error", lines).as_display_lines()


def bluetooth_setup_hint_text() -> list[str]:
    lines = bluetooth_status_lines()
    lines += section("Tips")
    lines.append("If scanning does not show devices, make sure Bluetooth is unblocked and powered on:")
    lines.append("  rfkill unblock bluetooth")
    lines.append("  bluetoothctl power on")
    lines.append("  bluetoothctl show")
    lines.append("  systemctl status bluetooth")
    lines.append("")
    lines.append("Bluetooth only shows devices that are currently advertising or discoverable.")
    lines.append("Phones often need their Bluetooth settings screen open to appear in scans.")
    lines.append("Some adapters need a reboot after BlueZ is installed or after group membership changes.")
    return lines


def bluetoothctl_preamble_commands() -> list[str]:
    """Commands sent to an interactive bluetoothctl session before scanning."""
    return ["power on", "scan on"]
