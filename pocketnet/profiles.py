"""Named snapshots of network test inputs, stored in the existing config."""

from __future__ import annotations

import ipaddress
import json
from urllib.parse import urlsplit

from .diagnostics import normalize_dns_server, parse_ports
from .safety import ALLOWED_HTTP_SCHEMES, MAX_LAN_SWEEP_HOSTS

PROFILE_FIELDS = ("target", "ports", "cidr", "url", "dns_host", "dns_server")


def validate_profile(values: object) -> dict[str, str]:
    """Return validated inputs without mutating the source; reject incomplete snapshots."""
    if not isinstance(values, dict) or set(values) != set(PROFILE_FIELDS):
        raise ValueError("A network profile must contain exactly: " + ", ".join(PROFILE_FIELDS))
    result = {}
    for field in PROFILE_FIELDS:
        value = values[field]
        if not isinstance(value, str):
            raise ValueError(f"{field} must be text")
        value = value.strip()
        if any(not char.isprintable() for char in value):
            raise ValueError(f"{field} must not contain control characters")
        if not value and field not in ("cidr", "dns_server"):
            raise ValueError(f"{field} must not be empty")
        result[field] = value
    result["dns_server"] = normalize_dns_server(result["dns_server"])
    for field in ("target", "dns_host", "dns_server"):
        value = result[field]
        if value.startswith("-") or any(char.isspace() for char in value):
            raise ValueError(f"{field} must be a host name or IP address, not options or whitespace")
    try:
        parse_ports(result["ports"])
    except ValueError as exc:
        raise ValueError(f"ports: {exc}") from exc
    if result["cidr"]:
        try:
            network = ipaddress.ip_network(result["cidr"], strict=False)
        except ValueError as exc:
            raise ValueError(f"cidr: {exc}") from exc
        if network.version != 4 or network.prefixlen < 24 or max(1, network.num_addresses - 2) > MAX_LAN_SWEEP_HOSTS:
            raise ValueError("cidr must be an IPv4 /24 or smaller LAN scan")
    url = result["url"]
    try:
        parsed = urlsplit(url if "://" in url else "https://" + url)
        if parsed.scheme.lower() not in ALLOWED_HTTP_SCHEMES or not parsed.hostname:
            raise ValueError("use an http:// or https:// URL with a host")
        if any(char.isspace() for char in url) or parsed.netloc.endswith(":") or (parsed.port is not None and parsed.port < 1):
            raise ValueError("URL must not contain whitespace or an invalid port")
    except ValueError as exc:
        raise ValueError(f"url: {exc}") from exc
    return result


def _validate_profiles(profiles: object) -> dict[str, dict[str, str]]:
    if not isinstance(profiles, dict):
        raise ValueError("Network profiles must be a JSON object keyed by profile name")
    result = {}
    for name, values in profiles.items():
        if not isinstance(name, str) or not 1 <= len(name) <= 64 or name != name.strip() or not name.isprintable():
            raise ValueError("Profile names must be 1–64 printable characters without surrounding whitespace")
        try:
            result[name] = validate_profile(values)
        except ValueError as exc:
            raise ValueError(f"Profile {name!r}: {exc}") from exc
    return result


def decode_profiles(raw: object) -> dict[str, dict[str, str]]:
    """Decode all snapshots or raise ValueError; never silently discard corrupt entries."""
    if not isinstance(raw, str):
        raise ValueError("Network profiles must be stored as JSON text")
    try:
        profiles = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Network profiles contain invalid JSON") from exc
    return _validate_profiles(profiles)


def encode_profiles(profiles: dict) -> str:
    """Validate before serialization; callers save a config copy before applying it."""
    return json.dumps(_validate_profiles(profiles), sort_keys=True)
