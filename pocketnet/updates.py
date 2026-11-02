"""Self-update helpers for PocketNet."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
from typing import Callable

from .commands import run_cmd
from .diagnostics import now_stamp, section


def repository_root(start: Path | None = None) -> Path:
    path = (start or Path(__file__)).resolve()
    for candidate in (path, *path.parents):
        if (candidate / ".git").exists():
            return candidate
    return Path(__file__).resolve().parents[1]


def current_restart_argv() -> list[str]:
    # Python preserves -m, interpreter flags, script paths and application args.
    return [sys.executable, *sys.orig_argv[1:]]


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
    proc = run_cmd(["git", "-C", str(root), "pull"], timeout=timeout)

    lines += section("Output")
    lines.extend(proc.output.splitlines() or [f"No output. rc={proc.returncode}"])
    return proc.returncode, lines


def run_install_script(repo_root: Path | None = None, timeout: int = 600) -> tuple[int, list[str]]:
    """Run install.sh from the application repository and return display-ready output."""
    root = repo_root or repository_root()
    script = root / "install.sh"
    lines = [f"Reinstall at {now_stamp()}", f"Repository: {root}"]
    if not script.exists():
        lines += section("Error")
        lines.append(f"install.sh was not found at {script}.")
        return 127, lines
    lines += section("Command")
    lines.append(str(script))
    try:
        proc = subprocess.run(
            [str(script)],
            cwd=root,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", errors="replace")
        lines += section("Output")
        lines.extend(out.splitlines() or [f"Timed out after {timeout}s"])
        return 124, lines

    lines += section("Output")
    lines.extend(proc.stdout.rstrip().splitlines() or [f"No output. rc={proc.returncode}"])
    return proc.returncode, lines


def run_install_script_interactive(repo_root: Path | None = None) -> int:
    """Run install.sh attached to the real terminal so sudo/password prompts work."""
    root = repo_root or repository_root()
    script = root / "install.sh"
    if not script.exists():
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
