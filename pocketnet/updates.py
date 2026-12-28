"""Self-update helpers for PocketNet."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import Callable

from .commands import run_cmd
from .diagnostics import now_stamp, section


_SOURCE_REQUIRED = "No PocketNet source tree found. Run PocketNet from a trusted git clone for maintenance."


def repository_root(start: Path | None = None) -> Path | None:
    """Only the source tree directly containing this package can maintain it."""
    path = (start or Path(__file__)).resolve()
    package = path if path.is_dir() else path.parent
    root = package.parent
    markers = ("pocketnet/updates.py", "pocketnet.py", "pyproject.toml", "install.sh")
    if package.name == "pocketnet" and all((root / marker).is_file() for marker in markers):
        return root
    return None


def current_restart_argv() -> list[str]:
    # Python preserves -m, interpreter flags, script paths and application args.
    return [sys.executable, *sys.orig_argv[1:]]


def git_pull(repo_root: Path | None = None, timeout: int = 120) -> tuple[int, list[str]]:
    """Run git pull in the application repository and return display-ready output."""
    root = repo_root or repository_root()
    lines = [f"Update at {now_stamp()}"]
    if root is None:
        return 128, lines + section("Error") + [_SOURCE_REQUIRED]
    lines.append(f"Repository: {root}")
    if not (root / ".git").exists():
        lines += section("Error")
        lines.append("No .git directory was found in the PocketNet install folder.")
        lines.append("Reinstall from a git clone so the Update menu can run git pull.")
        return 128, lines
    lines += section("Command")
    lines.append("git pull")
    proc = run_cmd(["git", "-C", str(root), "--git-dir=.git", "pull"], timeout=timeout)

    lines += section("Output")
    lines.extend(proc.output.splitlines() or [f"No output. rc={proc.returncode}"])
    return proc.returncode, lines


def run_install_script_interactive(repo_root: Path | None = None) -> int:
    """Run install.sh attached to the real terminal so sudo/password prompts work."""
    root = repo_root or repository_root()
    if root is None:
        print(_SOURCE_REQUIRED)
        return 127
    script = root / "install.sh"
    if not script.is_file():
        print(f"install.sh was not found at {script}.")
        return 127
    return subprocess.call([str(script)], cwd=root)


REBOOT_COMMANDS = (("systemctl", "reboot"), ("sudo", "reboot"), ("reboot",))


def request_reboot(popen: Callable[[list[str]], subprocess.Popen] = subprocess.Popen) -> tuple[bool, str]:
    """Ask the OS to reboot; a spawned process alone is not an accepted request."""
    failures: list[str] = []
    for command in REBOOT_COMMANDS:
        label = " ".join(command)
        try:
            process = popen(list(command))
            rc = process.wait()
            if rc == 0:
                return True, label
            failures.append(f"{label} exited with status {rc}")
        except OSError as exc:
            failures.append(f"{label} failed: {exc}")
    return False, "; ".join(failures)


def restart_process() -> None:
    os.execv(sys.executable, current_restart_argv())
