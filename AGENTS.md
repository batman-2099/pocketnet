# Repository Guidelines

## Project Overview

PocketNet TUI is a Python curses network-diagnostics app for Raspberry Pi/PocketTerm35 terminals. It keeps the runtime dependency-free except for Python's standard library and optional Linux networking tools.

## Architecture & Data Flow

- UI shell: `pocketnet/app.py`; diagnostics: `pocketnet/diagnostics.py`; wireless/mDNS helpers: `pocketnet/wireless.py`; Bluetooth helpers: `pocketnet/bluetooth.py`; config/command/result helpers live in dedicated small modules.
- Entry flow: `pocketnet` console script or `python3 pocketnet.py` -> `pocketnet.cli.main()`; no args opens curses via `pocketnet.app.main()`, while `--check ...` runs non-interactive smoke checks.
- UI flow: key input selects a menu action -> action prompts if needed -> `start_task()` runs a worker thread -> diagnostic function returns `list[str]` -> `summarize_result_lines()` and `display_lines()` shape output -> `draw()` renders curses panels.
- Long-running live tools (`ping`, `tcpdump`, `bluetoothctl`) use `subprocess.Popen`, `self.current_proc`, and `self.stop_event`; `x` stops active processes.
- State is held on `PocketNetApp` (`target`, DNS host/server, ports, URL, CIDR, `output_density`, `menu_category`, `busy`, `status`, `output_lines`) and guarded with `self.lock` when worker threads update UI state.
- Config is loaded from `~/.config/pocketnet/config.json` by `load_config()` with PocketTerm35 defaults.

## Key Directories

- `pocketnet/`: importable package; `app.py` is the curses UI, while diagnostics, wireless, Bluetooth, config, command execution, safety constants, result status, and CLI live in focused modules.
- `tests/`: pytest coverage for exported behavior, safety limits, menu order, and compact PocketTerm35 UI helpers.
- Project root: packaging (`pyproject.toml`), installer (`install.sh`), direct runner (`run_local.sh`, `pocketnet.py`), user docs (`README.md`).

## Development Commands

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e .
python3 -m pytest
```

Run locally without installing:

```bash
python3 pocketnet.py
# or
./run_local.sh
```

Install on a Pi/PocketTerm35:

```bash
chmod +x install.sh
./install.sh
```

Optional capability grant for scanner/capture tools:

```bash
POCKETNET_GRANT_CAPS=1 ./install.sh
```

No lint tool is configured in `pyproject.toml`; use pytest as the current repository gate.

## Code Conventions & Common Patterns

- Python 3.10+, standard library only for runtime code. Do not add third-party runtime dependencies casually.
- Diagnostic helpers return display-ready `list[str]`; prefer friendly error sections over uncaught tracebacks.
- Check optional commands with `command_exists()` and run them through `run_cmd()` unless streaming output is required.
- Keep safety limits explicit: TCP checks cap parsed ports, LAN scan refuses broader than `/24`, HTTP check accepts only `http://` and `https://`.
- Preserve password handling: show masked command text for Wi-Fi joins and avoid writing secrets into PocketNet output.
- Menu labels in `PocketNetApp.menu` are workflow-ordered and displayed through collapsible category groups; update `MENU_CATEGORIES`, `QUICK_SHORTCUTS`, and `COMPACT_LABELS` when adding or renaming menu items.
- UI changes should respect PocketTerm35 compact terminals: `80x24`/smaller triggers compact mode, large text mode handles terminals around `64` columns or `20` rows after font increases, output defaults to summary, all output lines should truncate instead of wrapping, and the footer should preserve scroll position hints.
- Prefer picker flows over free-text prompts on the handheld keyboard; keep recent target/ports/CIDR/density/category and menu visibility/expanded groups persisted through `~/.config/pocketnet/config.json`.
- Background UI work uses `start_task()` plus `threading.Thread`; update `busy`, `status`, `output_lines`, and `scroll` consistently under `self.lock`.

## Important Files

- `pocketnet/app.py`: curses UI state machine, live-process orchestration, rendering, prompts, `PocketNetApp`, `main()`.
- `pocketnet/diagnostics.py`, `pocketnet/wireless.py`, `pocketnet/bluetooth.py`: display-line diagnostic helpers grouped by subsystem.
- `pocketnet/commands.py`, `pocketnet/config.py`, `pocketnet/results.py`, `pocketnet/safety.py`, `pocketnet/updates.py`, `pocketnet/serial_terminal.py`, `pocketnet/cli.py`: shared command runner, config validation, structured summaries, safety constants, git-pull restart helper, stdlib serial terminal helpers, and smoke CLI.
- `pocketnet/__init__.py`: public API re-exports used by tests and package consumers.
- `pocketnet.py`: direct executable shim for `python3 pocketnet.py` and installer-created launcher.
- `pyproject.toml`: setuptools metadata, `requires-python >=3.10`, `pocketnet = "pocketnet.cli:main"`, pytest paths.
- `install.sh`: apt package install, full working-tree copy to `~/.local/share/pocketnet` including `.git` for self-update, `~/.local/bin/pocketnet` launcher, persistent PocketTerm35 console font service, NetworkManager/serial/Bluetooth/NetBird permissions, optional capabilities, tty1 autostart.
- `README.md`: user-facing install/run instructions and feature list.

## Runtime/Tooling Preferences

- Required runtime: Python `>=3.10`; package build backend is `setuptools.build_meta`.
- Runtime dependencies are external commands when available: `ip`, `ping`, `tracepath`/`traceroute`, `iw`, `nmcli`, `iperf3`, `ethtool`, `tcpdump`, `bluetoothctl`, `speedtest-cli`, `netbird`, `ttyd`, `getcap`/`setcap`, and related Raspberry Pi OS tools. Serial terminal support uses Python stdlib `termios`/`select` and Linux device permissions.
- Installer assumes Debian/Raspberry Pi style systems with `apt-get` when installing tools; it skips package installation if `apt-get` or privilege is unavailable.
- Console entry point is `pocketnet`; development imports should use `import pocketnet` or explicit symbols from the focused `pocketnet.*` modules.

## Testing & QA

- Test framework: pytest, configured by `pyproject.toml` with `testpaths = ["tests"]` and `pythonpath = ["."]`.
- Run all tests with `python3 -m pytest`.
- Existing tests cover exported package metadata, port parsing and safety bounds, friendly TCP/HTTP errors, menu ordering, compact-mode detection, config overrides/persistence helpers, quick shortcuts, density filtering, summary-first output, line truncation, footer range labels, and installer capability opt-in.
- For curses behavior, follow `tests/test_pocketterm35_ui.py`: use lightweight dummy screen objects and pure helpers where possible instead of launching an interactive curses session.
- Add tests for changed behavior, especially safety limits, menu/category invariants, and user-facing error messages.