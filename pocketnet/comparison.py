"""Read and compare existing PocketNet text snapshots without changing them."""

from __future__ import annotations

import difflib
from pathlib import Path
import re
import stat
from typing import NamedTuple

from .commands import cancellation_requested
from .config import APP_NAME

COMPARISON_TITLE = "Compare runs"
_COMPARISON_PREFIX = "Saved run comparison: "
_STAMP = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}"
_CLOCK_LINE = re.compile(rf"(?:Time|Started|Ended): {_STAMP}")
_HEADING_CLOCK = re.compile(
    r"(" + "|".join(re.escape(heading) for heading in (
        "Quick connectivity check", "Ping test", "Ping continuous", "DNS lookup",
        "Reverse DNS", "Route trace", "TCP port check", "HTTP check", "iperf3",
        "ethtool", "Wi-Fi / link status", "LAN scan", "Speedtest-cli test",
        "NetBird", "ttyd", "Tool check", "Health check", "Bluetooth scan",
        "mDNS traffic", "Wi-Fi signal monitor", "Wi-Fi Join", "Wi-Fi SSID list",
        "Update", "Reinstall",
    )) + rf") at {_STAMP}"
)
_HTTP_DATE = re.compile(
    r"date: (?:Mon|Tue|Wed|Thu|Fri|Sat|Sun), \d{2} "
    r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec) "
    r"\d{4} \d{2}:\d{2}:\d{2} GMT"
)


class SavedRunScan(NamedTuple):
    by_title: dict[str, list[tuple[int, Path]]]
    warnings: list[str]


def _read_snapshot(path: Path, warnings: list[str], body: list[str] | None = None) -> tuple[int, str] | None:
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode):
            return None
        with path.open(encoding="utf-8") as stream:
            app, label, saved, blank = (stream.readline().removesuffix("\n") for _ in range(4))
            # Validate through EOF even during discovery, without retaining unrelated bodies.
            has_output = comparison = False
            for line in stream:
                has_output = has_output or bool(line.strip())
                comparison = comparison or line.startswith(_COMPARISON_PREFIX)
                if body is not None:
                    body.append(line.removesuffix("\n"))
    except (OSError, UnicodeError) as exc:
        warnings.append(f"Skipped unreadable snapshot {path.name}: {exc}")
        return None
    title = label.removeprefix("Title: ")
    if (
        not app.startswith(f"{APP_NAME} ")
        or not label.startswith("Title: ")
        or not title.strip()
        or re.fullmatch(rf"Saved: {_STAMP}", saved) is None
        or blank
        or not has_output
    ):
        warnings.append(f"Skipped malformed snapshot {path.name}.")
        return None
    if title in (COMPARISON_TITLE, "Profiles") or comparison:
        return None
    return info.st_mtime_ns, title


def scan_saved_runs(log_dir: Path) -> SavedRunScan:
    """Collect validated paths and warnings for one picker invocation."""
    scan = SavedRunScan({}, [])
    try:
        paths = sorted(log_dir.iterdir())
    except FileNotFoundError:
        return scan
    except OSError as exc:
        scan.warnings.append(f"Cannot read saved runs: {exc}")
        return scan
    for path in paths:
        if cancellation_requested():
            break
        if path.suffix != ".txt":
            continue
        snapshot = _read_snapshot(path, scan.warnings)
        if snapshot is not None:
            modified, title = snapshot
            scan.by_title.setdefault(title, []).append((modified, path))
    return scan


def available_comparisons(log_dir: Path) -> list[str]:
    """Return exact titles with at least one readable snapshot, alphabetically."""
    return sorted(scan_saved_runs(log_dir).by_title)


def _diagnostic_lines(title: str, lines: list[str]) -> list[str]:
    result = []
    dns_lookup = title == "DNS lookup" or title.startswith("DNS lookup @")
    for line in lines:
        if line.startswith("Saved session log: "):
            if result and result[-1] == "":
                result.pop()
            continue
        if _CLOCK_LINE.fullmatch(line):
            continue
        if dns_lookup and line.startswith(";; WHEN: "):
            continue
        if title == "HTTP check" and _HTTP_DATE.fullmatch(line):
            continue
        heading = _HEADING_CLOCK.fullmatch(line)
        result.append(heading[1] if heading else line)
    return result


def compare_saved_runs(log_dir: Path, title: str, *, scan: SavedRunScan | None = None) -> list[str]:
    """Diff the newest two valid snapshots of one exact title, oldest first."""
    if scan is None:
        scan = scan_saved_runs(log_dir)
    warnings = scan.warnings.copy()
    matches = []
    for _, path in sorted(scan.by_title.get(title, ()), reverse=True):
        body: list[str] = []
        snapshot = _read_snapshot(path, warnings, body)
        if snapshot is not None and snapshot[1] == title:
            matches.append((path.name, body))
            if len(matches) == 2:
                break
    summary = f"! {COMPARISON_TITLE}: check warnings" if warnings or len(matches) < 2 else f"✓ {COMPARISON_TITLE}: complete"
    lines = [summary, "", f"{_COMPARISON_PREFIX}{title}", ""]
    if not matches:
        lines.append(f"No saved runs found for {title}. Run the diagnostic first.")
    elif len(matches) == 1:
        lines += [f"Saved run: {matches[0][0]}", "Only one saved run found. Run this diagnostic again to compare."]
    else:
        (new_name, newer), (old_name, older) = matches
        lines += [f"Older: {old_name}", f"Newer: {new_name}", ""]
        diff = list(difflib.unified_diff(
            _diagnostic_lines(title, older), _diagnostic_lines(title, newer),
            fromfile=old_name, tofile=new_name, lineterm="",
        ))
        lines += diff or ["No diagnostic changes (snapshot metadata and known clock/date lines ignored)."]
    if warnings:
        lines += ["", *warnings]
    return lines
