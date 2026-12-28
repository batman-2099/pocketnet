"""Command execution helpers for PocketNet."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import os
import shutil
import signal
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


def cancellation_requested() -> bool:
    event = _stop_event.get()
    return event is not None and event.is_set()


def command_exists(name: str) -> bool:
    return shutil.which(name) is not None


def command_path(name: str) -> str | None:
    return shutil.which(name)


def run_cmd(cmd: Sequence[str], timeout: int = 10, *, input_text: str | None = None) -> CmdResult:
    stop_event = _stop_event.get()
    if stop_event is not None and stop_event.is_set():
        return CmdResult(130, "Command cancelled")
    try:
        with subprocess.Popen(
            list(cmd), stdin=subprocess.PIPE if input_text is not None else None,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
            errors="replace", start_new_session=True,
        ) as proc:
            try:
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    cancelled = cancellation_requested()
                    if cancelled or remaining <= 0:
                        break
                    try:
                        output, _ = proc.communicate(
                            input=input_text,
                            timeout=min(0.1, remaining) if stop_event is not None else remaining,
                        )
                        return CmdResult(proc.returncode, output.rstrip())
                    except subprocess.TimeoutExpired:
                        # communicate retains pending input across timeout retries.
                        input_text = None

                grace_end = time.monotonic() + 0.5
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    output, _ = proc.communicate(timeout=0.5)
                except subprocess.TimeoutExpired:
                    output = None

                # EOF and a reaped leader don't rule out children with their own streams.
                try:
                    if output is not None:
                        os.killpg(proc.pid, 0)
                        time.sleep(max(0, grace_end - time.monotonic()))
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                if output is None:
                    try:
                        output, _ = proc.communicate(timeout=0.5)
                    except subprocess.TimeoutExpired as exc:
                        # A detached descendant may still hold a pipe: do not wait forever.
                        output = exc.output or b""
                if isinstance(output, bytes):
                    output = output.decode(errors="replace")
                message = "Command cancelled" if cancelled else f"Timed out after {timeout}s"
                return CmdResult(130 if cancelled else 124, (output.rstrip() + "\n" + message).strip())
            finally:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
    except FileNotFoundError:
        return CmdResult(127, f"Command not found: {cmd[0]}")
