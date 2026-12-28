"""Structured diagnostic status helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

DiagnosticStatus = Literal["ok", "warn", "error"]

_ERROR_WORDS = (
    "failed",
    "fail",
    "error",
    "timeout",
    "timed out",
    "unreachable",
    "not found",
    "missing",
    "denied",
)
_WARN_WORDS = ("warn", "weak", "hidden", "unknown", "no default")


@dataclass(frozen=True, slots=True)
class DiagnosticResult:
    title: str
    status: DiagnosticStatus
    lines: list[str]

    def summary(self) -> str:
        if self.status == "error":
            return f"✗ {self.title}: needs attention"
        if self.status == "warn":
            return f"! {self.title}: check warnings"
        return f"✓ {self.title}: complete"

    def as_display_lines(self, *highlights: str) -> list[str]:
        if self.lines and self.lines[0].startswith(("✓ ", "! ", "✗ ")):
            return self.lines
        return [self.summary(), *highlights, "", "== Details ==", *self.lines]


def infer_status(lines: list[str]) -> DiagnosticStatus:
    if lines and lines[0].startswith("✗ "):
        return "error"
    if lines and lines[0].startswith("! "):
        return "warn"
    if lines and lines[0].startswith("✓ "):
        return "ok"
    joined = "\n".join(lines).lower()
    if any(word in joined for word in _ERROR_WORDS):
        return "error"
    if any(word in joined for word in _WARN_WORDS):
        return "warn"
    return "ok"


def diagnostic_from_lines(title: str, lines: list[str]) -> DiagnosticResult:
    return DiagnosticResult(title=title, status=infer_status(lines), lines=lines)
