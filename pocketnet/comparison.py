"""Read and compare existing PocketNet text snapshots without changing them."""

from __future__ import annotations

import difflib
from pathlib import Path
import re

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


def _saved_runs(log_dir: Path, wanted_title: str | None = None) -> tuple[list[tuple[int, str, str, list[str]]], list[str]]:
    runs = []
    warnings = []
    try:
        paths = sorted(log_dir.iterdir())
    except FileNotFoundError:
        return [], []
    except OSError as exc:
        return [], [f"Cannot read saved runs: {exc}"]
    for path in paths:
        if path.suffix != ".txt":
            continue
        try:
            if path.is_symlink() or not path.is_file():
                continue
            modified = path.stat().st_mtime_ns
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeError) as exc:
            warnings.append(f"Skipped unreadable snapshot {path.name}: {exc}")
            continue
        if (
            len(lines) < 5
            or not lines[0].startswith(f"{APP_NAME} ")
            or not lines[1].startswith("Title: ")
            or not lines[1][7:].strip()
            or re.fullmatch(rf"Saved: {_STAMP}", lines[2]) is None
            or lines[3] != ""
            or not any(line.strip() for line in lines[4:])
        ):
            warnings.append(f"Skipped malformed snapshot {path.name}.")
            continue
        title, body = lines[1][7:], lines[4:]
        if title == COMPARISON_TITLE or any(line.startswith(_COMPARISON_PREFIX) for line in body):
            continue
        # Validate whole bodies, but retain text only for the two selected runs.
        if wanted_title is None:
            runs.append((modified, path.name, title, []))
        elif title == wanted_title:
            runs.append((modified, path.name, title, body))
            runs.sort(key=lambda run: (run[0], run[1]))
            del runs[:-2]
    return runs, warnings


def available_comparisons(log_dir: Path) -> list[str]:
    """Return exact titles with at least one readable snapshot, alphabetically."""
    runs, _ = _saved_runs(log_dir)
    return sorted({title for _, _, title, _ in runs})


def _diagnostic_lines(title: str, lines: list[str]) -> list[str]:
    result = []
    for line in lines:
        if line.startswith("Saved session log: "):
            if result and result[-1] == "":
                result.pop()
            continue
        if _CLOCK_LINE.fullmatch(line):
            continue
        if title == "DNS lookup" and line.startswith(";; WHEN: "):
            continue
        if title == "HTTP check" and _HTTP_DATE.fullmatch(line):
            continue
        heading = _HEADING_CLOCK.fullmatch(line)
        result.append(heading[1] if heading else line)
    return result


def compare_saved_runs(log_dir: Path, title: str) -> list[str]:
    """Diff the newest two valid snapshots of one exact title, oldest first."""
    matches, warnings = _saved_runs(log_dir, title)
    summary = f"! {COMPARISON_TITLE}: check warnings" if warnings or len(matches) < 2 else f"✓ {COMPARISON_TITLE}: complete"
    lines = [summary, "", f"{_COMPARISON_PREFIX}{title}", ""]
    if not matches:
        lines.append(f"No saved runs found for {title}. Run the diagnostic first.")
    elif len(matches) == 1:
        lines += [f"Saved run: {matches[0][1]}", "Only one saved run found. Run this diagnostic again to compare."]
    else:
        older, newer = matches[-2:]
        lines += [f"Older: {older[1]}", f"Newer: {newer[1]}", ""]
        diff = list(difflib.unified_diff(
            _diagnostic_lines(title, older[3]), _diagnostic_lines(title, newer[3]),
            fromfile=older[1], tofile=newer[1], lineterm="",
        ))
        lines += diff or ["No diagnostic changes (snapshot metadata and known clock/date lines ignored)."]
    if warnings:
        lines += ["", *warnings]
    return lines
