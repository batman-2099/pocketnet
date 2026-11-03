"""Command execution helpers for PocketNet."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import shutil
import subprocess
from threading import Event
import time
from typing import Sequence


@dataclass(frozen=True, slots=True)
class CmdResult:
    returncode: int
    output: str


_stop_event: ContextVar[Event | None] = ContextVar("command_stop_event", default=None)


@contextmanager
def cancellation_scope(stop_event: Event):
    """Make commands in this context cancellable without changing their API."""
    token = _stop_event.set(stop_event)
    try:
        yield
    finally:
        _stop_event.reset(token)


class CommandRunner:
    """Small injectable wrapper around shell commands used by diagnostics."""

    def exists(self, name: str) -> bool:
        return shutil.which(name) is not None

    def path(self, name: str) -> str | None:
        return shutil.which(name)

    def run(self, cmd: Sequence[str], timeout: int = 10, *, input_text: str | None = None) -> CmdResult:
        try:
            stop_event = _stop_event.get()
            if stop_event is not None:
                if stop_event.is_set():
                    return CmdResult(130, "Command cancelled")
                with subprocess.Popen(
                    list(cmd), stdin=subprocess.PIPE if input_text is not None else None,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
                ) as proc:
                    deadline = time.monotonic() + timeout
                    try:
                        while not stop_event.is_set():
                            remaining = deadline - time.monotonic()
                            if remaining <= 0:
                                break
                            try:
                                output, _ = proc.communicate(input=input_text, timeout=min(0.1, remaining))
                                return CmdResult(proc.returncode, output.rstrip())
                            except subprocess.TimeoutExpired:
                                # communicate retains pending input across timeout retries.
                                input_text = None
                        cancelled = stop_event.is_set()
                        proc.terminate()
                        try:
                            output, _ = proc.communicate(timeout=0.5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            output, _ = proc.communicate()
                        message = "Command cancelled" if cancelled else f"Timed out after {timeout}s"
                        return CmdResult(130 if cancelled else 124, (output.rstrip() + "\n" + message).strip())
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.communicate()
            proc = subprocess.run(
                list(cmd),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=timeout,
                input=input_text,
                check=False,
            )
            return CmdResult(proc.returncode, proc.stdout.rstrip())
        except FileNotFoundError:
            return CmdResult(127, f"Command not found: {cmd[0]}")
        except subprocess.TimeoutExpired as exc:
            out = exc.stdout.decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            return CmdResult(124, (out.rstrip() + f"\nTimed out after {timeout}s").strip())


DEFAULT_RUNNER = CommandRunner()


def command_exists(name: str) -> bool:
    return DEFAULT_RUNNER.exists(name)


def command_path(name: str) -> str | None:
    return DEFAULT_RUNNER.path(name)


def run_cmd(cmd: Sequence[str], timeout: int = 10, *, input_text: str | None = None) -> CmdResult:
    return DEFAULT_RUNNER.run(cmd, timeout, input_text=input_text)
