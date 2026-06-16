"""Self-update helpers for PocketNet."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from .diagnostics import now_stamp, section


def repository_root(start: Path | None = None) -> Path:
    path = (start or Path(__file__)).resolve()
    for candidate in (path, *path.parents):
        if (candidate / ".git").exists():
            return candidate
    return Path(__file__).resolve().parents[1]


def current_restart_argv() -> list[str]:
    return [sys.executable, *sys.argv]


def git_pull(repo_root: Path | None = None, timeout: int = 120) -> tuple[int, list[str]]:
    """Run git pull in the application repository and return display-ready output."""
    root = repo_root or repository_root()
    lines = [f"Update at {now_stamp()}", f"Repository: {root}"]
    if not (root / ".git").exists():
        lines += section("Error")
        lines.append("No .git directory was found in the PocketNet install folder.")
        lines.append("Reinstall from a git clone so the Update menu can run git pull.")
        return 128, lines
    lines += section("Command")
    lines.append("git pull")
    try:
        proc = subprocess.run(
            ["git", "pull"],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        lines += section("Error")
        lines.append("git command not found.")
        return 127, lines
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout if isinstance(exc.stdout, str) else ""
        lines += section("Output")
        lines.extend(out.splitlines() or [f"Timed out after {timeout}s"])
        return 124, lines

    lines += section("Output")
    lines.extend(proc.stdout.rstrip().splitlines() or [f"No output. rc={proc.returncode}"])
    return proc.returncode, lines


def restart_process() -> None:
    os.execv(sys.executable, current_restart_argv())
