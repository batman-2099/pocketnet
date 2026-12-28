"""Pure display-line diagnostics for PocketNet."""

from __future__ import annotations

import concurrent.futures
from contextvars import copy_context
import datetime as _dt
import ipaddress
import json
import os
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from .commands import cancellation_requested, command_exists, command_path, run_cmd
from .config import APP_NAME, VERSION
from .safety import ALLOWED_HTTP_SCHEMES, MAX_LAN_SWEEP_HOSTS, MAX_TCP_PORTS
from .results import DiagnosticResult


def now_stamp() -> str:
    return _dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def section(title: str) -> list[str]:
    return ["", f"== {title} =="]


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
        "Shortcuts: 1 Quick  2 Dash  3 Ping  4 DNS  5 Status  6 SSID  7 NetBird  8 Tools",
    ]


def is_probably_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
        return True
    except ValueError:
        return False


def local_hostname() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return "unknown"


def _default_route() -> tuple[str | None, str | None]:
    result = run_cmd(["ip", "route", "show", "default"], timeout=3)
    for line in result.output.splitlines():
        if line.startswith("default "):
            gateway = re.search(r"\bvia\s+(\S+)", line)
            interface = re.search(r"\bdev\s+(\S+)", line)
            return gateway[1] if gateway else None, interface[1] if interface else None
    return None, None


def default_gateway() -> str | None:
    return _default_route()[0]


def default_interface() -> str | None:
    return _default_route()[1]


def _local_ipv4() -> tuple[str, str, str, str]:
    """Collect the local interface and scan default from the same address snapshot."""
    fallback = "192.168.1.0/24"
    if not command_exists("ip"):
        return fallback, "", "", ""
    result = run_cmd(["ip", "-j", "-4", "addr", "show", "scope", "global"], timeout=3)
    try:
        data = json.loads(result.output or "[]")
    except json.JSONDecodeError:
        data = []

    gateway, preferred_iface = _default_route()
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
            # A scan broader than /24 is slow and noisy on a handheld. Use a
            # /24 slice containing this host as the default.
            if interface.network.prefixlen < 24:
                network = ipaddress.IPv4Network(f"{local}/24", strict=False)
            else:
                network = interface.network
            score = 0 if name == preferred_iface else 1
            candidates.append((score, str(network), name, str(interface)))
    if not candidates:
        return fallback, preferred_iface or "", "", gateway or ""
    _, cidr, name, address = min(candidates)
    return cidr, name, address, gateway or ""


def detect_default_cidr() -> str:
    return _local_ipv4()[0]


def local_dashboard() -> tuple[str, list[str]]:
    cidr, iface, address, gateway = _local_ipv4()
    try:
        entries = Path("/etc/resolv.conf").read_text(errors="replace").splitlines()
    except OSError:
        entries = []
    dns = ""
    for entry in entries:
        fields = entry.split()
        if len(fields) >= 2 and fields[0] == "nameserver":
            dns = fields[1]
            break
    return cidr, [
        "✓ PocketNet ready",
        f"Host        {local_hostname()}",
        f"Interface   {iface or 'Unknown'}",
        f"IPv4        {address or 'Unknown'}",
        f"Gateway     {gateway or 'Unknown'}",
        f"Resolver    {dns or 'Unknown'}",
    ]


def parse_ports(text: str, max_ports: int = MAX_TCP_PORTS) -> list[int]:
    ports: set[int] = set()
    for match in re.finditer(r"[^\s,]+", text):
        chunk = match[0]
        if "-" in chunk:
            left, right = chunk.split("-", 1)
            try:
                start = int(left)
                end = int(right)
            except ValueError as exc:
                raise ValueError(f"Invalid port list entry: {chunk!r}. Use numbers or ranges like 22,80,443 or 1-64.") from exc
            if start > end:
                start, end = end, start
            if not (1 <= start <= 65535 and 1 <= end <= 65535):
                raise ValueError(f"Invalid port range: {chunk!r}. Ports must be from 1 through 65535.")
            range_size = end - start + 1
            if range_size > max_ports:
                raise ValueError(f"Too many ports ({range_size}). Limit is {max_ports} per run.")
            ports.update(range(start, end + 1))
        else:
            try:
                port = int(chunk)
            except ValueError as exc:
                raise ValueError(f"Invalid port list entry: {chunk!r}. Use numbers or ranges like 22,80,443 or 1-64.") from exc
            if not 1 <= port <= 65535:
                raise ValueError(f"Invalid port list entry: {chunk!r}. Ports must be from 1 through 65535.")
            ports.add(port)
        if len(ports) > max_ports:
            raise ValueError(f"Too many ports ({len(ports)}). Limit is {max_ports} per run.")
    if not ports:
        raise ValueError("No valid ports supplied. Use ports from 1 through 65535.")
    return sorted(ports)


def ping_once(host: str, timeout_sec: int = 1) -> bool:
    cmd = ["ping", "-c", "1", "-W", str(timeout_sec), "-n", host]
    result = run_cmd(cmd, timeout=timeout_sec + 2)
    return result.returncode == 0


def collect_dashboard() -> list[str]:
    lines = [
        f"{APP_NAME} {VERSION}",
        f"Time: {now_stamp()}",
        f"Host: {local_hostname()}",
    ]
    incomplete = False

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
        incomplete |= result.returncode != 0 or not result.output
        lines.extend(result.output.splitlines() or ["No interface data returned."])
    else:
        incomplete = True
        lines.append("ip command not found.")

    lines += section("Default Route")
    if command_exists("ip"):
        result = run_cmd(["ip", "route", "show", "default"], timeout=3)
        incomplete |= result.returncode != 0 or not result.output
        lines.extend(result.output.splitlines() or ["No default route detected."])
    else:
        incomplete = True
        lines.append("ip command not found.")

    lines += section("DNS Servers")
    try:
        resolv = Path("/etc/resolv.conf").read_text(errors="replace")
        dns_lines = [line for line in resolv.splitlines() if line.strip() and not line.startswith("#")]
        incomplete |= not dns_lines
        lines.extend(dns_lines or ["No DNS entries in /etc/resolv.conf."])
    except OSError as exc:
        incomplete = True
        lines.append(f"Could not read /etc/resolv.conf: {exc}")

    lines += section("Neighbor Cache")
    if command_exists("ip"):
        result = run_cmd(["ip", "neigh", "show"], timeout=3)
        incomplete |= result.returncode != 0
        lines.extend(result.output.splitlines()[:20] or ["No neighbors in cache yet."])
    else:
        lines.append("ip command not found.")

    return DiagnosticResult("Dashboard", "warn" if incomplete else "ok", lines).as_display_lines()


def _route_command(target: str) -> list[str]:
    try:
        address = ipaddress.ip_address(target)
    except ValueError:
        infos = socket.getaddrinfo(target, None)
        address = ipaddress.ip_address(infos[0][4][0])
    return ["ip", "-6" if address.version == 6 else "-4", "route", "get", str(address)]


def quick_check(target: str) -> list[str]:
    lines = [f"Quick connectivity check at {now_stamp()}", f"Target: {target}"]
    failed = False

    gw, iface = _default_route()
    incomplete = not gw or not iface
    lines += section("Local path")
    lines.append(f"Default interface: {iface or 'not detected'}")
    lines.append(f"Default gateway:   {gw or 'not detected'}")

    if gw:
        lines += section("Gateway ping")
        result = run_cmd(["ping", "-c", "3", "-W", "2", "-n", gw], timeout=8)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    lines += section("Target ping")
    result = run_cmd(["ping", "-c", "4", "-W", "2", "-n", target], timeout=12)
    failed |= result.returncode != 0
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
        failed = True
        lines.append(f"DNS lookup failed for {dns_host}: {exc}")

    lines += section("Route to target")
    if command_exists("ip"):
        try:
            result = run_cmd(_route_command(target), timeout=5)
            failed |= result.returncode != 0
            lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
        except OSError as exc:
            failed = True
            lines.append(f"Route target lookup failed: {exc}")
    else:
        incomplete = True
        lines.append("ip command not found.")

    return DiagnosticResult("Quick check", "error" if failed else ("warn" if incomplete else "ok"), lines).as_display_lines()


def parse_ping_count(value: str, default: int = 6) -> int:
    raw = (value or "").strip()
    if not raw:
        return default
    try:
        count = int(raw)
    except ValueError as exc:
        raise ValueError("Ping count must be a number or c for continuous") from exc
    if not 1 <= count <= 100:
        raise ValueError("Ping count must be between 1 and 100")
    return count


def ping_test(target: str, count: int = 6) -> list[str]:
    count = parse_ping_count(str(count))
    lines = [f"Ping test at {now_stamp()}", f"Target: {target}", f"Count: {count}"]
    cmd = ["ping", "-c", str(count), "-W", "2", "-n", target]
    timeout = max(6, count * 3)
    result = run_cmd(cmd, timeout=timeout)
    lines += section("Command")
    lines.append(" ".join(cmd))
    lines += section("Output")
    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return DiagnosticResult("Ping", "ok" if result.returncode == 0 else "error", lines).as_display_lines()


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
    lines = [f"DNS lookup at {now_stamp()}", f"DNS server: {server_label}"]
    failed = False
    fallback = False
    answers = []

    if dns_server:
        lines += section("Selected DNS server")
        if not command_exists("dig"):
            fallback = True
            answers.append("! dig missing: using system resolver")
            lines.append("dig is required for querying a specific DNS server.")
            lines.append("Install it with: sudo apt install dnsutils")
            lines.append("Falling back to the system resolver below.")
        else:
            for record_type in ("A", "AAAA"):
                cmd = ["dig", f"@{dns_server}", hostname, record_type, "+time=3", "+tries=1", "+noall", "+comments", "+answer", "+stats"]
                lines += section(f"dig {record_type}")
                lines.append(" ".join(cmd))
                result = run_cmd(cmd, timeout=8)
                status = re.search(r"^;; ->>HEADER<<-.*\bstatus: (\w+)", result.output, re.MULTILINE)
                out_lines = result.output.splitlines()
                if result.returncode or status is None or status[1] != "NOERROR":
                    failed = True
                    reason = status[1] if status and status[1] != "NOERROR" else "No valid response"
                    answers.append(f"✗ {record_type}: {reason}")
                else:
                    addresses = re.findall(rf"(?m)^\S+\s+\d+\s+IN\s+{record_type}\s+(\S+)", result.output)
                    answers.extend(f"{record_type}: {address}" for address in addresses or ["No records"])
                lines.extend(out_lines or [f"No output. rc={result.returncode}"])
            return DiagnosticResult("DNS lookup", "error" if failed else "ok", lines).as_display_lines(
                f"Host: {hostname}", *answers
            )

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
                answers.append(key)
                seen.add(key)
        lines.append(f"Resolver time: {elapsed_ms:.1f} ms")
    except OSError as exc:
        failed = True
        answers.append(f"Lookup failed: {exc}")

    if command_exists("getent"):
        lines += section("getent hosts")
        result = run_cmd(["getent", "hosts", hostname], timeout=5)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    if command_exists("resolvectl"):
        lines += section("resolvectl")
        result = run_cmd(["resolvectl", "query", hostname], timeout=8)
        fallback |= result.returncode != 0
        lines.extend(result.output.splitlines()[:30] or [f"No output. rc={result.returncode}"])

    if command_exists("dig"):
        lines += section("dig default resolver")
        result = run_cmd(["dig", hostname, "+time=3", "+tries=1", "+short"], timeout=8)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    return DiagnosticResult("DNS lookup", "error" if failed else ("warn" if fallback else "ok"), lines).as_display_lines(
        f"Host: {hostname}", *answers
    )


def reverse_dns_lookup(host: str) -> list[str]:
    lines = [f"Reverse DNS at {now_stamp()}", f"Host: {host}"]
    failed = False
    lines += section("Python reverse lookup")
    try:
        started = time.monotonic()
        name, aliases, addresses = socket.gethostbyaddr(host)
        elapsed_ms = (time.monotonic() - started) * 1000
        lines.append(f"Name: {name}")
        if aliases:
            lines.append("Aliases: " + ", ".join(aliases))
        if addresses:
            lines.append("Addresses: " + ", ".join(addresses))
        lines.append(f"Resolver time: {elapsed_ms:.1f} ms")
    except OSError as exc:
        failed = True
        lines.append(f"Reverse lookup failed: {exc}")

    if command_exists("getent"):
        lines += section("getent hosts")
        result = run_cmd(["getent", "hosts", host], timeout=5)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    return DiagnosticResult("Reverse DNS", "error" if failed else "ok", lines).as_display_lines()


def trace_route(target: str) -> list[str]:
    lines = [f"Route trace at {now_stamp()}", f"Target: {target}"]
    failed = False

    if command_exists("ip"):
        lines += section("Kernel route")
        try:
            result = run_cmd(_route_command(target), timeout=5)
            failed |= result.returncode != 0
            lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
        except OSError as exc:
            failed = True
            lines.append(f"Route target lookup failed: {exc}")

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
        return DiagnosticResult("Route trace", "error", lines).as_display_lines()
    lines.append(" ".join(cmd))
    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return DiagnosticResult("Route trace", "error" if failed or result.returncode != 0 else "ok", lines).as_display_lines()


def tcp_port_check(host: str, ports_text: str) -> list[str]:
    try:
        ports = parse_ports(ports_text)
    except ValueError as exc:
        return DiagnosticResult("TCP port check", "error", [
            f"TCP port check at {now_stamp()}",
            f"Host: {host}",
            f"Ports: {ports_text}",
            "",
            "== Invalid port list ==",
            str(exc),
            f"Examples: 22,80,443 or 1-64. Limit is {MAX_TCP_PORTS} ports per run.",
        ]).as_display_lines()
    lines = [
        f"TCP port check at {now_stamp()}",
        f"Host: {host}",
        f"Ports: {', '.join(str(p) for p in ports)}",
        "This is a simple connect check, not a stealth or vulnerability scan.",
    ]

    def check(port: int) -> tuple[int, str, float, str] | None:
        if cancellation_requested():
            return None
        started = time.monotonic()
        try:
            with socket.create_connection((host, port), timeout=2.0):
                status, message = "OPEN", "open"
        except OSError as exc:
            if isinstance(exc, ConnectionRefusedError):
                status = "closed"
            elif isinstance(exc, TimeoutError):
                status = "unknown"
            else:
                status = "failed"
            message = str(exc).replace("\n", " ") or type(exc).__name__
        return port, status, (time.monotonic() - started) * 1000, message

    lines += section("Results")
    failed = incomplete = False
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(32, len(ports))) as executor:
        futures = [executor.submit(copy_context().run, check, port) for port in ports]
        for future in concurrent.futures.as_completed(futures):
            result = future.result()
            if result is None:
                continue
            port, status, elapsed_ms, message = result
            failed |= status == "failed"
            incomplete |= status == "unknown"
            lines.append(f"{port:5d}/tcp  {status:7s}  {elapsed_ms:7.1f} ms  {message}")
    if cancellation_requested():
        incomplete = True
        lines.append("TCP check cancelled.")
    lines += ["", "Tip: use a small list such as 22,80,443 or 1-64 only on networks you own or administer."]
    return DiagnosticResult("TCP port check", "error" if failed else ("warn" if incomplete else "ok"), lines).as_display_lines()


def redact_http_url(url: str) -> str:
    """Keep URL routing details, not credentials, in diagnostic output."""
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return "[invalid URL]"
    return urllib.parse.urlunsplit((
        parts.scheme, parts.netloc.rsplit("@", 1)[-1], parts.path,
        "[redacted]" if parts.query else "", "[redacted]" if parts.fragment else "",
    ))


def normalize_http_url(url: str) -> str:
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url):
        url = "https://" + url
    try:
        parsed = urllib.parse.urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid URL host or port.") from exc
    if parsed.scheme not in ALLOWED_HTTP_SCHEMES:
        raise ValueError("Only http:// and https:// URLs are supported by the HTTP check.")
    if not parsed.hostname or parsed.netloc.endswith(":") or port == 0 or not url.isprintable() or any(c.isspace() for c in url):
        raise ValueError("Use a URL with a valid host and port and no whitespace.")
    return url


class _HTTPRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlsplit(newurl).scheme not in ALLOWED_HTTP_SCHEMES:
            raise urllib.error.HTTPError(req.full_url, code, "Unsupported redirect scheme", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def http_check(url: str) -> list[str]:
    lines = [f"HTTP check at {now_stamp()}"]
    try:
        url = normalize_http_url(url)
    except ValueError as exc:
        lines.extend([str(exc), "Example: https://example.com"])
        return DiagnosticResult("HTTP check", "error", lines).as_display_lines()
    lines.append(f"URL: {redact_http_url(url)}")
    opener = urllib.request.build_opener(_HTTPRedirectHandler)

    def request(method: str):
        req = urllib.request.Request(
            url,
            method=method,
            headers={"User-Agent": f"{APP_NAME}/{VERSION}"},
        )
        started = time.monotonic()
        with opener.open(req, timeout=10) as response:
            # Read a small amount so GET can validate that bytes are flowing.
            body = response.read(1024) if method == "GET" else b""
            elapsed_ms = (time.monotonic() - started) * 1000
            return response, body, elapsed_ms

    lines += section("Response")
    for method in ("HEAD", "GET"):
        try:
            response, body, elapsed_ms = request(method)
            break
        except urllib.error.HTTPError as exc:
            # Retain status and safe headers, not a reason that can contain credentials.
            response, body, elapsed_ms = exc, b"", 0.0
            exc.close()
            break
        except Exception as exc:
            lines.append(f"{method} failed: {type(exc).__name__}")
            if method == "GET":
                return DiagnosticResult("HTTP check", "error", lines).as_display_lines()
            lines.append("Trying GET...")

    status = getattr(response, "status", getattr(response, "code", "unknown"))
    final_url = getattr(response, "url", url)
    lines.append(f"Status: {status}")
    lines.append(f"Final URL: {redact_http_url(final_url)}")
    if elapsed_ms:
        lines.append(f"Elapsed: {elapsed_ms:.1f} ms")
    if body:
        lines.append(f"Read: {len(body)} bytes")

    lines += section("Headers")
    headers = getattr(response, "headers", {})
    for key in ["server", "date", "content-type", "content-length", "location", "cache-control"]:
        value = headers.get(key) if hasattr(headers, "get") else None
        if value:
            if key == "location":
                value = redact_http_url(value)
            lines.append(f"{key}: {value}")
    failed = isinstance(response, urllib.error.HTTPError)
    if failed and 300 <= status < 400:
        lines.append("Redirect failed or was refused.")
    outcome = "ok" if not failed and isinstance(status, int) and 200 <= status < 400 else "error"
    return DiagnosticResult("HTTP check", outcome, lines).as_display_lines()



def _tool_check(cmd: list[str], timeout: int, *details: str) -> list[str]:
    tool = cmd[0]
    lines = [f"{tool} at {now_stamp()}", *details]
    if not command_exists(tool):
        lines += section("Missing")
        lines.append(f"{tool} is not installed. Install it with: sudo apt install {tool}")
        return DiagnosticResult(tool, "error", lines).as_display_lines()
    lines += section("Command")
    lines.append(" ".join(cmd))
    result = run_cmd(cmd, timeout=timeout)
    lines += section("Output")
    lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return DiagnosticResult(tool, "ok" if result.returncode == 0 else "error", lines).as_display_lines()


def iperf3_client_test(server: str, port: str = "5201") -> list[str]:
    return _tool_check(["iperf3", "-c", server, "-p", port], 45, f"Server: {server}", f"Port: {port}")


def ethtool_status(iface: str) -> list[str]:
    return _tool_check(["ethtool", iface], 10, f"Interface: {iface}")


_SYS_CLASS_NET = Path("/sys/class/net")
_ETHERNET_COUNTERS = ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped")


def ethernet_interfaces() -> list[str]:
    """List physical Ethernet interfaces; virtual and wireless links are excluded."""
    try:
        entries = list(_SYS_CLASS_NET.iterdir())
    except OSError:
        return []
    interfaces = []
    for entry in entries:
        try:
            if (
                entry.name != "lo"
                and (entry / "device").exists()
                and not (entry / "wireless").exists()
                and not (entry / "phy80211").exists()
                and (entry / "type").read_text().strip() == "1"
                and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", entry.name)
            ):
                interfaces.append(entry.name)
        except OSError:
            continue
    return sorted(interfaces)


def ethernet_link_sample(interface: str) -> dict:
    """Read one sample without sleeping; unavailable values are never zero-filled."""
    sample = {
        "interface": interface,
        "link": "unknown",
        "speed": None,
        "duplex": None,
        "counters": dict.fromkeys(_ETHERNET_COUNTERS),
        "status": "error",
        "errors": [],
    }
    errors = sample["errors"]
    if not isinstance(interface, str) or not re.fullmatch(
        r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,14}", interface
    ):
        errors.append("Invalid interface name.")
        return sample
    root = _SYS_CLASS_NET / interface
    try:
        root.stat()
    except FileNotFoundError:
        errors.append(f"Interface {interface} is unavailable or has been removed.")
        return sample
    except OSError as exc:
        errors.append(f"Cannot access interface {interface}: {exc}")
        return sample

    if not command_exists("ethtool"):
        errors.append("ethtool is not installed; link, speed and duplex are unknown.")
    else:
        try:
            result = run_cmd(["ethtool", interface], timeout=2)
        except OSError as exc:
            errors.append(f"Cannot run ethtool: {exc}")
        else:
            if result.returncode:
                errors.append(f"ethtool failed (rc={result.returncode}); link details are unknown.")
                errors.extend(result.output.splitlines() or ["No output"])
            else:
                fields = {}
                for line in result.output.splitlines():
                    key, separator, value = line.strip().partition(":")
                    if separator:
                        fields[key] = value.strip()
                sample["link"] = {"yes": "up", "no": "down"}.get(
                    fields.get("Link detected", "").lower(), "unknown"
                )
                if sample["link"] == "up":
                    speed = fields.get("Speed", "")
                    if re.fullmatch(r"[1-9][0-9]*(?:\.[0-9]+)?[MG]b/s", speed):
                        sample["speed"] = speed
                    duplex = fields.get("Duplex", "").lower()
                    if duplex in ("full", "half"):
                        sample["duplex"] = duplex
                    if sample["speed"] is None or sample["duplex"] is None:
                        errors.append("Negotiated speed or duplex is unknown.")
                elif sample["link"] == "unknown":
                    errors.append("ethtool did not report a known link state.")

    for name in _ETHERNET_COUNTERS:
        try:
            value = int((root / "statistics" / name).read_text().strip())
            if value < 0:
                raise ValueError("negative counter")
            sample["counters"][name] = value
        except (OSError, ValueError) as exc:
            errors.append(f"{name} unavailable: {exc}")
    # A USB adapter can disappear while ethtool is running.
    try:
        root.stat()
    except OSError as exc:
        sample.update(link="unknown", speed=None, duplex=None)
        sample["counters"] = dict.fromkeys(_ETHERNET_COUNTERS)
        errors.append(f"Interface {interface} became unavailable: {exc}")
        return sample
    sample["status"] = "error" if sample["link"] == "unknown" else (
        "warn" if errors or sample["link"] == "down" else "ok"
    )
    return sample


def ethernet_monitor_lines(current: dict, previous: dict | None = None) -> list[str]:
    """Format a snapshot and same-interface transitions/deltas, including resets."""
    lines = [
        f"Interface: {current['interface']}",
        f"Link: {current['link']}",
        f"Speed: {current['speed'] or 'unknown'}",
        f"Duplex: {current['duplex'] or 'unknown'}",
    ]
    if previous is not None and previous["interface"] != current["interface"]:
        previous = None
    if previous is not None:
        for key in ("link", "speed", "duplex"):
            if previous[key] != current[key]:
                lines.append(
                    f"{key.title()} changed: {previous[key] or 'unknown'}"
                    f" -> {current[key] or 'unknown'}"
                )
    lines += section("Errors / drops")
    for name in _ETHERNET_COUNTERS:
        value = current["counters"][name]
        old = previous["counters"][name] if previous is not None else None
        delta = ""
        if value is not None and old is not None:
            delta = f" (+{value - old})" if value >= old else f" (reset/decrease from {old})"
        lines.append(f"{name}: {value if value is not None else 'unknown'}{delta}")
    if current["errors"]:
        lines += section("Warnings")
        lines.extend(current["errors"])
    return [DiagnosticResult("Ethernet monitor", current["status"], lines).summary(), *lines]

def wifi_status() -> list[str]:
    lines = [f"Wi-Fi / link status at {now_stamp()}"]
    failed = False
    incomplete = False

    lines += section("Wireless interfaces")
    if command_exists("iw"):
        result = run_cmd(["iw", "dev"], timeout=5)
        failed |= result.returncode != 0
        iw_lines = result.output.splitlines()
        lines.extend(iw_lines or [f"No iw output. rc={result.returncode}"])
        ifaces = []
        for line in iw_lines:
            match = re.search(r"Interface\s+(\S+)", line)
            if match:
                ifaces.append(match.group(1))
        for iface in ifaces:
            lines += section(f"iw {iface} link")
            result = run_cmd(["iw", "dev", iface, "link"], timeout=5)
            failed |= result.returncode != 0
            output = result.output.splitlines() or [f"No output. rc={result.returncode}"]
            lines.extend(output)
            connected = next((line.split("Connected to ", 1)[1].strip() for line in output if line.startswith("Connected to ")), "")
            fields = {}
            for line in output:
                key, sep, value = line.lstrip().partition(":")
                if sep:
                    fields[key] = value.removeprefix(" ") if key == "SSID" else value.strip()
            lines += section(f"{iface} summary")
            lines.append(f"BSSID: {connected or 'disconnected'}")
            for key, label in (("SSID", "SSID"), ("signal", "Signal"), ("tx bitrate", "TX bitrate"), ("rx bitrate", "RX bitrate")):
                if fields.get(key):
                    lines.append(f"{label}: {fields[key]}")
    else:
        incomplete = True
        lines.append("iw command not found. Install with: sudo apt install iw")

    lines += section("/proc/net/wireless")
    try:
        wireless = Path("/proc/net/wireless").read_text(errors="replace")
        lines.extend(wireless.splitlines() or ["No wireless data."])
    except OSError as exc:
        incomplete = True
        lines.append(f"Could not read /proc/net/wireless: {exc}")

    lines += section("Ethernet/link summary")
    if command_exists("ip"):
        result = run_cmd(["ip", "-brief", "link"], timeout=3)
        failed |= result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
    return DiagnosticResult("Wi-Fi / link status", "error" if failed else ("warn" if incomplete else "ok"), lines).as_display_lines()



def _sorted_ipv4_strings(hosts: set[str]) -> list[str]:
    return sorted(hosts, key=lambda item: ipaddress.ip_address(item))


def lan_network(cidr: str) -> ipaddress.IPv4Network:
    network = ipaddress.ip_network(cidr, strict=False)
    if network.version != 4:
        raise ValueError("Only IPv4 LAN scans are supported.")
    if network.prefixlen < 24:
        example = ipaddress.IPv4Network((network.network_address, 24))
        raise ValueError(f"Refusing broad scan: use /24 or smaller to keep this handheld-friendly. Example: {example}")
    count = network.num_addresses if network.prefixlen >= 31 else network.num_addresses - 2
    if count > MAX_LAN_SWEEP_HOSTS:
        raise ValueError(f"Refusing {count} hosts. Limit is {MAX_LAN_SWEEP_HOSTS}.")
    return network


def scan_lan_hosts(cidr: str) -> tuple[list[str], list[str]]:
    try:
        network = lan_network(cidr)
    except ValueError as exc:
        return DiagnosticResult("LAN scan", "error", []).as_display_lines(f"Invalid CIDR: {cidr}", str(exc)), []

    lines = [f"LAN scan at {now_stamp()}", f"Network: {network}"]
    found_hosts: set[str] = set()
    issues = []
    has_ping = command_exists("ping")
    if has_ping:
        hosts = [str(ip) for ip in network.hosts()]
        lines.append(f"Pinging {len(hosts)} host(s) with 1s timeout...")
        started = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(32, len(hosts))) as executor:
            futures = {executor.submit(copy_context().run, ping_once, host, 1): host for host in hosts}
            for future in concurrent.futures.as_completed(futures):
                try:
                    if future.result():
                        found_hosts.add(futures[future])
                except OSError as exc:
                    lines.append(f"Ping failed for {futures[future]}: {exc}")
        lines += section("Ping responders")
        lines.extend(_sorted_ipv4_strings(found_hosts) or ["No ping replies. Some hosts block ICMP; check neighbor cache below."])
        lines.append(f"Elapsed: {time.monotonic() - started:.1f}s")
    else:
        issues.append("ping command not found. Showing neighbor cache only.")
    lines += section("Neighbor cache after scan")
    cache_available = command_exists("ip")
    if cache_available:
        result = run_cmd(["ip", "-4", "neigh", "show"], timeout=5)
        if result.returncode:
            cache_available = False
            issues.append(f"Neighbor lookup failed (rc={result.returncode}).")
            lines.extend(result.output.splitlines())
        neigh = result.output.splitlines() if not result.returncode else []
        network_neigh = []
        for line in neigh:
            if {"FAILED", "INCOMPLETE"}.intersection(line.split()):
                continue
            first = line.split(maxsplit=1)[0] if line.split() else ""
            try:
                if ipaddress.ip_address(first) in network:
                    network_neigh.append(line)
                    found_hosts.add(first)
            except ValueError:
                continue
        if cache_available:
            lines.extend(network_neigh or ["No matching neighbor-cache entries."])
    else:
        issues.append("ip command not found.")

    selectable_hosts = _sorted_ipv4_strings(found_hosts)
    lines += section("Selectable hosts")
    lines.extend(selectable_hosts or ["No selectable hosts found."])
    status = "ok" if selectable_hosts and not issues else "warn"
    if not has_ping and not cache_available:
        status = "error"
        issues[0] = "ping command not found."
    return DiagnosticResult("LAN scan", status, lines).as_display_lines(*issues), selectable_hosts


def lan_scan(cidr: str) -> list[str]:
    lines, _hosts = scan_lan_hosts(cidr)
    return lines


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
        return DiagnosticResult("Speedtest", "ok" if result.returncode == 0 else "error", lines).as_display_lines()

    if command_exists("speedtest"):
        # Some systems have Ookla's speedtest command instead of speedtest-cli.
        cmd = ["speedtest"]
        lines += section("speedtest fallback")
        lines.append("speedtest-cli was not found, but speedtest exists; running speedtest instead.")
        lines.append(" ".join(cmd))
        result = run_cmd(cmd, timeout=120, input_text="")
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])
        if result.returncode != 0:
            lines.append("For first-time setup, run speedtest in a terminal to review its terms, or install speedtest-cli.")
        return DiagnosticResult("Speedtest", "ok" if result.returncode == 0 else "error", lines).as_display_lines()

    lines += section("Missing tool")
    lines.append("speedtest-cli is not installed.")
    lines.append("Install it on Raspberry Pi OS with:")
    lines.append("  sudo apt update")
    lines.append("  sudo apt install speedtest-cli")
    lines.append("")
    lines.append("Then reopen PocketNet and choose Speedtest.")
    return DiagnosticResult("Speedtest", "error", lines).as_display_lines()


def _netbird_connection_state(output: str) -> bool | None:
    fields = {}
    for line in output.splitlines():
        key, separator, value = line.partition(":")
        if separator and key.strip().lower() in {"management", "signal"}:
            fields[key.strip().lower()] = value.strip().lower()
    states = [fields.get(name) for name in ("management", "signal")]
    if all(state == "connected" for state in states):
        return True
    if all(state == "disconnected" for state in states):
        return False
    return None


def netbird_status_is_connected(output: str) -> bool:
    return _netbird_connection_state(output) is True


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
        "state": "status",
    }
    action = aliases.get(action, action)
    lines = [f"NetBird at {now_stamp()}", f"Requested action: {action}"]

    if not command_exists("netbird"):
        lines += section("Missing tool")
        lines.append("NetBird CLI was not found on this system.")
        lines.append("Install and set up NetBird first, then reopen PocketNet.")
        lines.append("PocketNet does not install NetBird automatically because it requires your NetBird setup/login.")
        return DiagnosticResult("NetBird", "error", lines).as_display_lines()

    lines += section("Current status")
    status = run_cmd(["netbird", "status"], timeout=12)
    status_lines = status.output.splitlines()
    lines.extend(status_lines or [f"No output. rc={status.returncode}"])

    if action == "status":
        return DiagnosticResult("NetBird", "ok" if status.returncode == 0 else "error", lines).as_display_lines()

    if action == "toggle":
        connected = _netbird_connection_state(status.output)
        if status.returncode != 0 or connected is None:
            lines.append("Cannot toggle: status failed or connection state is unknown. Choose up or down explicitly.")
            return DiagnosticResult("NetBird", "error", lines).as_display_lines()
        action = "down" if connected else "up"
        lines.append("")
        lines.append(f"Toggle selected: running netbird {action}")

    if action not in {"up", "down"}:
        lines += section("Unknown action")
        lines.append("Use one of: status, up, down, toggle")
        return DiagnosticResult("NetBird", "error", lines).as_display_lines()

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
    return DiagnosticResult("NetBird", "ok" if result.returncode == 0 and after.returncode == 0 else "error", lines).as_display_lines()


def ttyd_control(action: str = "status") -> list[str]:
    """Show or control the ttyd web terminal service."""
    action = (action or "status").strip().lower()
    lines = [f"ttyd at {now_stamp()}"]
    failed = False
    if not command_exists("ttyd"):
        lines += section("Missing")
        lines.append("ttyd is optional. Install the distribution package and opt in to service setup; see README.")
        return DiagnosticResult("ttyd", "error", lines).as_display_lines()

    if action not in {"status", "start", "stop", "restart"}:
        lines += section("Unknown action")
        lines.append("Use one of: status, start, stop, restart")
        return DiagnosticResult("ttyd", "error", lines).as_display_lines()

    if not command_exists("systemctl"):
        lines += section("Error")
        lines.append("systemctl is required for the PocketNet ttyd service.")
        return DiagnosticResult("ttyd", "error", lines).as_display_lines()

    if action != "status":
        cmd = ["systemctl", action, "pocketnet-ttyd.service"]
        lines += section("Command")
        lines.append(" ".join(cmd))
        result = run_cmd(cmd, timeout=30)
        failed = result.returncode != 0
        lines.extend(result.output.splitlines() or [f"No output. rc={result.returncode}"])

    lines += section("Service status")
    status = run_cmd(["systemctl", "--no-pager", "--lines", "8", "status", "pocketnet-ttyd.service"], timeout=15)
    lines.extend(status.output.splitlines() or [f"No output. rc={status.returncode}"])
    lines += section("URL")
    lines.append("New services listen on 127.0.0.1:7681; use an SSH tunnel or HTTPS proxy. Review legacy units manually.")
    for index, line in enumerate(lines):
        lines[index] = re.sub(r"(?<!\S)(-c|--credential)([ =]+)\S+", r"\1\2<redacted>", line)
    return DiagnosticResult("ttyd", "error" if failed or status.returncode != 0 else "ok", lines).as_display_lines()


def installed_tools() -> list[str]:
    tools = ["ip", "ping", "traceroute", "tracepath", "iw", "nmcli", "speedtest-cli", "speedtest", "iperf3", "ethtool", "netbird", "ttyd", "ssh", "tcpdump", "bluetoothctl", "btmgmt", "hciconfig", "getcap", "setcap", "getent", "resolvectl", "ss", "arp", "dig"]
    lines = [f"Tool check at {now_stamp()}"]
    missing = False
    for tool in tools:
        found = command_path(tool)
        missing |= found is None
        lines.append(f"{tool:12s} {'OK' if found else 'missing'} {found or ''}")
    lines += [
        "",
        "Useful optional packages on Raspberry Pi OS:",
        "  sudo apt update",
        "  sudo apt install traceroute iputils-tracepath iw dnsutils net-tools network-manager speedtest-cli iperf3 ethtool ttyd tcpdump bluez bluetooth openssh-client libcap2-bin",
        "SSH server setup is opt-in: POCKETNET_SSH=1 ./install.sh (also enabled by POCKETNET_TTYD=1).",
    ]
    return DiagnosticResult("Tool check", "warn" if missing else "ok", lines).as_display_lines()


def health_check() -> list[str]:
    lines = [f"Health check at {now_stamp()}"]
    incomplete = False
    lines += section("Tools")
    for tool in ("nmcli", "tcpdump", "netbird", "ttyd", "ssh"):
        found = command_path(tool)
        incomplete |= found is None
        lines.append(f"{tool}: {'OK' if found else 'missing'} {found or ''}")
    lines += section("System")
    try:
        uptime_seconds = float(Path("/proc/uptime").read_text(encoding="utf-8").split()[0])
        lines.append(f"Uptime: {int(uptime_seconds // 3600)}h {(int(uptime_seconds) % 3600) // 60}m")
    except OSError as exc:
        incomplete = True
        lines.append(f"Uptime unavailable: {exc}")
    try:
        load1, load5, load15 = os.getloadavg()
        lines.append(f"Load: {load1:.2f} {load5:.2f} {load15:.2f}")
    except OSError as exc:
        incomplete = True
        lines.append(f"Load unavailable: {exc}")
    thermal = Path("/sys/class/thermal/thermal_zone0/temp")
    try:
        temp_c = int(thermal.read_text(encoding="utf-8").strip()) / 1000.0
        lines.append(f"CPU temp: {temp_c:.1f} C")
    except OSError:
        incomplete = True
        lines.append("CPU temp unavailable.")
    try:
        with Path("/proc/meminfo").open(encoding="utf-8") as handle:
            meminfo = {line.split(":", 1)[0]: line.split(":", 1)[1].strip() for line in handle if ":" in line}
        lines.append(f"Memory: {meminfo.get('MemAvailable', '?')} available / {meminfo.get('MemTotal', '?')} total")
    except OSError:
        incomplete = True
        lines.append("Memory info unavailable.")
    try:
        stat = os.statvfs(Path.home())
        free_mb = stat.f_bavail * stat.f_frsize / 1024 / 1024
        total_mb = stat.f_blocks * stat.f_frsize / 1024 / 1024
        lines.append(f"Disk free: {free_mb:.0f} MiB / {total_mb:.0f} MiB")
    except OSError:
        incomplete = True
        lines.append("Disk usage unavailable.")
    lines += section("Services")
    if command_exists("systemctl"):
        for service in ("NetworkManager", "bluetooth", "netbird", "pocketnet-ttyd.service", "pocketnet-console-font.service"):
            enabled = run_cmd(["systemctl", "is-enabled", service], timeout=5)
            active = run_cmd(["systemctl", "is-active", service], timeout=5)
            incomplete |= enabled.returncode != 0 or active.returncode != 0
            lines.append(f"{service}: enabled={enabled.output.strip() or 'unknown'} active={active.output.strip() or 'unknown'}")
    else:
        incomplete = True
        lines.append("systemctl not available.")
    lines += section("Permissions")
    if command_exists("getent"):
        for group in ("dialout", "netdev", "netbird"):
            result = run_cmd(["getent", "group", group], timeout=5)
            incomplete |= result.returncode != 0
            lines.append(f"{group}: {result.output.strip() or 'missing'}")
    else:
        incomplete = True
        lines.append("getent not available.")
    lines += section("Autostart")
    autostart = Path.home() / ".config/pocketnet/autostart"
    lines.append(f"tty1 autostart: {'enabled' if autostart.exists() else 'disabled'}")
    lines += section("ttyd")
    lines.append("New optional ttyd services bind to 127.0.0.1:7681; use an SSH tunnel or HTTPS proxy. Legacy units require manual review.")
    service_file = Path("/etc/systemd/system/pocketnet-ttyd.service")
    if service_file.exists():
        try:
            text = service_file.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            incomplete = True
            lines.append(f"Unit details unavailable: {exc}. Review the service as an administrator.")
        else:
            placeholder = "CHANGE_THIS_WEB_PASSWORD" in text
            incomplete |= placeholder
            bind_line = next((line for line in text.splitlines() if line.startswith("ExecStart=")), "")
            lines.append(f"Legacy placeholder password: {'YES - change it' if placeholder else 'not detected'}")
            if "-i " in bind_line:
                bind_ip = bind_line.split("-i ", 1)[1].split()[0]
                lines.append(f"Bind IP: {bind_ip}")
        lines.append("Warning: ttyd exposes a login terminal when the service is running.")
    return DiagnosticResult("Health check", "warn" if incomplete else "ok", lines).as_display_lines()


def help_text() -> list[str]:
    return [
        f"{APP_NAME} {VERSION}",
        "",
        "Keys:",
        "  Up/Down or k/j  Move menu when visible; scroll output when hidden",
        "  Enter           Expand/collapse categories or run selected test",
        "  SSID list+Enter Pick a network and join",
        "  Tab             Cycle menu category",
        "  1-8             Quick shortcuts for common diagnostics",
        "  m               Show/hide menu",
        "  v               Toggle output density summary/normal/verbose",
        "  x               Request cancellation of commands/live captures",
        "  r               Repeat the last diagnostic",
        "  t               Set default target",
        "  s               Save visible result to ~/pocketnet_logs",
        "  c               Compare latest two saved diagnostic runs",
        "  p               Load, save or delete network test profiles",
        "  ? or F1         Context help; F1 in text/password prompts",
        "  PgUp/PgDn       Scroll output",
        "  Home/End        Jump output",
        "  Esc/Ctrl-C       Cancel prompts and pickers",
        "  q               Quit",
        "",
        "Tests are intended for networks and systems you own or are authorized to test.",
        "The LAN scan is limited to /24 or smaller and TCP checks are capped per run.",
        "LAN scan host picker: Enter runs TCP ports, d runs reverse DNS.",
        "SSID list opens a picker so you can join or monitor a network and choose a WLAN device.",
        "Ping asks for a target picker, then a count or c for continuous mode.",
        "Recent targets, ports, URLs, and CIDRs persist in config pickers.",
        "Footer shows visible line range and action-specific hints.",
        "Link monitor watches Ethernet link, speed and error counters; x stops and saves.",
        "Profiles store target, ports, CIDR, URL and DNS inputs, not Wi-Fi passwords.",
        "Large text mode trims chrome for bigger terminal fonts.",
        "Collapsible menu groups keep the small screen focused on current output.",
        "NetBird opens an action picker defaulting to status.",
        "mDNS traffic watches UDP 5353 multicast packets and summarizes senders/services while running.",
        "Bluetooth scan uses BlueZ/bluetoothctl for a live text scanner; press x to stop.",
        "Health shows tool, service, permission, uptime, load, thermal, and ttyd status.",
        "Update runs git pull in the app repository, then restarts PocketNet on success.",
        "Reboot asks for typed confirmation before requesting an OS reboot.",
    ]
