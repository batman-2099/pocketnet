#!/usr/bin/env python3
"""
PocketNet TUI - compact network diagnostics for Raspberry Pi OS terminals.

Designed for small handheld terminals such as the Waveshare PocketTerm35.
Uses only the Python standard library plus common Linux commands such as
ip, ping, tracepath/traceroute, wavemon, iw, nmcli, tcpdump, bluetoothctl, speedtest-cli, and getent when available.
"""

from __future__ import annotations

import concurrent.futures
import curses
import curses.textpad
import datetime as _dt
import ipaddress
import json
import os
import re
import select
import shutil
import socket
import subprocess
import textwrap
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Callable, Iterable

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
    "System": ["Help", "NetBird", "Speedtest", "Tool check"],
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
    "Wi-Fi/link": "WiFi",
}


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


class CmdResult:
    def __init__(self, returncode: int, output: str):
        self.returncode = returncode
        self.output = output


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def wavemon_has_net_admin() -> bool:
    """Return True when wavemon should be able to open its scan screen without sudo."""
    if os.geteuid() == 0:
        return True
    path = shutil.which("wavemon")
    if not path or not command_exists("getcap"):
        return False
    result = run_cmd(["getcap", path], timeout=3)
    return "cap_net_admin" in result.output.lower()


def wavemon_permission_text() -> list[str]:
    path = shutil.which("wavemon") or "$(command -v wavemon)"
    lines = [f"Wavemon permission check at {now_stamp()}"]
    lines += section("CAP_NET_ADMIN required")
    lines.append("wavemon's scan screen needs CAP_NET_ADMIN permission.")
    lines.append("PocketNet can use sudo when available, or you can grant wavemon the capability once:")
    lines.append("  sudo apt install libcap2-bin")
    lines.append(f"  sudo setcap cap_net_admin=eip {path}")
    lines.append(f"  getcap {path}")
    lines.append("")
    lines.append("After that, choose SSID scan again.")
    lines.append("SSID list can still use nmcli/iw as a saveable text scan.")
    return lines


def run_cmd(cmd: list[str], timeout: int = 10) -> CmdResult:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
        return CmdResult(proc.returncode, proc.stdout.rstrip())
    except FileNotFoundError:
        return CmdResult(127, f"Command not found: {cmd[0]}")
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        return CmdResult(124, (out.rstrip() + f"\nTimed out after {timeout}s").strip())


def section(title: str) -> list[str]:
    return ["", f"== {title} =="]


def load_config() -> dict[str, str | bool]:
    """Load PocketTerm35-oriented UI defaults with optional user overrides."""
    config: dict[str, str | bool] = {
        "profile": "pocketterm35",
        "compact_mode": "auto",
        "menu_category": "All",
        "output_density": "normal",
        "menu_style": "categories",
    }
    path = CONFIG_PATH.expanduser()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return config
    if isinstance(data, dict):
        for key in config:
            if key in data and isinstance(data[key], (str, bool)):
                config[key] = data[key]
    if str(config.get("output_density")) not in DENSITY_LEVELS:
        config["output_density"] = "normal"
    if str(config.get("menu_category")) not in MENU_CATEGORIES:
        config["menu_category"] = "All"
    return config


def compact_mode_for_size(height: int, width: int, setting: str | bool = "auto") -> bool:
    if isinstance(setting, bool):
        return setting
    value = str(setting).strip().lower()
    if value in {"1", "true", "yes", "on", "compact"}:
        return True
    if value in {"0", "false", "no", "off", "full"}:
        return False
    return height <= POCKETTERM35_MAX_HEIGHT or width <= POCKETTERM35_MAX_WIDTH


def build_profile_bar(target: str, status: str, density: str, compact: bool, busy: bool) -> str:
    busy_mark = "*" if busy else ""
    if compact:
        return f"PN {VERSION}{busy_mark} | tgt {target} | {density} | {status}"
    return f" {APP_NAME} {VERSION}{busy_mark} | target={target} | density={density} | {status} "


def summarize_result_lines(title: str, lines: list[str]) -> list[str]:
    """Put a compact status summary before verbose command output."""
    if lines and lines[0].startswith(("✓ ", "! ", "✗ ")):
        return lines
    joined = "\n".join(lines).lower()
    failed = any(word in joined for word in ("failed", "fail", "error", "timeout", "timed out", "unreachable", "not found", "missing", "denied"))
    warned = any(word in joined for word in ("warn", "weak", "hidden", "unknown", "no default"))
    if failed:
        summary = f"✗ {title}: needs attention"
    elif warned:
        summary = f"! {title}: check warnings"
    else:
        summary = f"✓ {title}: complete"
    return [summary, "", "== Details ==", *lines]


def initial_dashboard_lines(target: str, density: str = "normal") -> list[str]:
    """PocketTerm35-friendly startup dashboard with summary first."""
    return [
        "✓ PocketNet ready",
        "",
        "== PocketTerm35 dashboard ==",
        f"Target: {target}",
        f"Density: {density}",
        f"Host: {local_hostname()}",
        "Run Quick check for gateway, DNS, route, and WAN status.",
        "Shortcuts: 1 Quick  2 Dash  3 Ping  4 DNS  5 WiFi  6 SSID  7 NetBird  8 Tools",
    ]


def is_table_like_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if "  " in stripped and len(stripped.split()) >= 4:
        return True
    return bool(re.match(r"^(SSID|signal|\*?\s*\d{1,3}%|\d+\.\d+\.\d+\.\d+\s+dev\s+)", stripped))


def truncate_line(line: str, width: int) -> str:
    if width <= 1:
        return line[:width]
    if len(line) <= width:
        return line
    return line[: max(0, width - 1)].rstrip() + "…"


def local_hostname() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return "unknown"


def default_gateway() -> str | None:
    result = run_cmd(["ip", "route", "show", "default"], timeout=3)
    for line in result.output.splitlines():
        match = re.search(r"default via (\S+)", line)
        if match:
            return match.group(1)
    return None


def default_interface() -> str | None:
    result = run_cmd(["ip", "route", "show", "default"], timeout=3)
    for line in result.output.splitlines():
        match = re.search(r"\bdev (\S+)", line)
        if match:
            return match.group(1)
    return None


def detect_default_cidr() -> str:
    if not command_exists("ip"):
        return "192.168.1.0/24"
    result = run_cmd(["ip", "-j", "-4", "addr", "show", "scope", "global"], timeout=3)
    try:
        data = json.loads(result.output or "[]")
    except json.JSONDecodeError:
        return "192.168.1.0/24"

    preferred_iface = default_interface()
    candidates = []
    for iface in data:
        name = iface.get("ifname", "")
        for addr in iface.get("addr_info", []):
            local = addr.get("local")
            prefixlen = addr.get("prefixlen")
            if not local or prefixlen is None:
                continue
            try:
                interface = ipaddress.IPv4Interface(f"{local}/{prefixlen}")
            except ValueError:
                continue
            # A sweep broader than /24 is slow and noisy on a handheld. Use a
            # /24 slice containing this host as the default.
            if interface.network.prefixlen < 24:
                network = ipaddress.IPv4Network(f"{local}/24", strict=False)
            else:
                network = interface.network
            score = 0 if name == preferred_iface else 1
            candidates.append((score, str(network)))
    candidates.sort()
    return candidates[0][1] if candidates else "192.168.1.0/24"


def is_probably_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def parse_ports(text: str, max_ports: int = 96) -> list[int]:
    ports: list[int] = []
    for chunk in re.split(r"[\s,]+", text.strip()):
        if not chunk:
            continue
        if "-" in chunk:
            left, right = chunk.split("-", 1)
            try:
                start = int(left)
                end = int(right)
            except ValueError as exc:
                raise ValueError(f"Invalid port list entry: {chunk!r}. Use numbers or ranges like 22,80,443 or 1-1024.") from exc
            if start > end:
                start, end = end, start
            if not (1 <= start <= 65535 and 1 <= end <= 65535):
                raise ValueError(f"Invalid port range: {chunk!r}. Ports must be from 1 through 65535.")
            range_size = end - start + 1
            if range_size > max_ports:
                raise ValueError(f"Too many ports ({range_size}). Limit is {max_ports} per run.")
            ports.extend(range(start, end + 1))
        else:
            try:
                port = int(chunk)
            except ValueError as exc:
                raise ValueError(f"Invalid port list entry: {chunk!r}. Use numbers or ranges like 22,80,443 or 1-1024.") from exc
            if not 1 <= port <= 65535:
                raise ValueError(f"Invalid port list entry: {chunk!r}. Ports must be from 1 through 65535.")
            ports.append(port)
    unique = sorted(set(ports))
    if len(unique) > max_ports:
        raise ValueError(f"Too many ports ({len(unique)}). Limit is {max_ports} per run.")
    if not unique:
        raise ValueError("No valid ports supplied. Use ports from 1 through 65535.")
    return unique


def menu_scroll_start(total_items: int, selected: int, visible_rows: int) -> int:
    """Return the first visible menu index that keeps selected visible."""
    if total_items <= 0 or visible_rows <= 0:
        return 0
    selected = max(0, min(selected, total_items - 1))
    max_start = max(0, total_items - visible_rows)
    if selected < 0:
        return 0
    if selected >= visible_rows:
        return min(max_start, selected - visible_rows + 1)
    return 0


def ping_once(host: str, timeout_sec: int = 1) -> bool:
    if not command_exists("ping"):
        return False
    cmd = ["ping", "-c", "1", "-W", str(timeout_sec), "-n", host]
    result = run_cmd(cmd, timeout=timeout_sec + 2)
    return result.returncode == 0


def collect_dashboard() -> list[str]:
    lines = [
        f"{APP_NAME} {VERSION}",
        f"Time: {now_stamp()}",
        f"Host: {local_hostname()}",
    ]

    try:
        uptime = Path("/proc/uptime").read_text().split()[0]
        total = int(float(uptime))
        days, rem = divmod(total, 86400)
        hours, rem = divmod(rem, 3600)
        mins, _ = divmod(rem, 60)
        lines.append(f"Uptime: {days}d {hours}h {mins}m")
    except Exception:
        pass

    lines += section("Interfaces")
    if command_exists("ip"):
        result = run_cmd(["ip", "-brief", "address"], timeout=3)
        lines.extend(result.output.splitlines() or ["No interface data returned."])
    else:
        lines.append("ip command not found.")

    lines += section("Default Route")
    if command_exists("ip"):
        result = run_cmd(["ip", "route", "show", "default"], timeout=3)
        lines.extend(result.output.splitlines() or ["No default route detected."])
    else:
        lines.append("ip command not found.")

    lines += section("DNS Servers")
    try:
        resolv = Path("/etc/resolv.conf").read_text(errors="replace")
        dns_lines = [line for line in resolv.splitlines() if line.strip() and not line.startswith("#")]
        lines.extend(dns_lines or ["No DNS entries in /etc/resolv.conf."])
    except OSError as exc:
        lines.append(f"Could not read /etc/resolv.conf: {exc}")

    lines += section("Neighbor Cache")
    if command_exists("ip"):
        result = run_cmd(["ip", "neigh", "show"], timeout=3)
        lines.extend(result.output.splitlines()[:20] or ["No neighbors in cache yet."])
    else:
        lines.append("ip command not found.")

    return lines


def quick_check(target: str) -> list[str]:
    lines = [f"Quick connectivity check at {now_stamp()}", f"Target: {target}"]

    gw = default_gateway()
    iface = default_interface()
    lines += section("Local path")
    lines.append(f"Default interface: {iface or 'not detected'}")
    lines.append(f"Default gateway:   {gw or 'not detected'}")

    if gw:
        lines += section("Gateway ping")
        result = run_cmd(["ping", "-c", "3", "-W", "2", "-n", gw], timeout=8)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    lines += section("Target ping")
    result = run_cmd(["ping", "-c", "4", "-W", "2", "-n", target], timeout=12)
    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    lines += section("DNS sanity")
    dns_host = "raspberrypi.com"
    try:
        started = time.monotonic()
        infos = socket.getaddrinfo(dns_host, None)
        elapsed_ms = (time.monotonic() - started) * 1000
        addrs = sorted({item[4][0] for item in infos})
        lines.append(f"{dns_host}: {', '.join(addrs[:6])} ({elapsed_ms:.0f} ms)")
    except OSError as exc:
        lines.append(f"DNS lookup failed for {dns_host}: {exc}")

    lines += section("Route to target")
    if command_exists("ip"):
        result = run_cmd(["ip", "route", "get", target], timeout=5)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    else:
        lines.append("ip command not found.")

    return lines


def ping_test(target: str) -> list[str]:
    lines = [f"Ping test at {now_stamp()}", f"Target: {target}"]
    cmd = ["ping", "-c", "6", "-W", "2", "-n", target]
    result = run_cmd(cmd, timeout=18)
    lines += section("Command")
    lines.append(" ".join(cmd))
    lines += section("Output")
    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return lines


def normalize_dns_server(value: str | None) -> str:
    value = (value or "").strip()
    if value.lower() in ("", "default", "system", "sys", "none", "-"):
        return ""
    if value.startswith("@"):
        value = value[1:].strip()
    return value


def dns_lookup(hostname: str, dns_server: str = "") -> list[str]:
    dns_server = normalize_dns_server(dns_server)
    server_label = dns_server or "system default"
    lines = [f"DNS lookup at {now_stamp()}", f"Host: {hostname}", f"DNS server: {server_label}"]

    if dns_server:
        lines += section("Selected DNS server")
        if not command_exists("dig"):
            lines.append("dig is required for querying a specific DNS server.")
            lines.append("Install it with: sudo apt install dnsutils")
            lines.append("Falling back to the system resolver below.")
        else:
            for record_type in ("A", "AAAA"):
                cmd = ["dig", f"@{dns_server}", hostname, record_type, "+time=3", "+tries=1", "+noall", "+answer", "+stats"]
                lines += section(f"dig {record_type}")
                lines.append(" ".join(cmd))
                result = run_cmd(cmd, timeout=8)
                out_lines = result.output.splitlines()
                lines.extend(out_lines or [f"No output. rc={result.returncode}"])
            return lines

    lines += section("Python resolver")
    try:
        started = time.monotonic()
        infos = socket.getaddrinfo(hostname, None)
        elapsed_ms = (time.monotonic() - started) * 1000
        seen: set[str] = set()
        for family, _, _, _, sockaddr in infos:
            addr = sockaddr[0]
            fam = "IPv6" if family == socket.AF_INET6 else "IPv4"
            key = f"{fam} {addr}"
            if key not in seen:
                lines.append(key)
                seen.add(key)
        lines.append(f"Resolver time: {elapsed_ms:.1f} ms")
    except OSError as exc:
        lines.append(f"Lookup failed: {exc}")

    if command_exists("getent"):
        lines += section("getent hosts")
        result = run_cmd(["getent", "hosts", hostname], timeout=5)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    if command_exists("resolvectl"):
        lines += section("resolvectl")
        result = run_cmd(["resolvectl", "query", hostname], timeout=8)
        lines.extend(result.output.splitlines()[:30] or [f"No output. rc={result.returncode}"])

    if command_exists("dig"):
        lines += section("dig default resolver")
        result = run_cmd(["dig", hostname, "+time=3", "+tries=1", "+short"], timeout=8)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    return lines


def trace_route(target: str) -> list[str]:
    lines = [f"Route trace at {now_stamp()}", f"Target: {target}"]

    if command_exists("ip"):
        lines += section("Kernel route")
        result = run_cmd(["ip", "route", "get", target], timeout=5)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    lines += section("Hop trace")
    if command_exists("traceroute"):
        cmd = ["traceroute", "-n", "-w", "2", "-q", "1", "-m", "20", target]
        result = run_cmd(cmd, timeout=50)
    elif command_exists("tracepath"):
        cmd = ["tracepath", "-n", "-m", "20", target]
        result = run_cmd(cmd, timeout=50)
    else:
        lines.append("Install traceroute or tracepath for hop tracing:")
        lines.append("  sudo apt install traceroute iputils-tracepath")
        return lines
    lines.append(" ".join(cmd))
    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return lines


def tcp_port_check(host: str, ports_text: str) -> list[str]:
    try:
        ports = parse_ports(ports_text)
    except ValueError as exc:
        return [
            f"TCP port check at {now_stamp()}",
            f"Host: {host}",
            f"Ports: {ports_text}",
            "",
            "== Invalid port list ==",
            str(exc),
            "Examples: 22,80,443 or 1-1024. Limit is 96 ports per run.",
        ]
    lines = [
        f"TCP port check at {now_stamp()}",
        f"Host: {host}",
        f"Ports: {', '.join(str(p) for p in ports)}",
        "This is a simple connect check, not a stealth or vulnerability scan.",
    ]

    def check(port: int) -> tuple[int, bool, float, str]:
        started = time.monotonic()
        try:
            with socket.create_connection((host, port), timeout=2.0):
                return port, True, (time.monotonic() - started) * 1000, "open"
        except OSError as exc:
            return port, False, (time.monotonic() - started) * 1000, str(exc).replace("\n", " ")

    lines += section("Results")
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(32, len(ports))) as executor:
        futures = [executor.submit(check, port) for port in ports]
        for future in concurrent.futures.as_completed(futures):
            port, ok, elapsed_ms, message = future.result()
            status = "OPEN " if ok else "closed"
            lines.append(f"{port:5d}/tcp  {status:6s}  {elapsed_ms:7.1f} ms  {message}")
    lines += ["", "Tip: use a small list such as 22,80,443 or 1-1024 only on networks you own or administer."]
    return lines


def http_check(url: str) -> list[str]:
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    scheme = url.split(":", 1)[0].lower()
    lines = [f"HTTP check at {now_stamp()}", f"URL: {url}"]
    if scheme not in {"http", "https"}:
        lines += section("Unsupported URL scheme")
        lines.append("Only http:// and https:// URLs are supported by the HTTP check.")
        lines.append("Example: https://example.com")
        return lines

    def request(method: str):
        req = urllib.request.Request(
            url,
            method=method,
            headers={"User-Agent": f"{APP_NAME}/{VERSION}"},
        )
        started = time.monotonic()
        with urllib.request.urlopen(req, timeout=10) as response:
            # Read a small amount so GET can validate that bytes are flowing.
            body = response.read(1024) if method == "GET" else b""
            elapsed_ms = (time.monotonic() - started) * 1000
            return response, body, elapsed_ms

    lines += section("Response")
    try:
        response, body, elapsed_ms = request("HEAD")
    except urllib.error.HTTPError as exc:
        # HTTPError still contains useful status/header information.
        elapsed_ms = 0.0
        response = exc
        body = b""
    except Exception as first_exc:
        lines.append(f"HEAD failed: {first_exc}")
        lines.append("Trying GET...")
        try:
            response, body, elapsed_ms = request("GET")
        except Exception as exc:
            lines.append(f"GET failed: {exc}")
            return lines

    status = getattr(response, "status", getattr(response, "code", "unknown"))
    final_url = getattr(response, "url", url)
    lines.append(f"Status: {status}")
    lines.append(f"Final URL: {final_url}")
    if elapsed_ms:
        lines.append(f"Elapsed: {elapsed_ms:.1f} ms")
    if body:
        lines.append(f"Read: {len(body)} bytes")

    lines += section("Headers")
    headers = getattr(response, "headers", {})
    for key in ["server", "date", "content-type", "content-length", "location", "cache-control"]:
        value = headers.get(key) if hasattr(headers, "get") else None
        if value:
            lines.append(f"{key}: {value}")
    return lines


def wifi_status() -> list[str]:
    lines = [f"Wi-Fi / link status at {now_stamp()}"]

    lines += section("Wireless interfaces")
    if command_exists("iw"):
        result = run_cmd(["iw", "dev"], timeout=5)
        iw_lines = result.output.splitlines()
        lines.extend(iw_lines or [f"No iw output. rc={result.returncode}"])
        ifaces = []
        for line in iw_lines:
            match = re.search(r"Interface\s+(\S+)", line)
            if match:
                ifaces.append(match.group(1))
        for iface in ifaces:
            lines += section(f"iw {iface} link")
            result = run_cmd(["iw", iface, "link"], timeout=5)
            lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    else:
        lines.append("iw command not found. Install with: sudo apt install iw")

    lines += section("/proc/net/wireless")
    try:
        wireless = Path("/proc/net/wireless").read_text(errors="replace")
        lines.extend(wireless.splitlines() or ["No wireless data."])
    except OSError as exc:
        lines.append(f"Could not read /proc/net/wireless: {exc}")

    lines += section("Ethernet/link summary")
    if command_exists("ip"):
        result = run_cmd(["ip", "-brief", "link"], timeout=3)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return lines


def lan_sweep(cidr: str) -> list[str]:
    try:
        network = ipaddress.ip_network(cidr, strict=False)
    except ValueError as exc:
        return [f"Invalid CIDR: {cidr}", str(exc)]

    lines = [f"LAN sweep at {now_stamp()}", f"Network: {network}"]
    if network.version != 4:
        lines.append("Only IPv4 LAN sweeps are supported.")
        return lines
    if network.prefixlen < 24:
        lines.append("Refusing broad sweep: use /24 or smaller to keep this handheld-friendly.")
        lines.append(f"Example based on first address: {ipaddress.ip_network(str(next(network.hosts())) + '/24', strict=False)}")
        return lines

    hosts = [str(ip) for ip in network.hosts()]
    if not hosts:
        hosts = [str(network.network_address)]
    if len(hosts) > 254:
        lines.append(f"Refusing {len(hosts)} hosts. Limit is 254.")
        return lines

    lines.append(f"Pinging {len(hosts)} host(s) with 1s timeout...")
    started = time.monotonic()
    live_hosts: list[str] = []
    max_workers = min(32, max(1, len(hosts)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(ping_once, host, 1): host for host in hosts}
        for future in concurrent.futures.as_completed(futures):
            host = futures[future]
            try:
                if future.result():
                    live_hosts.append(host)
            except Exception:
                pass
    elapsed = time.monotonic() - started

    lines += section("Ping responders")
    for host in sorted(live_hosts, key=lambda item: ipaddress.ip_address(item)):
        lines.append(host)
    if not live_hosts:
        lines.append("No ping replies. Some hosts block ICMP; check neighbor cache below.")
    lines.append(f"Elapsed: {elapsed:.1f}s")

    lines += section("Neighbor cache after sweep")
    if command_exists("ip"):
        result = run_cmd(["ip", "-4", "neigh", "show"], timeout=5)
        neigh = result.output.splitlines()
        network_neigh = []
        for line in neigh:
            first = line.split(maxsplit=1)[0] if line.split() else ""
            try:
                if ipaddress.ip_address(first) in network:
                    network_neigh.append(line)
            except ValueError:
                continue
        lines.extend(network_neigh or ["No matching neighbor-cache entries."])
    else:
        lines.append("ip command not found.")
    return lines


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


def wavemon_missing_text() -> list[str]:
    lines = [f"Wavemon SSID scanner at {now_stamp()}"]
    lines += section("Missing tool")
    lines.append("wavemon is not installed.")
    lines.append("Install it on Raspberry Pi OS with:")
    lines.append("  sudo apt update")
    lines.append("  sudo apt install wavemon")
    lines.append("")
    lines.append("After installing, choose SSID scan again.")
    lines.append("Fallback text scan is available from the SSID list menu item.")
    return lines


def _pct_from_dbm(dbm_text: str) -> int:
    """Convert an iw dBm signal into an approximate 0-100 percent value."""
    try:
        dbm = float(str(dbm_text).split()[0])
    except (ValueError, TypeError):
        return -1
    # Simple handheld-friendly mapping: -100 dBm ~= 0%, -50 dBm ~= 100%.
    return max(0, min(100, int(round(2 * (dbm + 100)))))


def scan_wifi_networks() -> tuple[list[str], list[dict[str, str | int | bool]]]:
    """Return display lines and parsed nearby APs.

    Each parsed AP includes ssid, signal_percent, channel/frequency, security,
    bssid, in_use, iface, and source fields when available.
    """
    lines = [f"Wi-Fi SSID list at {now_stamp()}"]
    lines.append("For the live interactive scanner, choose SSID scan to launch wavemon.")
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
            "--rescan",
            "yes",
        ]
        result = run_cmd(cmd, timeout=20)
        rows = []
        for raw in result.output.splitlines():
            # nmcli -t escapes ':' as '\:' inside fields, so split only on unescaped colons.
            parts = re.split(r"(?<!\\):", raw)
            parts = [part.replace("\\:", ":") for part in parts]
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
            rows.append((pct, f"{marker} {signal:>3}% ch {chan:<3} {security:<12} {ssid}  {bssid}"))
        if rows:
            lines.append("* = currently connected")
            lines.append("     sig ch  security     SSID  BSSID")
            for _, row in sorted(rows, key=lambda item: item[0], reverse=True)[:40]:
                lines.append(row)
            return lines, sorted(networks, key=lambda ap: int(ap.get("signal_percent", -1)), reverse=True)[:40]
        lines.extend(result.output.splitlines() or [f"No nmcli scan output. rc={result.returncode}"])
        lines.append("nmcli did not return parseable AP rows; trying iw if available.")

    if not command_exists("iw"):
        lines += section("No scanner available")
        lines.append("Install a scanner tool with:")
        lines.append("  sudo apt install network-manager iw")
        return lines, networks

    lines += section("iw scan")
    ifaces = wireless_interfaces()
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
                current = {"bssid": bssid, "ssid": "<hidden>", "signal": "?", "freq": "?", "security": "open", "rsn": False, "wpa": False, "privacy": False}
            elif current is not None:
                if line.startswith("SSID:"):
                    ssid = line.split(":", 1)[1].strip()
                    current["ssid"] = ssid or "<hidden>"
                elif line.startswith("signal:"):
                    current["signal"] = line.split(":", 1)[1].strip().replace(" dBm", "")
                elif line.startswith("freq:"):
                    current["freq"] = line.split(":", 1)[1].strip()
                elif line.startswith("capability:") and "Privacy" in line:
                    current["privacy"] = True
                elif line.startswith("RSN:"):
                    current["rsn"] = True
                    current["security"] = "WPA2/RSN"
                elif line.startswith("WPA:"):
                    current["wpa"] = True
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
        for ap in sorted(aps, key=signal_key, reverse=True)[:40]:
            security = str(ap.get("security", "open"))
            if security == "open" and ap.get("privacy"):
                security = "secured"
            pct = _pct_from_dbm(str(ap.get("signal", "?")))
            pct_text = " ?%" if pct < 0 else f"{pct:3d}%"
            ssid = str(ap.get("ssid", "<hidden>"))
            bssid = str(ap.get("bssid", ""))
            freq = str(ap.get("freq", "?"))
            signal = str(ap.get("signal", "?"))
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

    return lines, sorted(networks, key=lambda ap: int(ap.get("signal_percent", -1)), reverse=True)[:40]


def wifi_scan() -> list[str]:
    """Text-mode SSID list using nmcli when available, then iw as fallback."""
    lines, _networks = scan_wifi_networks()
    return lines


def wifi_join_network(ssid: str, password: str, iface: str | None = None) -> list[str]:
    """Join a Wi-Fi network using NetworkManager/nmcli."""
    lines = [f"Join Wi-Fi at {now_stamp()}"]
    ssid = ssid.strip()
    iface = (iface or "").strip()

    if not ssid:
        lines += section("Missing SSID")
        lines.append("No SSID was entered, so no connection attempt was made.")
        return lines

    if not command_exists("nmcli"):
        lines += section("Missing tool")
        lines.append("Joining Wi-Fi from PocketNet requires NetworkManager's nmcli command.")
        lines.append("Install/enable NetworkManager on Raspberry Pi OS with:")
        lines.append("  sudo apt update")
        lines.append("  sudo apt install network-manager")
        lines.append("  sudo systemctl enable --now NetworkManager")
        lines.append("")
        lines.append("Then reopen PocketNet and choose Join Wi-Fi again.")
        return lines

    lines += section("Request")
    lines.append(f"SSID: {ssid}")
    lines.append(f"Interface: {iface or 'auto'}")
    lines.append("Password: supplied" if password else "Password: blank/open network")
    lines.append("Using nmcli. Passwords are not saved in PocketNet logs unless NetworkManager saves the connection profile.")

    if iface:
        run_cmd(["nmcli", "dev", "wifi", "rescan", "ifname", iface], timeout=15)
    else:
        run_cmd(["nmcli", "dev", "wifi", "rescan"], timeout=15)

    cmd = ["nmcli", "dev", "wifi", "connect", ssid]
    if password:
        cmd += ["password", password]
    if iface:
        cmd += ["ifname", iface]

    display_cmd = ["nmcli", "dev", "wifi", "connect", ssid]
    if password:
        display_cmd += ["password", "********"]
    if iface:
        display_cmd += ["ifname", iface]

    lines += section("Connect")
    lines.append(" ".join(display_cmd))
    result = run_cmd(cmd, timeout=45)

    tried_sudo = False
    auth_error = "not authorized to control networking" in result.output.lower()
    if result.returncode != 0 and auth_error and command_exists("sudo") and os.geteuid() != 0:
        tried_sudo = True
        lines.append("NetworkManager denied this user. Retrying once with sudo -n nmcli...")
        sudo_cmd = ["sudo", "-n"] + cmd
        sudo_display_cmd = ["sudo", "-n"] + display_cmd
        lines.append(" ".join(sudo_display_cmd))
        result = run_cmd(sudo_cmd, timeout=45)

    output = result.output.splitlines()
    lines.extend(output or [f"No output. rc={result.returncode}"])

    lines += section("Current Wi-Fi state")
    state = run_cmd(["nmcli", "-f", "DEVICE,TYPE,STATE,CONNECTION", "dev", "status"], timeout=8)
    lines.extend(state.output.splitlines() or [f"No nmcli device status output. rc={state.returncode}"])

    if result.returncode == 0:
        lines.append("")
        lines.append("OK: connection command completed.")
        lines.append("Run Dashboard or Quick check to verify IP, route, and DNS.")
    else:
        lines.append("")
        lines.append("Connection failed or needs attention.")
        if "not authorized to control networking" in result.output.lower():
            lines.append("This user is still not authorized to control NetworkManager.")
            lines.append("Run the updated install script, then reboot or log out/back in:")
            lines.append("  cd pocketnet_tui")
            lines.append("  ./install.sh")
            lines.append("  sudo reboot")
            lines.append("")
            lines.append("The installer adds your user to the netdev group and installs a polkit rule")
            lines.append("allowing netdev users to manage NetworkManager from nmcli/PocketNet.")
            lines.append("Temporary workaround: run PocketNet as root for Wi-Fi joining only:")
            lines.append("  sudo pocketnet")
        elif tried_sudo and ("a password is required" in result.output.lower() or "password" in result.output.lower()):
            lines.append("sudo is available, but PocketNet could not prompt for a sudo password inside the TUI.")
            lines.append("Run this once before starting PocketNet, then try Join Wi-Fi again:")
            lines.append("  sudo -v")
            lines.append("  pocketnet")
        lines.append("Check that the SSID/password are correct and that Wi-Fi is unblocked:")
        lines.append("  nmcli radio wifi on")
        lines.append("  rfkill list")
    return lines


def tcpdump_has_capture_permission() -> bool:
    """Return True when tcpdump likely has enough privilege to capture packets."""
    if os.geteuid() == 0:
        return True
    path = shutil.which("tcpdump")
    if not path or not command_exists("getcap"):
        return False
    result = run_cmd(["getcap", path], timeout=3)
    lower = result.output.lower()
    return "cap_net_raw" in lower and "cap_net_admin" in lower


def tcpdump_permission_text() -> list[str]:
    path = shutil.which("tcpdump") or "$(command -v tcpdump)"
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



def bluetooth_status_lines() -> list[str]:
    """Return Bluetooth adapter status using bluetoothctl/rfkill when available."""
    lines = [f"Bluetooth scan at {now_stamp()}"]
    if command_exists("rfkill"):
        lines += section("rfkill")
        result = run_cmd(["rfkill", "list", "bluetooth"], timeout=5)
        lines.extend(result.output.splitlines() or [f"No rfkill Bluetooth output. rc={result.returncode}"])
    if command_exists("bluetoothctl"):
        lines += section("Bluetooth controllers")
        result = run_cmd(["bluetoothctl", "list"], timeout=5)
        lines.extend(result.output.splitlines() or [f"No controllers listed. rc={result.returncode}"])
        lines += section("Bluetooth show")
        result = run_cmd(["bluetoothctl", "show"], timeout=5)
        lines.extend(result.output.splitlines() or [f"No bluetoothctl show output. rc={result.returncode}"])
    return lines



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


ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def clean_terminal_line(line: str) -> str:
    """Remove terminal control sequences from interactive tool output."""
    line = ANSI_ESCAPE_RE.sub("", line)
    line = line.replace("\r", "")
    line = CONTROL_CHAR_RE.sub("", line)
    return line.strip()


def is_useful_bluetooth_line(line: str) -> bool:
    """Keep the Bluetooth list readable by hiding prompts/echoes/noisy setup lines."""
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
    return lines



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
    return [
        "power on",
        "agent on",
        "default-agent",
        "discoverable off",
        "pairable off",
        "scan on",
    ]
def speedtest_cli_test() -> list[str]:
    """Run an internet bandwidth test with speedtest-cli when installed."""
    lines = [f"Speedtest-cli test at {now_stamp()}"]
    lines.append("This test uses an external speedtest server and may use significant data.")

    if command_exists("speedtest-cli"):
        cmd = ["speedtest-cli", "--simple"]
        lines += section("speedtest-cli --simple")
        lines.append(" ".join(cmd))
        result = run_cmd(cmd, timeout=120)
        output = result.output.splitlines()
        lines.extend(output or [f"No output. rc={result.returncode}"])
        if result.returncode != 0:
            lines.append("")
            lines.append("Tip: install or update with:")
            lines.append("  sudo apt install speedtest-cli")
        return lines

    if command_exists("speedtest"):
        # Some systems have Ookla's speedtest command instead of speedtest-cli.
        cmd = ["speedtest", "--accept-license", "--accept-gdpr"]
        lines += section("speedtest fallback")
        lines.append("speedtest-cli was not found, but speedtest exists; running speedtest instead.")
        lines.append(" ".join(cmd))
        result = run_cmd(cmd, timeout=120)
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
        return lines

    lines += section("Missing tool")
    lines.append("speedtest-cli is not installed.")
    lines.append("Install it on Raspberry Pi OS with:")
    lines.append("  sudo apt update")
    lines.append("  sudo apt install speedtest-cli")
    lines.append("")
    lines.append("Then reopen PocketNet and choose Speedtest.")
    return lines


def netbird_status_is_connected(output: str) -> bool:
    lower = output.lower()
    if any(word in lower for word in ("connected", "up", "running")) and not any(word in lower for word in ("disconnected", "down", "stopped")):
        return True
    # Newer NetBird status output often has management/signal/relay lines. Treat
    # explicit connected states as active while avoiding false positives above.
    return "signal: connected" in lower or "management: connected" in lower


def netbird_control(action: str = "status") -> list[str]:
    """Show or change NetBird connection state using the netbird CLI."""
    action = (action or "status").strip().lower()
    aliases = {
        "on": "up",
        "enable": "up",
        "start": "up",
        "connect": "up",
        "off": "down",
        "disable": "down",
        "stop": "down",
        "disconnect": "down",
        "toggle": "toggle",
        "status": "status",
        "state": "status",
    }
    action = aliases.get(action, action)
    lines = [f"NetBird at {now_stamp()}", f"Requested action: {action}"]

    if not command_exists("netbird"):
        lines += section("Missing tool")
        lines.append("NetBird CLI was not found on this system.")
        lines.append("Install and set up NetBird first, then reopen PocketNet.")
        lines.append("PocketNet does not install NetBird automatically because it requires your NetBird setup/login.")
        return lines

    lines += section("Current status")
    status = run_cmd(["netbird", "status"], timeout=12)
    status_lines = status.output.splitlines()
    lines.extend(status_lines or [f"No output. rc={status.returncode}"])

    if action == "status":
        return lines

    if action == "toggle":
        action = "down" if netbird_status_is_connected(status.output) else "up"
        lines.append("")
        lines.append(f"Toggle selected: running netbird {action}")

    if action not in {"up", "down"}:
        lines += section("Unknown action")
        lines.append("Use one of: status, up, down, toggle")
        return lines

    cmd = ["netbird", action]
    lines += section(f"netbird {action}")
    lines.append(" ".join(cmd))
    result = run_cmd(cmd, timeout=45)

    # Some installations require elevated privileges to control the daemon.
    lower = result.output.lower()
    if result.returncode != 0 and command_exists("sudo") and os.geteuid() != 0 and any(word in lower for word in ("permission", "denied", "not authorized", "operation not permitted")):
        lines.append("NetBird denied this user. Retrying once with sudo -n...")
        sudo_cmd = ["sudo", "-n"] + cmd
        lines.append(" ".join(sudo_cmd))
        result = run_cmd(sudo_cmd, timeout=45)

    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    lines += section("Status after action")
    after = run_cmd(["netbird", "status"], timeout=12)
    lines.extend(after.output.splitlines() or [f"No output. rc={after.returncode}"])
    return lines


def installed_tools() -> list[str]:
    tools = ["ip", "ping", "traceroute", "tracepath", "wavemon", "iw", "nmcli", "speedtest-cli", "speedtest", "netbird", "tcpdump", "bluetoothctl", "btmgmt", "hciconfig", "getcap", "setcap", "getent", "resolvectl", "ss", "arp", "dig"]
    lines = [f"Tool check at {now_stamp()}"]
    for tool in tools:
        found = shutil.which(tool)
        lines.append(f"{tool:12s} {'OK' if found else 'missing'} {found or ''}")
    lines += [
        "",
        "Useful optional packages on Raspberry Pi OS:",
        "  sudo apt update",
        "  sudo apt install traceroute iputils-tracepath wavemon iw dnsutils net-tools network-manager speedtest-cli tcpdump bluez bluetooth libcap2-bin",
    ]
    return lines


def help_text() -> list[str]:
    return [
        f"{APP_NAME} {VERSION}",
        "",
        "Keys:",
        "  Up/Down or k/j  Move menu",
        "  Enter           Run selected test",
        "  SSID list+Enter Pick a network and join",
        "  Tab             Cycle menu category",
        "  1-8             Quick shortcuts for common diagnostics",
        "  v               Toggle output density summary/normal/verbose",
        "  x               Stop live/continuous tests",
        "  r               Re-run selected test with previous values",
        "  t               Set default target",
        "  s               Save visible result to ~/pocketnet_logs",
        "  PgUp/PgDn       Scroll output",
        "  Home/End        Jump output",
        "  q               Quit",
        "",
        "Tests are intended for networks and systems you own or are authorized to test.",
        "The LAN sweep is limited to /24 or smaller and TCP checks are capped per run.",
        "SSID list opens a picker so you can select a network and join with nmcli.",
        "Continuous ping runs until you press x, then returns to PocketNet.",
        "NetBird can show status or run netbird up/down/toggle when installed.",
        "mDNS traffic watches UDP 5353 multicast packets until you press x.",
        "Bluetooth scan uses BlueZ/bluetoothctl for a live text scanner; press x to stop.",
        "Bluetooth list uses the same clean BlueZ scanner and is saveable.",
    ]


class PocketNetApp:
    def __init__(self, stdscr):
        self.stdscr = stdscr
        self.selected = 0
        self.scroll = 0
        self.output_lines = help_text()
        self.status = "Ready"
        self.busy = False
        self.lock = threading.Lock()
        self.task_thread: threading.Thread | None = None
        self.current_proc: subprocess.Popen | None = None
        self.stop_event = threading.Event()
        self.target = "1.1.1.1"
        self.dns_host = "raspberrypi.com"
        self.dns_server = ""
        self.ports = DEFAULT_PORTS
        self.url = DEFAULT_HTTP_URL
        self.config = load_config()
        self.output_density = str(self.config.get("output_density", "normal"))
        self.menu_category = str(self.config.get("menu_category", "All"))
        self.compact_setting = self.config.get("compact_mode", "auto")
        self.cidr = detect_default_cidr()
        self.title = "Dashboard"
        self.output_lines = initial_dashboard_lines(self.target, self.output_density)
        self.spinner_index = 0
        self.menu: list[tuple[str, Callable[[bool], None]]] = [
            ("Bluetooth list", self.action_bluetooth_scan),
            ("Bluetooth scan", self.action_bluetooth_scan),
            ("Continuous ping", self.action_continuous_ping),
            ("Dashboard", self.action_dashboard),
            ("DNS lookup", self.action_dns),
            ("Help", self.action_help),
            ("HTTP check", self.action_http),
            ("Join Wi-Fi", self.action_join_wifi),
            ("LAN sweep", self.action_lan),
            ("mDNS traffic", self.action_mdns_traffic),
            ("NetBird", self.action_netbird),
            ("Ping", self.action_ping),
            ("Quick check", self.action_quick_check),
            ("Speedtest", self.action_speedtest),
            ("SSID list", self.action_wifi_scan),
            ("SSID scan", self.action_wavemon_scan),
            ("TCP ports", self.action_tcp),
            ("Tool check", self.action_tools),
            ("Trace route", self.action_trace),
            ("Wi-Fi/link", self.action_wifi),
        ]

    def run(self) -> None:
        curses.curs_set(0)
        curses.noecho()
        curses.cbreak()
        self.stdscr.keypad(True)
        self.stdscr.nodelay(True)
        self.stdscr.timeout(100)
        self.init_colors()

        while True:
            self.draw()
            key = self.stdscr.getch()
            if key == -1:
                continue
            if key in (ord("q"), ord("Q")):
                self.stop_running_process()
                return
            if key in (ord("x"), ord("X")):
                self.stop_running_process()
            elif key in (curses.KEY_UP, ord("k"), ord("K")):
                self.move_selection(-1)
            elif key in (curses.KEY_DOWN, ord("j"), ord("J")):
                self.move_selection(1)
            elif key in (9,):
                self.cycle_menu_category(1)
            elif key in (ord("v"), ord("V")):
                self.cycle_output_density()
            elif ord("1") <= key <= ord("8"):
                selected = self.select_quick_shortcut(chr(key))
                if selected:
                    self.status = f"Shortcut: {selected}"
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
            elif key in (ord("t"), ord("T")):
                value = self.prompt("Default target", self.target)
                if value:
                    self.target = value
                    self.status = f"Default target set to {value}"
            elif key in (ord("r"), ord("R")):
                self.run_selected(prompt=False)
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
            curses.init_pair(CP_HEADER, curses.COLOR_CYAN, -1)
            curses.init_pair(CP_MENU_TITLE, curses.COLOR_MAGENTA, -1)
            curses.init_pair(CP_MENU_ITEM, curses.COLOR_WHITE, -1)
            curses.init_pair(CP_MENU_SELECTED, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(CP_PANEL_TITLE, curses.COLOR_YELLOW, -1)
            curses.init_pair(CP_OK, curses.COLOR_GREEN, -1)
            curses.init_pair(CP_WARN, curses.COLOR_YELLOW, -1)
            curses.init_pair(CP_ERROR, curses.COLOR_RED, -1)
            curses.init_pair(CP_INFO, curses.COLOR_CYAN, -1)
            curses.init_pair(CP_DIM, curses.COLOR_BLUE, -1)
            curses.init_pair(CP_BORDER, curses.COLOR_BLUE, -1)
            curses.init_pair(CP_STATUS, curses.COLOR_WHITE, curses.COLOR_BLUE)
            curses.init_pair(CP_PROMPT, curses.COLOR_BLACK, curses.COLOR_WHITE)
        except curses.error:
            self.has_colors = False

    def color(self, pair_id: int, extra: int = curses.A_NORMAL) -> int:
        if getattr(self, "has_colors", False):
            return curses.color_pair(pair_id) | extra
        return extra

    def signal_percent_attr(self, percent: int) -> int:
        """Color-code Wi-Fi signal percentages from the SSID list."""
        if percent >= 70:
            return self.color(CP_OK, curses.A_BOLD)
        if percent >= 40:
            return self.color(CP_WARN, curses.A_BOLD)
        return self.color(CP_ERROR, curses.A_BOLD)

    def line_attr(self, line: str) -> int:
        """Pick colors for output content without requiring ANSI escapes."""
        stripped = line.strip()
        lower = stripped.lower()
        if not stripped:
            return curses.A_NORMAL
        if stripped.startswith("==") and stripped.endswith("=="):
            return self.color(CP_PANEL_TITLE, curses.A_BOLD)
        if re.search(r"(^|\s)(\d{1,3})%(?=\s+ch\s)", line):
            # SSID-list rows get the percentage itself highlighted by draw_output_line().
            # Keep the rest of the row readable and neutral.
            return curses.A_NORMAL
        if stripped.startswith(("+", "✓")) or " ok " in f" {lower} " or lower.endswith(" ok"):
            return self.color(CP_OK, curses.A_BOLD)
        if stripped.startswith("✗") or any(word in lower for word in ("failed", "fail", "error", "timeout", "timed out", "unreachable", "missing", "not installed", "denied", "cap_net_admin")):
            return self.color(CP_ERROR, curses.A_BOLD)
        if stripped.startswith("!") or any(word in lower for word in ("warn", "caution", "significant data", "hidden", "unknown", "no default", "not found")):
            return self.color(CP_WARN)
        if stripped.startswith(("$", "sudo ", "ip ", "ping ", "trace", "speedtest", "nmcli ", "netbird ", "rfkill", "dig ")):
            return self.color(CP_INFO)
        if ":" in stripped[:24] or stripped.startswith(("Time", "Host", "Uptime", "Started")):
            return self.color(CP_INFO)
        return curses.A_NORMAL

    def draw_output_line(self, y: int, x: int, text: str, width: int) -> None:
        """Draw a result line, with special inline coloring for SSID signal percentages."""
        base_attr = self.line_attr(text)
        self.safe_addstr(y, x, text[:width], base_attr)

        match = re.search(r"(^|\s)(\d{1,3})%(?=\s+ch\s)", text)
        if not match:
            return
        try:
            pct = max(0, min(100, int(match.group(2))))
        except ValueError:
            return

        start = match.start(2)
        token = match.group(2) + "%"
        if start >= width:
            return
        self.safe_addstr(y, x + start, token[: max(0, width - start)], self.signal_percent_attr(pct))

    def menu_label(self, label: str, compact: bool = False) -> str:
        return COMPACT_LABELS.get(label, label) if compact else label

    def visible_menu_indices(self, category: str | None = None) -> list[int]:
        category = category or self.menu_category
        if category not in MENU_CATEGORIES or category == "All":
            return list(range(len(self.menu)))
        labels = set(MENU_CATEGORIES[category])
        return [idx for idx, (label, _action) in enumerate(self.menu) if label in labels]

    def selected_label(self) -> str:
        return self.menu[self.selected][0]

    def move_selection(self, delta: int) -> None:
        visible = self.visible_menu_indices()
        if not visible:
            return
        if self.selected not in visible:
            self.selected = visible[0]
            return
        pos = visible.index(self.selected)
        self.selected = visible[(pos + delta) % len(visible)]

    def select_quick_shortcut(self, key: str) -> str | None:
        label = QUICK_SHORTCUTS.get(key)
        if not label:
            return None
        for idx, (menu_label, _action) in enumerate(self.menu):
            if menu_label == label:
                self.selected = idx
                if idx not in self.visible_menu_indices():
                    self.menu_category = "All"
                return label
        return None

    def cycle_output_density(self) -> str:
        idx = DENSITY_LEVELS.index(self.output_density) if self.output_density in DENSITY_LEVELS else 1
        self.output_density = DENSITY_LEVELS[(idx + 1) % len(DENSITY_LEVELS)]
        self.status = f"Density: {self.output_density}"
        return self.output_density

    def cycle_menu_category(self, delta: int = 1) -> str:
        idx = CATEGORY_ORDER.index(self.menu_category) if self.menu_category in CATEGORY_ORDER else 0
        self.menu_category = CATEGORY_ORDER[(idx + delta) % len(CATEGORY_ORDER)]
        visible = self.visible_menu_indices(self.menu_category)
        if visible and self.selected not in visible:
            self.selected = visible[0]
        self.status = f"Category: {self.menu_category}"
        return self.menu_category

    def display_lines(self, lines: list[str]) -> list[str]:
        if self.output_density == "verbose":
            return lines
        if self.output_density == "summary":
            summary: list[str] = []
            for line in lines:
                if line.startswith("== Details =="):
                    break
                if line.strip():
                    summary.append(line)
            return summary or lines[:3]
        max_normal = 80
        return lines if len(lines) <= max_normal else lines[:max_normal] + ["... press v for verbose details ..."]

    def run_selected(self, prompt: bool) -> None:
        _, action = self.menu[self.selected]
        action(prompt)

    def start_task(self, title: str, func: Callable[[], list[str]]) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        self.busy = True
        self.title = title
        self.status = f"Running {title}"
        self.scroll = 0
        with self.lock:
            self.output_lines = [f"{title}", f"Started: {now_stamp()}", "", "Working..."]

        def worker() -> None:
            try:
                result = summarize_result_lines(title, func())
            except Exception:
                result = summarize_result_lines(title, ["Internal error:", traceback.format_exc()])
            with self.lock:
                self.output_lines = result
                self.busy = False
                self.status = f"Done: {title}"
                self.scroll = 0

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def stop_running_process(self) -> None:
        """Stop an active long-running subprocess, currently used by Continuous ping."""
        self.stop_event.set()
        proc = self.current_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
                self.status = "Stopping..."
            except OSError as exc:
                self.status = f"Stop failed: {exc}"
        elif self.busy:
            self.status = "Current task cannot be stopped"

    def action_continuous_ping(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("Continuous ping target", self.target)
            if value:
                self.target = value
        self.start_continuous_ping(self.target)

    def start_continuous_ping(self, target: str) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not command_exists("ping"):
            with self.lock:
                self.title = "Continuous ping"
                self.output_lines = ["Continuous ping", f"Started: {now_stamp()}", "", "ping command not found."]
                self.status = "Missing ping"
                self.scroll = 0
            return

        self.busy = True
        self.title = "Continuous ping"
        self.status = "Continuous ping running; press x to stop"
        self.scroll = 0
        self.stop_event.clear()
        cmd = ["ping", "-n", target]
        with self.lock:
            self.output_lines = [
                f"Continuous ping at {now_stamp()}",
                f"Target: {target}",
                "Stop: press x",
                "",
                "== Command ==",
                " ".join(cmd),
                "",
                "== Live output ==",
            ]

        def worker() -> None:
            proc = None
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
                for line in proc.stdout:
                    clean = line.rstrip()
                    with self.lock:
                        self.output_lines.append(clean)
                        if len(self.output_lines) > 450:
                            header = self.output_lines[:8]
                            tail = self.output_lines[-380:]
                            self.output_lines = header + ["... older ping output trimmed ..."] + tail
                    if self.stop_event.is_set():
                        break
                if self.stop_event.is_set() and proc.poll() is None:
                    proc.terminate()
                try:
                    rc = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    rc = proc.wait(timeout=3)
                with self.lock:
                    self.output_lines += ["", "== Stopped ==", f"Ended: {now_stamp()}", f"Return code: {rc}"]
                    self.status = "Continuous ping stopped"
            except FileNotFoundError:
                with self.lock:
                    self.output_lines.append("ping command not found.")
                    self.status = "Missing ping"
            except Exception:
                with self.lock:
                    self.output_lines += ["", "Internal error:", traceback.format_exc()]
                    self.status = "Continuous ping error"
            finally:
                self.current_proc = None
                self.stop_event.clear()
                self.busy = False

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()



    def action_bluetooth_scan(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        display_title = "Bluetooth scan"
        try:
            selected_title = self.menu[self.selected][0]
            if selected_title.startswith("Bluetooth"):
                display_title = selected_title
        except Exception:
            pass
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
        self.busy = True
        self.title = display_title
        self.status = f"{display_title} running; press x to stop"
        self.scroll = 0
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
            proc = None
            try:
                if command_exists("rfkill"):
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
                    try:
                        proc.stdin.write(bt_cmd + "\n")
                        proc.stdin.flush()
                        time.sleep(0.15)
                    except BrokenPipeError:
                        break

                seen: set[str] = set()
                started = time.monotonic()
                next_wait_note = started + 8
                rc = 0

                while True:
                    if self.stop_event.is_set():
                        break
                    if duration > 0 and time.monotonic() - started >= duration:
                        break
                    if proc.poll() is not None:
                        rc = proc.returncode or 0
                        break

                    ready, _, _ = select.select([proc.stdout], [], [], 0.25)
                    if ready:
                        line = proc.stdout.readline()
                        if not line:
                            continue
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

                if proc.poll() is None:
                    try:
                        proc.stdin.write("scan off\nquit\n")
                        proc.stdin.flush()
                    except Exception:
                        pass
                    try:
                        rc = proc.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        proc.terminate()
                        try:
                            rc = proc.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            rc = proc.wait(timeout=3)

                with self.lock:
                    self.output_lines += ["", "== Stopped ==", f"Ended: {now_stamp()}", f"Devices seen: {len(seen)}", f"Return code: {rc}"]
                    if len(seen) == 0:
                        self.output_lines += [
                            "",
                            "== No devices seen ==",
                            "The scan command ran, but BlueZ did not report any devices.",
                            "Put a phone/headphones/sensor in pairing or discoverable mode and scan again.",
                            "For phones, keep the Bluetooth settings page open during the scan.",
                        ]
                    if rc != 0:
                        self.output_lines += ["", "== Bluetooth status =="] + bluetooth_setup_hint_text()[1:]
                    self.status = f"{display_title} stopped"
            except FileNotFoundError:
                with self.lock:
                    self.output_lines = bluetooth_missing_text(display_title)
                    self.status = "Missing bluetoothctl"
            except PermissionError:
                with self.lock:
                    self.output_lines = bluetooth_setup_hint_text()
                    self.status = "Bluetooth permission/setup issue"
            except Exception:
                with self.lock:
                    self.output_lines += ["", "Internal error:", traceback.format_exc()]
                    self.status = f"{display_title} error"
            finally:
                self.current_proc = None
                self.stop_event.clear()
                self.busy = False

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
        self.busy = True
        self.title = "mDNS traffic"
        self.status = "mDNS capture running; press x to stop"
        self.scroll = 0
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
                "== Live output ==",
            ]

        def worker() -> None:
            proc = None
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
                for line in proc.stdout:
                    clean = line.rstrip()
                    with self.lock:
                        self.output_lines.append(clean)
                        if len(self.output_lines) > 550:
                            header = self.output_lines[:9]
                            tail = self.output_lines[-460:]
                            self.output_lines = header + ["... older mDNS output trimmed ..."] + tail
                    if self.stop_event.is_set():
                        break
                if self.stop_event.is_set() and proc.poll() is None:
                    proc.terminate()
                try:
                    rc = proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    rc = proc.wait(timeout=3)
                with self.lock:
                    self.output_lines += ["", "== Stopped ==", f"Ended: {now_stamp()}", f"Return code: {rc}"]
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
                self.current_proc = None
                self.stop_event.clear()
                self.busy = False

        self.task_thread = threading.Thread(target=worker, daemon=True)
        self.task_thread.start()

    def action_quick_check(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("Target", self.target)
            if value:
                self.target = value
        self.start_task("Quick check", lambda: quick_check(self.target))

    def action_dashboard(self, prompt: bool) -> None:
        if not prompt:
            with self.lock:
                self.title = "Dashboard"
                self.output_lines = initial_dashboard_lines(self.target, self.output_density)
                self.status = "Ready"
                self.scroll = 0
            return
        self.start_task("Dashboard", collect_dashboard)

    def action_ping(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("Ping target", self.target)
            if value:
                self.target = value
        self.start_task("Ping", lambda: ping_test(self.target))

    def action_dns(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("DNS hostname", self.dns_host)
            if value:
                self.dns_host = value
            server = self.prompt("DNS server blank=system", self.dns_server or "system")
            if server is not None:
                self.dns_server = normalize_dns_server(server)
        title = "DNS lookup" if not self.dns_server else f"DNS lookup @{self.dns_server}"
        self.start_task(title, lambda: dns_lookup(self.dns_host, self.dns_server))

    def action_trace(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("Trace target", self.target)
            if value:
                self.target = value
        self.start_task("Trace route", lambda: trace_route(self.target))

    def action_tcp(self, prompt: bool) -> None:
        if prompt:
            host = self.prompt("TCP host", self.target)
            if host:
                self.target = host
            ports = self.prompt("Ports", self.ports)
            if ports:
                self.ports = ports
        self.start_task("TCP ports", lambda: tcp_port_check(self.target, self.ports))

    def action_http(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("HTTP URL", self.url)
            if value:
                self.url = value
        self.start_task("HTTP check", lambda: http_check(self.url))

    def action_lan(self, prompt: bool) -> None:
        if prompt:
            value = self.prompt("IPv4 CIDR /24 or smaller", self.cidr)
            if value:
                self.cidr = value
        self.start_task("LAN sweep", lambda: lan_sweep(self.cidr))

    def action_wifi(self, prompt: bool) -> None:
        self.start_task("Wi-Fi/link", wifi_status)

    def action_wavemon_scan(self, prompt: bool) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not command_exists("wavemon"):
            with self.lock:
                self.title = "SSID scan"
                self.output_lines = wavemon_missing_text()
                self.status = "Missing wavemon"
                self.scroll = 0
            return

        ifaces = wireless_interfaces()
        iface = ifaces[0] if ifaces else "wlan0"
        if prompt:
            value = self.prompt("Wireless interface", iface)
            if value:
                iface = value

        self.title = "SSID scan"
        self.status = "Launching wavemon; press q in wavemon to return"
        with self.lock:
            self.output_lines = [
                f"Wavemon SSID scanner at {now_stamp()}",
                "",
                "Launching wavemon in scan-window mode.",
                "Inside wavemon: press s or F3 for Scan, h to hide/show hidden ESSIDs,",
                "2/5/b to filter bands, and q or F10 to return to PocketNet.",
                "",
                f"Command: wavemon -i {iface}",
                "If wavemon lacks CAP_NET_ADMIN, PocketNet will try sudo automatically.",
            ]
            self.scroll = 0
        self.draw()
        self.stdscr.refresh()
        time.sleep(0.6)

        tmpdir = None
        rc_text = "\n".join([
            f"interface = {iface}",
            "startup_screen = scan window",
            "scan_hidden_essids = on",
            "scan_filter_band = both",
            "sort_order = signal",
            "sort_ascending = off",
            "info_updates = 3",
            "stat_updates = 500",
            "transparent_bg = on",
            "",
        ])
        try:
            tmpdir = tempfile.TemporaryDirectory(prefix="pocketnet_wavemon_")
            home = Path(tmpdir.name)
            (home / ".config" / "wavemon").mkdir(parents=True, exist_ok=True)
            (home / ".wavemonrc").write_text(rc_text, encoding="utf-8")
            (home / ".config" / "wavemon" / "wavemonrc").write_text(rc_text, encoding="utf-8")
            env = os.environ.copy()
            env["HOME"] = str(home)
            env["XDG_CONFIG_HOME"] = str(home / ".config")

            cmd = ["wavemon", "-i", iface]
            if not wavemon_has_net_admin():
                if command_exists("sudo"):
                    cmd = ["sudo", "-E", "wavemon", "-i", iface]
                else:
                    with self.lock:
                        self.output_lines = wavemon_permission_text()
                        self.status = "wavemon needs CAP_NET_ADMIN"
                        self.scroll = 0
                    return

            curses.def_prog_mode()
            curses.endwin()
            subprocess.run(cmd, env=env, check=False)
        except Exception as exc:
            with self.lock:
                self.output_lines = ["Failed to launch wavemon:", str(exc)]
                self.status = "wavemon launch failed"
                self.scroll = 0
            return
        finally:
            try:
                curses.reset_prog_mode()
                curses.curs_set(0)
                curses.noecho()
                curses.cbreak()
                self.stdscr.keypad(True)
                self.stdscr.nodelay(True)
                self.stdscr.timeout(100)
                self.stdscr.clear()
            except curses.error:
                pass
            if tmpdir is not None:
                tmpdir.cleanup()

        with self.lock:
            self.output_lines = [
                f"Returned from wavemon at {now_stamp()}",
                "",
                "SSID scan used wavemon's interactive scan window.",
                "Run SSID scan again to reopen wavemon, or use SSID list for a saveable text snapshot.",
            ]
            self.status = "Returned from wavemon"
            self.scroll = 0

    def draw_ssid_picker(self, networks: list[dict[str, str | int | bool]], selected: int, scan_lines: list[str]) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        top = f" {APP_NAME} {VERSION} | SSID picker | Enter join | r rescan | q back "
        self.safe_addstr(0, 0, top.ljust(w - 1)[: w - 1], self.color(CP_HEADER, curses.A_BOLD | curses.A_REVERSE))
        self.safe_addstr(1, 1, "Select a network to join", self.color(CP_PANEL_TITLE, curses.A_BOLD))

        if not networks:
            self.safe_addstr(3, 2, "No selectable SSIDs were found.", self.color(CP_WARN, curses.A_BOLD))
            self.safe_addstr(5, 2, "Press r to rescan or q to return.", self.color(CP_INFO))
        else:
            header = "   sig  ch/freq  security      SSID"
            self.safe_addstr(3, 1, header[: w - 2], self.color(CP_INFO, curses.A_BOLD))
            max_rows = max(1, h - 7)
            start = 0
            if selected >= max_rows:
                start = selected - max_rows + 1
            for screen_idx, ap in enumerate(networks[start : start + max_rows]):
                idx = start + screen_idx
                y = 4 + screen_idx
                pct = int(ap.get("signal_percent", -1))
                pct_text = " ?%" if pct < 0 else f"{pct:3d}%"
                chan = str(ap.get("channel") or ap.get("frequency") or "?")
                sec = str(ap.get("security") or "open")[:12]
                ssid = str(ap.get("ssid") or "<hidden>")
                prefix = ">" if idx == selected else " "
                row = f"{prefix} {pct_text}  {chan:<7}  {sec:<12}  {ssid}"
                attr = self.color(CP_MENU_SELECTED, curses.A_BOLD) if idx == selected else curses.A_NORMAL
                self.safe_addstr(y, 1, row.ljust(w - 2)[: w - 2], attr)
                # Re-color the signal token unless this row is selected with reverse-video.
                if idx != selected and pct >= 0:
                    self.safe_addstr(y, 3, pct_text, self.signal_percent_attr(pct))

        self.safe_addstr(h - 2, 0, ("-" * (w - 1))[: w - 1], self.color(CP_BORDER))
        detail = ""
        if networks:
            ap = networks[selected]
            detail = f" BSSID={ap.get('bssid', '')} iface={ap.get('iface', '')} source={ap.get('source', '')} "
        bottom = (" Enter join | Up/Down move | r rescan | q back " + detail).ljust(w - 1)
        self.safe_addstr(h - 1, 0, bottom[: w - 1], self.color(CP_STATUS, curses.A_BOLD))
        self.stdscr.refresh()

    def choose_ssid_and_join(self) -> None:
        if self.busy:
            self.status = "A test is already running"
            return
        if not command_exists("nmcli"):
            with self.lock:
                self.title = "SSID list"
                self.output_lines = wifi_join_network("__pocketnet_nmcli_check__", "")
                self.status = "Missing nmcli"
                self.scroll = 0
            return

        selected = 0
        scan_lines: list[str] = []
        networks: list[dict[str, str | int | bool]] = []
        while True:
            with self.lock:
                self.title = "SSID list"
                self.output_lines = [f"SSID list at {now_stamp()}", "", "Scanning for nearby Wi-Fi networks..."]
                self.status = "Scanning SSIDs"
                self.scroll = 0
            self.draw()
            scan_lines, networks = scan_wifi_networks()
            # Hidden SSIDs cannot be joined reliably from a picker; the manual Join Wi-Fi
            # screen can still be used when the exact hidden SSID is known.
            selectable = [ap for ap in networks if str(ap.get("ssid", "")).strip() and str(ap.get("ssid")) != "<hidden>"]
            networks = selectable
            if selected >= len(networks):
                selected = max(0, len(networks) - 1)

            while True:
                self.draw_ssid_picker(networks, selected, scan_lines)
                key = self.stdscr.getch()
                if key == -1:
                    time.sleep(0.05)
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
                if key in (curses.KEY_UP, ord("k"), ord("K")) and networks:
                    selected = (selected - 1) % len(networks)
                elif key in (curses.KEY_DOWN, ord("j"), ord("J")) and networks:
                    selected = (selected + 1) % len(networks)
                elif key in (curses.KEY_ENTER, 10, 13) and networks:
                    ap = networks[selected]
                    suggested_iface = str(ap.get("iface") or "")
                    ifaces = wireless_interfaces()
                    default_iface = suggested_iface or (ifaces[0] if ifaces else "")
                    iface = self.prompt("Wireless interface blank=auto", default_iface) or default_iface
                    ssid = str(ap.get("ssid", "")).strip()
                    password = self.prompt_secret(f"Password for {ssid} blank=open")
                    if password is None:
                        self.status = "Join Wi-Fi cancelled"
                        return
                    self.start_task("Join Wi-Fi", lambda ssid=ssid, password=password, iface=iface: wifi_join_network(ssid, password, iface))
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
                self.title = "Join Wi-Fi"
                self.output_lines = [
                    f"Join Wi-Fi at {now_stamp()}",
                    "",
                    "Press Enter on Join Wi-Fi to enter an SSID and password.",
                    "PocketNet uses nmcli/NetworkManager for joining networks.",
                    "Use SSID list first if you want to copy the exact network name.",
                ]
                self.status = "Press Enter to join Wi-Fi"
                self.scroll = 0
            return

        if not command_exists("nmcli"):
            with self.lock:
                self.title = "Join Wi-Fi"
                self.output_lines = wifi_join_network("__pocketnet_nmcli_check__", "")
                self.status = "Missing nmcli"
                self.scroll = 0
            return

        ifaces = wireless_interfaces()
        default_iface = ifaces[0] if ifaces else ""
        iface = self.prompt("Wireless interface blank=auto", default_iface) or default_iface
        ssid = self.prompt("SSID", "")
        if ssid is None or not ssid.strip():
            self.status = "Join Wi-Fi cancelled: no SSID"
            return
        password = self.prompt_secret("Password blank=open")
        if password is None:
            self.status = "Join Wi-Fi cancelled"
            return
        self.start_task("Join Wi-Fi", lambda: wifi_join_network(ssid, password, iface))

    def action_netbird(self, prompt: bool) -> None:
        action = "status"
        if prompt:
            value = self.prompt("NetBird action status/up/down/toggle", "toggle")
            if value is None:
                self.status = "NetBird cancelled"
                return
            action = value or "toggle"
        self.start_task("NetBird", lambda action=action: netbird_control(action))

    def action_speedtest(self, prompt: bool) -> None:
        self.start_task("Speedtest", speedtest_cli_test)

    def action_tools(self, prompt: bool) -> None:
        self.start_task("Tool check", installed_tools)

    def action_help(self, prompt: bool) -> None:
        with self.lock:
            self.title = "Help"
            self.output_lines = help_text()
            self.status = "Ready"
            self.scroll = 0

    def prompt(self, label: str, default: str) -> str | None:
        h, w = self.stdscr.getmaxyx()
        if h < 5 or w < 40:
            self.status = "Terminal too small for prompt"
            return None
        curses.echo()
        curses.curs_set(1)
        self.stdscr.nodelay(False)
        self.stdscr.timeout(-1)
        prompt_text = f"{label} [{default}]: "
        y = h - 1
        self.safe_addstr(y, 0, " " * (w - 1))
        self.safe_addstr(y, 0, prompt_text[: w - 1], self.color(CP_PROMPT, curses.A_BOLD))
        self.stdscr.refresh()
        try:
            raw = self.stdscr.getstr(y, min(len(prompt_text), w - 2), max(1, w - len(prompt_text) - 2))
            value = raw.decode(errors="replace").strip()
            return value or default
        except curses.error:
            return default
        finally:
            curses.noecho()
            curses.curs_set(0)
            self.stdscr.nodelay(True)
            self.stdscr.timeout(100)


    def prompt_secret(self, label: str) -> str | None:
        h, w = self.stdscr.getmaxyx()
        if h < 5 or w < 40:
            self.status = "Terminal too small for prompt"
            return None
        curses.noecho()
        curses.curs_set(1)
        self.stdscr.nodelay(False)
        self.stdscr.timeout(-1)
        prompt_text = f"{label}: "
        y = h - 1
        self.safe_addstr(y, 0, " " * (w - 1))
        self.safe_addstr(y, 0, prompt_text[: w - 1], self.color(CP_PROMPT, curses.A_BOLD))
        self.stdscr.refresh()
        try:
            raw = self.stdscr.getstr(y, min(len(prompt_text), w - 2), max(1, w - len(prompt_text) - 2))
            return raw.decode(errors="replace")
        except curses.error:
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
        try:
            log_dir = Path.home() / "pocketnet_logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            filename = f"pocketnet_{_dt.datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
            path = log_dir / filename
            path.write_text(
                f"{APP_NAME} {VERSION}\nTitle: {title}\nSaved: {now_stamp()}\n\n" + "\n".join(lines) + "\n",
                encoding="utf-8",
            )
            self.status = f"Saved {path}"
        except OSError as exc:
            self.status = f"Save failed: {exc}"

    def draw(self) -> None:
        self.stdscr.erase()
        h, w = self.stdscr.getmaxyx()
        if h < 18 or w < 58:
            self.safe_addstr(0, 0, f"{APP_NAME}: terminal too small", self.color(CP_ERROR, curses.A_BOLD))
            self.safe_addstr(2, 0, "Use at least 58x18; 80x24 is better.", self.color(CP_WARN))
            self.stdscr.refresh()
            return

        spin = "|/-\\"[self.spinner_index % 4]
        self.spinner_index += 1
        compact = compact_mode_for_size(h, w, self.compact_setting)
        top = build_profile_bar(self.target, self.status, self.output_density, compact, self.busy)
        self.safe_addstr(0, 0, top.ljust(w - 1)[: w - 1], self.color(CP_HEADER, curses.A_BOLD | curses.A_REVERSE))

        visible_indices = self.visible_menu_indices()
        if not visible_indices:
            visible_indices = list(range(len(self.menu)))
        menu_width = 14 if compact else MENU_WIDTH
        menu_rows = max(1, h - 5)
        selected_pos = visible_indices.index(self.selected) if self.selected in visible_indices else 0
        menu_start = menu_scroll_start(len(visible_indices), selected_pos, menu_rows)
        visible_slice = visible_indices[menu_start : menu_start + menu_rows]
        menu_end = min(len(visible_indices), menu_start + menu_rows)
        title = self.menu_category or "All"
        if menu_start > 0 or menu_end < len(visible_indices):
            title = f"{title} {menu_start + 1}-{menu_end}/{len(visible_indices)}"
        self.safe_addstr(1, 1, title[: menu_width - 2], self.color(CP_MENU_TITLE, curses.A_BOLD))
        for screen_idx, idx in enumerate(visible_slice):
            name, _ = self.menu[idx]
            y = 2 + screen_idx
            attr = self.color(CP_MENU_SELECTED, curses.A_BOLD) if idx == self.selected else self.color(CP_MENU_ITEM)
            prefix = ">" if idx == self.selected else " "
            label = self.menu_label(name, compact)
            self.safe_addstr(y, 1, (prefix + label).ljust(menu_width - 2)[: menu_width - 2], attr)

        for y in range(1, h - 2):
            self.safe_addstr(y, menu_width, "|", self.color(CP_BORDER))

        out_x = menu_width + 2
        out_w = max(10, w - out_x - 1)
        out_h = h - 5
        panel_title = self.title if not compact else f"{self.title} [{self.output_density}]"
        self.safe_addstr(1, out_x, panel_title[:out_w], self.color(CP_PANEL_TITLE, curses.A_BOLD))

        with self.lock:
            lines = self.display_lines(list(self.output_lines))

        wrapped = self.wrap_lines(lines, out_w)
        max_scroll = max(0, len(wrapped) - out_h)
        if self.scroll > max_scroll:
            self.scroll = max_scroll
        visible = wrapped[self.scroll : self.scroll + out_h]
        for i, line in enumerate(visible):
            self.draw_output_line(2 + i, out_x, line[:out_w], out_w)

        scroll_info = f" lines {self.scroll + 1}-{min(len(wrapped), self.scroll + out_h)}/{len(wrapped)} " if wrapped else ""
        self.safe_addstr(h - 2, 0, ("-" * (w - 1))[: w - 1], self.color(CP_BORDER))
        bottom = " Enter | Tab cat | 1-8 quick | v density | r repeat | x stop | t target | s save | q quit " + scroll_info
        self.safe_addstr(h - 1, 0, bottom.ljust(w - 1)[: w - 1], self.color(CP_STATUS, curses.A_BOLD))
        self.stdscr.refresh()

    @staticmethod
    def wrap_lines(lines: Iterable[str], width: int) -> list[str]:
        wrapped: list[str] = []
        for line in lines:
            if line == "":
                wrapped.append("")
                continue
            line = line.replace("\t", "    ")
            if is_table_like_line(line):
                wrapped.append(truncate_line(line, width))
                continue
            chunks = textwrap.wrap(
                line,
                width=width,
                break_long_words=True,
                replace_whitespace=False,
                drop_whitespace=False,
            )
            wrapped.extend(chunks or [""])
        return wrapped

    def safe_addstr(self, y: int, x: int, text: str, attr: int = curses.A_NORMAL) -> None:
        h, w = self.stdscr.getmaxyx()
        if y < 0 or y >= h or x < 0 or x >= w:
            return
        try:
            self.stdscr.addnstr(y, x, text, max(0, w - x - 1), attr)
        except curses.error:
            pass


def main() -> None:
    curses.wrapper(lambda stdscr: PocketNetApp(stdscr).run())


if __name__ == "__main__":
    main()
