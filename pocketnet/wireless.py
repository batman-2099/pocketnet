"""Wireless, mDNS permission, and Wi-Fi join helpers."""

from __future__ import annotations

import math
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
        if default and default.startswith("wl"):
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


def _signal_percent(value: str | int | None) -> int:
    """Use the picker's -1 sentinel for unavailable measurements."""
    try:
        pct = int(value)
    except (TypeError, ValueError):
        return -1
    return pct if 0 <= pct <= 100 else -1


def wifi_signal_sample() -> dict[str, str | int] | None:
    """Return the current Wi-Fi signal sample using nmcli, then /proc fallback."""
    if command_exists("nmcli"):
        result = run_cmd(["nmcli", "-t", "-f", "ACTIVE,SSID,SIGNAL,CHAN,RATE,SECURITY,DEVICE", "dev", "wifi"], timeout=5)
        if result.returncode == 0:
            for raw in result.output.splitlines():
                row = _split_nmcli_fields(raw)
                if len(row) < 3 or row[0].lower() not in {"yes", "*"}:
                    continue
                signal = _signal_percent(row[2])
                if signal < 0:
                    continue
                return {
                    "ssid": row[1] or "<hidden>",
                    "signal": signal,
                    "channel": row[3] if len(row) > 3 else "",
                    "rate": row[4] if len(row) > 4 else "",
                    "security": row[5] if len(row) > 5 else "",
                    "iface": row[6] if len(row) > 6 else "",
                    "source": "nmcli",
                }
            return None

    return passive_signal_sample()


def passive_signal_sample() -> dict[str, str | int] | None:
    """Read the kernel's current link quality without requesting a scan."""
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
            if not math.isfinite(quality) or quality < 0:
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


def _dbm(signal: str) -> float:
    try:
        value = float(signal.partition(" ")[0])
    except ValueError:
        return -math.inf
    return value if math.isfinite(value) else -math.inf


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
    issues = []
    scanned = False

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
        for raw in result.output.splitlines() if result.returncode == 0 else []:
            parts = _split_nmcli_fields(raw)
            if len(parts) < 7:
                continue
            in_use, ssid, bssid, chan, _, signal, security = parts[:7]
            networks.append({
                "ssid": ssid or "<hidden>",
                "signal_percent": _signal_percent(signal),
                "channel": chan,
                "frequency": "",
                "security": security or "open",
                "bssid": bssid,
                "in_use": in_use == "*",
                "iface": parts[7] if len(parts) > 7 else "",
                "source": "nmcli",
            })
        if networks:
            networks.sort(key=lambda ap: (str(ap["ssid"]).lower(), -int(ap["signal_percent"])))
            lines.append("* = currently connected")
            lines.append("     sig ch  security     SSID  BSSID  iface")
            for ap in networks[:40]:
                marker = "*" if ap["in_use"] else " "
                pct = int(ap["signal_percent"])
                signal = "?" if pct < 0 else str(pct)
                lines.append(f"{marker} {signal:>3}% ch {ap['channel']:<3} {ap['security']:<12} {ap['ssid']}  {ap['bssid']}  {ap['iface']}")
            return DiagnosticResult("Wi-Fi scan", "ok", lines).as_display_lines(), networks
        reason = result.output.strip().splitlines()
        if result.returncode:
            issues.append(reason[0] if reason else f"nmcli failed (rc={result.returncode})")
        elif not reason:
            scanned = True
        else:
            issues.append("Could not read nmcli scan results.")
        lines.extend(reason or [f"No nmcli scan output. rc={result.returncode}"])
        lines.append("nmcli did not return parseable AP rows; trying iw if available.")

    if not command_exists("iw"):
        if scanned:
            return DiagnosticResult("Wi-Fi scan", "warn", lines).as_display_lines(), networks
        if not issues:
            issues = ["No scanner available.", "sudo apt install network-manager iw"]
        return DiagnosticResult("Wi-Fi scan", "error", lines).as_display_lines(*issues), networks

    lines += section("iw scan")
    ifaces = [iface] if iface else wireless_interfaces()
    if not ifaces:
        ifaces = ["wlan0"]
        lines.append("No wireless interface found; trying wlan0.")
    for iface in ifaces:
        lines += section(f"{iface} access points")
        result = run_cmd(["iw", "dev", iface, "scan"], timeout=25)
        if result.returncode != 0:
            reason = result.output.strip().splitlines()
            issues.append(reason[0] if reason else f"iw failed on {iface} (rc={result.returncode})")
            lines.extend(reason or [f"No output. rc={result.returncode}"])
            lines.append("Tip: some adapters require sudo for iw scans:")
            lines.append(f"  sudo iw dev {iface} scan")
            continue

        scanned = True
        aps = []
        current: dict[str, str | bool] | None = None
        for raw in result.output.splitlines():
            line = raw.strip()
            if match := re.match(r"BSS\s+((?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2})(?=\s|\(|$)", line):
                if current:
                    aps.append(current)
                bssid = match.group(1)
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

        lines.append("signal  pct  freq   security  SSID  BSSID")
        aps.sort(key=lambda ap: (str(ap["ssid"]).lower(), -_dbm(str(ap["signal"]))))
        for index, ap in enumerate(aps):
            security = str(ap.get("security", "open"))
            if security == "open" and ap.get("privacy"):
                security = "secured"
            dbm = _dbm(str(ap["signal"]))
            # Approximate -100 dBm as 0% and -50 dBm as 100%.
            pct = -1 if dbm == -math.inf else round(max(0, min(100, 2 * (dbm + 100))))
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

    networks.sort(key=lambda ap: int(ap["signal_percent"]), reverse=True)
    if networks:
        return DiagnosticResult("Wi-Fi scan", "ok", lines).as_display_lines(), networks
    status = "warn" if scanned else "error"
    return DiagnosticResult("Wi-Fi scan", status, lines).as_display_lines(*issues), networks


def wifi_scan() -> list[str]:
    """Text-mode SSID list using nmcli when available, then iw as fallback."""
    lines, _networks = scan_wifi_networks()
    return lines


def ap_signal_sample_from_networks(networks: list[dict[str, str | int | bool]], ssid: str, bssid: str = "", iface: str = "") -> dict[str, str | int] | None:
    wanted_bssid = bssid.strip().lower()
    best = None
    signal = -1
    for ap in networks:
        if wanted_bssid:
            if str(ap.get("bssid", "")).strip().lower() != wanted_bssid:
                continue
        elif ap.get("ssid") != ssid:
            continue
        pct = _signal_percent(ap.get("signal_percent"))
        if pct > signal:
            best, signal = ap, pct
    if best is None:
        return None
    ap = best
    return {
        "ssid": str(ap.get("ssid", ssid)),
        "signal": signal,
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


def wifi_join_missing_text() -> list[str]:
    lines = [f"Wi-Fi Join at {now_stamp()}"]
    lines += section("Missing tool")
    lines.append("Joining Wi-Fi from PocketNet requires NetworkManager's nmcli command.")
    lines.append("Install/enable NetworkManager on Raspberry Pi OS with:")
    lines.append("  sudo apt update")
    lines.append("  sudo apt install network-manager")
    lines.append("  sudo systemctl enable --now NetworkManager")
    lines.append("")
    lines.append("Then reopen PocketNet and choose Wi-Fi Join again.")
    return DiagnosticResult("Wi-Fi Join", "error", lines).as_display_lines()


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
        return wifi_join_missing_text()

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
    lines.append("Ask an administrator to grant capture capabilities to tcpdump only:")
    lines.append("  sudo apt install tcpdump libcap2-bin")
    lines.append(f"  sudo setcap cap_net_raw,cap_net_admin=eip {path}")
    lines.append(f"  getcap {path}")
    lines.append("Restrict tcpdump execution to trusted users.")
    return lines
