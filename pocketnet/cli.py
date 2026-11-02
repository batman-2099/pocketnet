"""Non-interactive smoke-check CLI plus default curses entry point."""

from __future__ import annotations

import argparse
from collections.abc import Callable, Sequence

from .diagnostics import collect_dashboard, initial_dashboard_lines, installed_tools, quick_check
from .app import main as curses_main
from .config import load_config

CheckFunc = Callable[[argparse.Namespace], list[str]]


def _check_tools(_args: argparse.Namespace) -> list[str]:
    return installed_tools()


def _check_quick(args: argparse.Namespace) -> list[str]:
    return quick_check(args.target)


def _check_dashboard(_args: argparse.Namespace) -> list[str]:
    return collect_dashboard()


def _check_config(_args: argparse.Namespace) -> list[str]:
    config = load_config()
    lines = ["PocketNet config"]
    for key in sorted(config):
        lines.append(f"{key}: {config[key]}")
    return lines


def _check_startup(args: argparse.Namespace) -> list[str]:
    return initial_dashboard_lines(args.target)


CHECKS: dict[str, CheckFunc] = {
    "tools": _check_tools,
    "quick": _check_quick,
    "dashboard": _check_dashboard,
    "config": _check_config,
    "startup": _check_startup,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="PocketNet TUI")
    parser.add_argument(
        "--check",
        choices=sorted(CHECKS),
        help="run one non-interactive smoke check and print display lines",
    )
    parser.add_argument("--target", default="1.1.1.1", help="target for quick/startup checks")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.check:
        curses_main()
        return 0
    lines = CHECKS[args.check](args)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
