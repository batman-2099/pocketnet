"""Self-update helpers for PocketNet."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from .diagnostics import now_stamp, section


def repository_root() -> Path:
    return Path(__file__).resolve().parents[1]


def current_restart_argv() -> list[str]:
    return [sys.executable, *sys.argv]


def git_pull(repo_root: Path | None = None, timeout: int = 120) -> tuple[int, list[str]]:
    """Run git pull in the application repository and return display-ready output."""
    root = repo_root or repository_root()
    lines = [f"Update at {now_stamp()}", f"Repository: {root}"]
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
