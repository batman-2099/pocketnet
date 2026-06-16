"""Command execution helpers for PocketNet."""

from __future__ import annotations

from dataclasses import dataclass
import shutil
import subprocess
from typing import Sequence


@dataclass(frozen=True, slots=True)
class CmdResult:
    returncode: int
    output: str


class CommandRunner:
    """Small injectable wrapper around shell commands used by diagnostics."""

    def exists(self, name: str) -> bool:
        return shutil.which(name) is not None

    def path(self, name: str) -> str | None:
        return shutil.which(name)

    def run(self, cmd: Sequence[str], timeout: int = 10) -> CmdResult:
        try:
            proc = subprocess.run(
                list(cmd),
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


DEFAULT_RUNNER = CommandRunner()


def command_exists(name: str) -> bool:
    return DEFAULT_RUNNER.exists(name)


def command_path(name: str) -> str | None:
    return DEFAULT_RUNNER.path(name)


def run_cmd(cmd: Sequence[str], timeout: int = 10) -> CmdResult:
    return DEFAULT_RUNNER.run(cmd, timeout)
