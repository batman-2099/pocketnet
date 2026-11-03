"""Wireless, mDNS permission, and Wi-Fi join helpers."""

from __future__ import annotations

import os
import re
from pathlib import Path

from .commands import command_exists, command_path, run_cmd
from .diagnostics import default_interface, now_stamp, section
from .results import DiagnosticResult


def wireless_interfaces() -> list[str]:
    """Return wireless interface names, preferring iw because it only lists Wi-Fi devices."""
    ifaces: list[str] = []
    if command_exists("iw"):
        result = run_cmd(["iw", "dev"], timeout=5)
        for line in result.output.splitlines():
            match = re.search(r"Interface\s+(\S+)", line)
            if match:
                ifaces.append(match.group(1))
    if not ifaces:
        default = default_interface()
        if default and default.startswith(("wl", "wlan")):
            ifaces.append(default)
    if not ifaces and Path("/sys/class/net/wlan0").exists():
        ifaces.append("wlan0")
    return ifaces


def _split_nmcli_fields(raw: str) -> list[str]:
    fields = [""]
    escaped = False
    for char in raw:
        if escaped:
            fields[-1] += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == ":":
            fields.append("")
        else:
            fields[-1] += char
    if escaped:
        fields[-1] += "\\"
    return fields


def wifi_signal_sample() -> dict[str, str | int] | None:
    """Return the current Wi-Fi signal sample using nmcli, then /proc fallback."""
    if command_exists("nmcli"):
        result = run_cmd(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,CHAN,RATE,SECURITY,DEVICE", "dev", "wifi"], timeout=5)
        rows = [_split_nmcli_fields(raw) for raw in result.output.splitlines() if raw.strip()] if result.returncode == 0 else []
        active = [row for row in rows if row and row[0].lower() in {"yes", "*"}]
        if result.returncode == 0 and not active:
            return None
        row = active[0] if active else []
        if len(row) >= 3:
            try:
                signal = int(row[2] or "0")
            except ValueError:
                signal = 0
            return {
                "ssid": row[1] or "<hidden>",
                "signal": max(0, min(100, signal)),
                "channel": row[3] if len(row) > 3 else "",
                "rate": row[4] if len(row) > 4 else "",
                "security": row[5] if len(row) > 5 else "",
                "iface": row[6] if len(row) > 6 else "",
                "source": "nmcli",
            }

    proc_wireless = Path("/proc/net/wireless")
    try:
        lines = proc_wireless.read_text(encoding="utf-8").splitlines()[2:]
    except OSError:
        lines = []
    for raw in lines:
        fields = raw.split()
        if len(fields) >= 4:
            iface = fields[0].rstrip(":")
            try:
                quality = float(fields[2].rstrip("."))
            except ValueError:
                continue
            signal = int(round((quality / 70.0) * 100))
            return {
                "ssid": iface,
                "signal": max(0, min(100, signal)),
                "channel": "",
                "rate": "",
                "security": "",
                "iface": iface,
                "source": "/proc/net/wireless",
            }
    return None


def _pct_from_dbm(dbm_text: str) -> int:
    """Convert an iw dBm signal into an approximate 0-100 percent value."""
    try:
        dbm = float(str(dbm_text).split()[0])
    except (ValueError, TypeError):
        return -1
    # Simple handheld-friendly mapping: -100 dBm ~= 0%, -50 dBm ~= 100%.
    return max(0, min(100, int(round(2 * (dbm + 100)))))


def scan_wifi_networks(iface: str | None = None) -> tuple[list[str], list[dict[str, str | int | bool]]]:
    """Return display lines and parsed nearby APs.

    Each parsed AP includes ssid, signal_percent, channel/frequency, security,
    bssid, in_use, iface, and source fields when available.
    """
    lines = [f"Wi-Fi SSID list at {now_stamp()}"]
    if iface:
        lines.append(f"Interface: {iface}")
    lines.append("Use Signal for the current connection, or SSID picker m to monitor a selected AP.")
    lines.append("Duplicate SSIDs are shown by BSSID with strongest APs first for roaming checks.")
    lines.append("Press Enter on this SSID list to pick a network and join it.")
    lines.append("Shows nearby access points. Signal/security details depend on driver permissions.")
    networks: list[dict[str, str | int | bool]] = []

    if command_exists("nmcli"):
        lines += section("nmcli scan")
        cmd = [
            "nmcli",
            "-t",
            "-f",
            "IN-USE,SSID,BSSID,CHAN,RATE,SIGNAL,SECURITY,DEVICE",
            "dev",
            "wifi",
            "list",
        ]
        if iface:
            cmd.extend(["ifname", iface])
        cmd.extend(["--rescan", "yes"])
        result = run_cmd(cmd, timeout=20)
        rows = []
        for raw in result.output.splitlines() if result.returncode == 0 else []:
            parts = _split_nmcli_fields(raw)
            if len(parts) < 7:
                continue
            in_use, ssid, bssid, chan, rate, signal, security = parts[:7]
            device = parts[7] if len(parts) > 7 else ""
            ssid = ssid or "<hidden>"
            security = security or "open"
            marker = "*" if in_use == "*" else " "
            try:
                pct = int(signal)
            except ValueError:
                pct = -1
            networks.append({
                "ssid": ssid,
                "signal_percent": pct,
                "channel": chan,
                "frequency": "",
                "security": security,
                "bssid": bssid,
                "in_use": in_use == "*",
                "iface": device,
                "source": "nmcli",
            })
            rows.append((ssid.lower(), -pct, f"{marker} {signal:>3}% ch {chan:<3} {security:<12} {ssid}  {bssid}  {device}"))
        if rows:
            lines.append("* = currently connected")
            lines.append("     sig ch  security     SSID  BSSID  iface")
            for _, __, row in sorted(rows)[:40]:
                lines.append(row)
            return DiagnosticResult("Wi-Fi scan", "ok", lines).as_display_lines(), sorted(networks, key=lambda ap: (str(ap.get("ssid", "")).lower(), -int(ap.get("signal_percent", -1))),)
        lines.extend(result.output.splitlines() or [f"No nmcli scan output. rc={result.returncode}"])
        lines.append("nmcli did not return parseable AP rows; trying iw if available.")

    if not command_exists("iw"):
        lines += section("No scanner available")
        lines.append("Install a scanner tool with:")
        lines.append("  sudo apt install network-manager iw")
        return DiagnosticResult("Wi-Fi scan", "error", lines).as_display_lines(), networks

    lines += section("iw scan")
    ifaces = [iface] if iface else wireless_interfaces()
    if not ifaces:
        ifaces = ["wlan0"]
        lines.append("No wireless interface found; trying wlan0.")
    for iface in ifaces:
        lines += section(f"{iface} access points")
        result = run_cmd(["iw", "dev", iface, "scan"], timeout=25)
        if result.returncode != 0:
            lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
            lines.append("Tip: some adapters require sudo for iw scans:")
            lines.append(f"  sudo iw dev {iface} scan")
            continue

        aps = []
        current: dict[str, str | bool] | None = None
        for raw in result.output.splitlines():
            line = raw.strip()
            if line.startswith("BSS "):
                if current:
                    aps.append(current)
                bssid = line.split()[1].split("(", 1)[0]
                current = {"bssid": bssid, "ssid": "<hidden>", "signal": "?", "freq": "?", "security": "open", "privacy": False}
            elif current is not None:
                if line.startswith("SSID:"):
                    ssid = raw.lstrip().split(":", 1)[1].removeprefix(" ")
                    current["ssid"] = ssid or "<hidden>"
                elif line.startswith("signal:"):
                    current["signal"] = line.split(":", 1)[1].strip().replace(" dBm", "")
                elif line.startswith("freq:"):
                    current["freq"] = line.split(":", 1)[1].strip()
                elif line.startswith("capability:") and "Privacy" in line:
                    current["privacy"] = True
                elif line.startswith("RSN:"):
                    current["security"] = "WPA2/RSN"
                elif line.startswith("WPA:"):
                    current["security"] = "WPA"
        if current:
            aps.append(current)

        if not aps:
            lines.append("No access points parsed from iw output.")
            continue

        def signal_key(ap: dict[str, str | bool]) -> float:
            try:
                return float(str(ap.get("signal", "-999")).split()[0])
            except ValueError:
                return -999.0

        lines.append("signal  pct  freq   security  SSID  BSSID")
        for index, ap in enumerate(sorted(aps, key=lambda item: (str(item.get("ssid", "")).lower(), -signal_key(item)))):
            security = str(ap.get("security", "open"))
            if security == "open" and ap.get("privacy"):
                security = "secured"
            pct = _pct_from_dbm(str(ap.get("signal", "?")))
            pct_text = " ?%" if pct < 0 else f"{pct:3d}%"
            ssid = str(ap.get("ssid", "<hidden>"))
            bssid = str(ap.get("bssid", ""))
            freq = str(ap.get("freq", "?"))
            signal = str(ap.get("signal", "?"))
            if index < 40:
                lines.append(f"{signal:>6}  {pct_text}  {freq:<5}  {security:<8}  {ssid}  {bssid}")
            networks.append({
                "ssid": ssid,
                "signal_percent": pct,
                "channel": "",
                "frequency": freq,
                "security": security,
                "bssid": bssid,
                "in_use": False,
                "iface": iface,
                "source": "iw",
            })

    return DiagnosticResult("Wi-Fi scan", "ok" if networks else "warn", lines).as_display_lines(), sorted(networks, key=lambda ap: int(ap.get("signal_percent", -1)), reverse=True)


def wifi_scan() -> list[str]:
    """Text-mode SSID list using nmcli when available, then iw as fallback."""
    lines, _networks = scan_wifi_networks()
    return lines


def ap_signal_sample_from_networks(networks: list[dict[str, str | int | bool]], ssid: str, bssid: str = "", iface: str = "") -> dict[str, str | int] | None:
    wanted_ssid = ssid
    wanted_bssid = bssid.strip().lower()
    matches = []
    for ap in networks:
        ap_ssid = str(ap.get("ssid", ""))
        ap_bssid = str(ap.get("bssid", "")).strip().lower()
        if wanted_bssid:
            if ap_bssid != wanted_bssid:
                continue
        elif ap_ssid != wanted_ssid:
            continue
        matches.append(ap)
    if not matches:
        return None
    ap = max(matches, key=lambda item: int(item.get("signal_percent", -1)))
    signal = int(ap.get("signal_percent", 0))
    return {
        "ssid": str(ap.get("ssid", wanted_ssid)),
        "signal": max(0, min(100, signal)),
        "channel": str(ap.get("channel") or ap.get("frequency") or ""),
        "rate": "",
        "security": str(ap.get("security", "")),
        "iface": str(ap.get("iface", iface)),
        "bssid": str(ap.get("bssid", bssid)),
        "source": str(ap.get("source", "scan")),
    }


def wifi_ap_signal_sample(ssid: str, bssid: str = "", iface: str = "") -> dict[str, str | int] | None:
    """Return a signal sample for a scanned AP that may not be connected."""
    _lines, networks = scan_wifi_networks(iface or None)
    return ap_signal_sample_from_networks(networks, ssid, bssid, iface)


def wifi_join_network(ssid: str, password: str, iface: str | None = None, *, hidden: bool = False) -> list[str]:
    """Join a Wi-Fi network using NetworkManager/nmcli."""
    lines = [f"Wi-Fi Join at {now_stamp()}"]
    iface = (iface or "").strip()

    if not ssid:
        lines += section("Missing SSID")
        lines.append("No SSID was entered, so no connection attempt was made.")
        return DiagnosticResult("Wi-Fi Join", "error", lines).as_display_lines()

    if any(ord(char) < 32 or ord(char) == 127 for char in password):
        lines += section("Invalid password")
        lines.append("Wi-Fi passwords cannot contain control characters.")
        return DiagnosticResult("Wi-Fi Join", "error", lines).as_display_lines()

    if not command_exists("nmcli"):
        lines += section("Missing tool")
        lines.append("Joining Wi-Fi from PocketNet requires NetworkManager's nmcli command.")
        lines.append("Install/enable NetworkManager on Raspberry Pi OS with:")
        lines.append("  sudo apt update")
        lines.append("  sudo apt install network-manager")
        lines.append("  sudo systemctl enable --now NetworkManager")
        lines.append("")
        lines.append("Then reopen PocketNet and choose Wi-Fi Join again.")
        return DiagnosticResult("Wi-Fi Join", "error", lines).as_display_lines()

    lines += section("Request")
    lines.append(f"SSID: {ssid}")
    lines.append(f"Interface: {iface or 'auto'}")
    lines.append("Password: supplied" if password else "Password: blank/open network")
    lines.append("The password is sent over stdin, not command arguments. NetworkManager may save it in the connection profile.")

    if iface:
        run_cmd(["nmcli", "dev", "wifi", "rescan", "ifname", iface], timeout=15)
    else:
        run_cmd(["nmcli", "dev", "wifi", "rescan"], timeout=15)

    cmd = ["nmcli"]
    if password:
        cmd.append("--ask")
    cmd += ["dev", "wifi", "connect", ssid]
    if iface:
        cmd += ["ifname", iface]
    if hidden:
        cmd += ["hidden", "yes"]

    # nmcli --ask reads a hidden password from stdin; EOF prevents further prompts.
    input_options = {"input_text": password + "\n"} if password else {}
    lines += section("Connect")
    lines.append(" ".join(cmd))
    result = run_cmd(cmd, timeout=45, **input_options)

    tried_sudo = False
    auth_error = "not authorized to control networking" in result.output.lower()
    if result.returncode != 0 and auth_error and command_exists("sudo") and os.geteuid() != 0:
        tried_sudo = True
        lines.append("NetworkManager denied this user. Retrying once with sudo -n nmcli...")
        sudo_cmd = ["sudo", "-n"] + cmd
        lines.append(" ".join(sudo_cmd))
        result = run_cmd(sudo_cmd, timeout=45, **input_options)

    output = (result.output.replace(password, "********") if password else result.output).splitlines()
    lines.extend(output or [f"No output. rc={result.returncode}"])

    lines += section("Current Wi-Fi state")
    state = run_cmd(["nmcli", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", "status"], timeout=8)
    state_output = state.output.replace(password, "********") if password else state.output
    lines.extend(state_output.splitlines() or [f"No nmcli device status output. rc={state.returncode}"])

    if result.returncode == 0:
        lines.append("")
        lines.append("OK: connection command completed.")
        lines.append("Run Dashboard or Quick check to verify IP, route, and DNS.")
    else:
        lines.append("")
        lines.append("Connection failed or needs attention.")
        if "not authorized to control networking" in result.output.lower():
            lines.append("This user is still not authorized to control NetworkManager.")
            lines.append("For a trusted local session, opt in to the NetworkManager permission grant:")
            lines.append("  POCKETNET_NETWORKMANAGER_PERMISSIONS=1 ./install.sh")
            lines.append("Then log out/back in for netdev membership to take effect.")
            lines.append("Existing polkit rules are preserved and require manual review.")
            lines.append("Remote sessions need administrator-configured NetworkManager authorization.")
        elif tried_sudo and ("a password is required" in result.output.lower() or "password" in result.output.lower()):
            lines.append("sudo is available, but PocketNet could not prompt for a sudo password inside the TUI.")
            lines.append("Run this once before starting PocketNet, then try Wi-Fi Join again:")
            lines.append("  sudo -v")
            lines.append("  pocketnet")
        lines.append("Check that the SSID/password are correct and that Wi-Fi is unblocked:")
        lines.append("  nmcli radio wifi on")
        lines.append("  rfkill list")
    if password:
        lines = [line.replace(password, "********") for line in lines]
    return DiagnosticResult("Wi-Fi Join", "ok" if result.returncode == 0 else "error", lines).as_display_lines()


def tcpdump_has_capture_permission() -> bool:
    """Return True when tcpdump likely has enough privilege to capture packets."""
    if os.geteuid() == 0:
        return True
    path = command_path("tcpdump")
    if not path or not command_exists("getcap"):
        return False
    result = run_cmd(["getcap", path], timeout=3)
    lower = result.output.lower()
    return "cap_net_raw" in lower and "cap_net_admin" in lower


def tcpdump_permission_text() -> list[str]:
    path = command_path("tcpdump") or "$(command -v tcpdump)"
    lines = [f"mDNS traffic at {now_stamp()}"]
    lines += section("Packet capture permission required")
    lines.append("Viewing mDNS traffic uses tcpdump to capture UDP 5353 multicast packets.")
    lines.append("tcpdump usually needs root or packet-capture capabilities.")
    lines.append("")
    lines.append("Permanent fix:")
    lines.append("  sudo apt install tcpdump libcap2-bin")
    lines.append(f"  sudo setcap cap_net_raw,cap_net_admin=eip {path}")
    lines.append(f"  getcap {path}")
    lines.append("")
    lines.append("Temporary workaround:")
    lines.append("  sudo pocketnet")
    return lines
