# Repository Guidelines

## Project Overview

PocketNet TUI is a Python curses network-diagnostics application for Raspberry Pi/PocketTerm35 and Linux terminals. Keep the Python runtime standard-library-only; optional Linux commands provide networking, wireless, Bluetooth, capture, and remote-access features.

## Architecture & Data Flow

- Entry points (`pocketnet`, `python3 -m pocketnet`, `pocketnet.py`) converge on `pocketnet.cli.main()`. No arguments opens `curses.wrapper`; `--check` dispatches a noninteractive diagnostic.
- `pocketnet/app.py` owns curses rendering, menu actions, prompts, configuration-backed state, worker threads, and live sessions. Put diagnostic logic in `diagnostics.py`, Wi-Fi helpers in `wireless.py`, and Bluetooth helpers in `bluetooth.py`.
- Typical flow: menu action → optional prompt → `start_task()` → backend returns display-ready `list[str]` → `summarize_result_lines()` → density filtering in `display_lines()` → `draw()`. `results.py` supplies `DiagnosticResult` for summaries; backend returns are not uniformly structured objects. Picker scans may return both display lines and selectable records.
- `commands.py` provides module-level `command_exists()` and `run_cmd()` returning `CmdResult(returncode, output)`. Use argument lists, explicit timeouts, and merged stdout/stderr; missing commands return 127, timeouts 124, and cancelled commands 130. Captured commands own a process group for timeout/cancellation cleanup. UI workers enter `cancellation_scope(stop_event)`; propagate that context into executor tasks.
- `PocketNetApp` holds selection, targets, output, scroll, status, and preferences. Tasks use a daemon thread and reject concurrent work via `busy`; publish output under `self.lock` and always clean up state in `finally`. Live tools use `current_proc` and `stop_event`. Cancellation stops owned subprocesses; platform DNS/socket calls may take longer to return.
- Serial interaction and terminal handoffs remain in the UI. Serial uses 8N1 without hardware flow control, restores prior port settings, and bypasses diagnostic density filtering while active. SSH/reinstall leave curses for interactive input; `updates.py` handles git pull, interactive installer execution, restart, and reboot helpers.

## Key Directories

- `pocketnet/`: importable application and focused backend/helper modules.
- `tests/`: pytest behavior, safety, CLI/configuration, maintenance, and headless curses tests.
- `.github/workflows/`: CI test matrix.
- Runtime data: preferences in `~/.config/pocketnet/config.json`; session logs/support bundles in `~/pocketnet_logs`. Treat logs and bundles as potentially sensitive network information.

## Development Commands

Run from the repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e . pytest
python3 -m pytest
python3 -m pytest tests/test_pocketterm35_ui.py

python3 pocketnet.py                 # interactive curses
python3 -m pocketnet                # equivalent module entry
./run_local.sh                      # forwards CLI arguments; works outside the root too
python3 -m pocketnet --check startup # noninteractive startup smoke
python3 -m pocketnet --check tools
python3 -m pocketnet --check quick --target 1.1.1.1
```

- Packaging uses `setuptools.build_meta`; editable installation is the development workflow. No separate repository build script, lint, formatter, or type-check command is configured.
- Install pytest explicitly in a fresh environment; packaging declares no test extra.
- Other checks are `config` and `dashboard`. Network/tool checks depend on the host; CLI exit status is normally zero even when displayed diagnostics report failures. Inspect output rather than treating exit status as a health verdict.
- `./install.sh` provisions a device, not a development sandbox. It can install apt packages, change services/groups/polkit, enable tty1 autostart, and replace `~/.local/share/pocketnet`; do not run it as routine verification.

## Code Conventions & Common Patterns

- Follow existing four-space indentation, type annotations, `snake_case` functions, relative imports, and small module-level helpers. Reuse command/config/result helpers rather than adding parallel abstractions.
- Diagnostics return friendly display lines for expected invalid input, unavailable tools, permissions, and timeouts. Set explicit status through `DiagnosticResult` from actual outcomes; do not infer success from arbitrary tool output or SSIDs. Keyword inference remains only for compatibility with unmarked display lists.
- Preserve safety bounds in `safety.py`: valid TCP ports 1–65535, at most 96 unique ports, IPv4 LAN scans no broader than `/24` and at most 254 hosts, HTTP/HTTPS URLs only. Validate before expanding ranges or starting work.
- Keep Wi-Fi credentials out of displayed commands and logs; supply them to `nmcli --ask` through stdin, never process arguments. NetworkManager may persist connection secrets; privileged tracing or configured sudo I/O auditing can still observe input. Preserve typed confirmations for reinstall and reboot.
- Use `start_task()` for ordinary background diagnostics and existing stop/process cleanup patterns for live tools. Update `busy`, `status`, `output_lines`, and `scroll` consistently; do not put interactive password prompts in captured-output workers.
- Menu changes must keep `PocketNetApp.menu`, `MENU_CATEGORIES`, `QUICK_SHORTCUTS`, `COMPACT_LABELS`, and relevant tests aligned. Prefer pickers on the handheld keyboard; preserve Esc/Ctrl-C/Ctrl-G cancellation.
- Preserve compact behavior at 80×24 and smaller, large-text behavior around 64 columns or 20 rows, summary-first output, truncation rather than wrapping, and footer scroll-range hints.
- Add persisted settings to `config.py` defaults/validation and the UI load/save path. Config loading tolerates missing/malformed JSON and invalid UTF-8; saving atomically replaces the file. Do not assume every accepted string is semantically validated.
- Before commit/push, increment the version and synchronize `pocketnet/config.py`, `pyproject.toml`, and `README.md`. The metadata-consistency test in `tests/test_core_behaviors.py` avoids another hard-coded release number.

## Important Files

- `pocketnet/cli.py`, `pocketnet/__main__.py`, `pocketnet.py`: CLI dispatch and launch shims.
- `pocketnet/app.py`: UI state machine, prompts, rendering, live-process orchestration.
- `pocketnet/diagnostics.py`, `pocketnet/wireless.py`, `pocketnet/bluetooth.py`: subsystem diagnostics and parsers.
- `pocketnet/commands.py`, `pocketnet/results.py`, `pocketnet/safety.py`: subprocess results, display summaries, safety limits.
- `pocketnet/config.py`: runtime version, defaults, menu constants, JSON persistence, size-mode helpers.
- `pocketnet/serial_terminal.py`: stdlib device discovery and termios setup/restore; always restore/close serial resources.
- `pocketnet/updates.py`: repository discovery, git pull, installer/restart/reboot operations. Updates need preserved `.git` metadata and do not automatically stash/reset changes.
- `pocketnet/__init__.py`: public re-exports from owning modules; package-level `main` is the curses entry, not CLI dispatch. Preserve existing public names when reorganizing internals.
- `pyproject.toml`, `.github/workflows/test.yml`: package metadata, pytest configuration, CI.
- `install.sh`, `README.md`: device provisioning and user-facing setup/features; update documentation when behavior changes.

## Runtime/Tooling Preferences

- Python ≥3.10, pip/venv, setuptools; no third-party Python runtime dependencies declared. CI tests Ubuntu with Python 3.10, 3.11, and 3.12.
- Target Linux/curses. Optional commands include `ip`, `ping`, `tracepath`/`traceroute`, `nmcli`, `iw`, `iperf3`, `ethtool`, `tcpdump`, `bluetoothctl`, `speedtest-cli`, `netbird`, and `ttyd`; detect availability and report useful setup guidance.
- The Debian/Raspberry Pi installer stages the tree including `.git` into `~/.local/share/pocketnet`, excludes environments/caches, refuses dirty/divergent installed Git, and creates `~/.local/bin/pocketnet`. Successful replacement retains and reports the previous tree as `pocketnet.backup.*`; users review/remove backups manually. New user directories receive target-user ownership under sudo without recursively changing existing parents. NetBird requires separate installation. Group changes require a new login or reboot. tty1 autostart is initially opt-in (`POCKETNET_AUTOSTART=1`); reinstall preserves disablement.
- Packet-capture capabilities remain opt-in: `POCKETNET_GRANT_CAPS=1 ./install.sh`. Only run scans/capture on authorized networks.
- SSH server installation/activation requires `POCKETNET_SSH=1` or ttyd opt-in. ttyd setup (`POCKETNET_TTYD=1`) creates an unprivileged loopback-only service using localhost SSH authentication, without basic-auth credentials. Remote access requires an SSH tunnel or HTTPS proxy; distribution packages replace unverified binary downloads. Existing units are preserved with migration warnings and need manual review. NetworkManager polkit authorization requires `POCKETNET_NETWORKMANAGER_PERMISSIONS=1` and applies only to active local `netdev` sessions; existing rules are not silently removed.

## Testing & QA

- Use plain pytest functions and existing `monkeypatch`, `tmp_path`, `capsys`, and parametrized cases. No coverage threshold is configured; add behavior/boundary regression coverage for changed contracts rather than new test infrastructure.
- Core coverage includes parsing/safety limits, friendly errors, CLI/config persistence, public exports/version, maintenance helpers, menu ordering, prompt cancellation, confirmations, themes, and compact display behavior.
- For curses logic, reuse `DummyScreen`/`PromptScreen` in `tests/test_pocketterm35_ui.py`. `tests/conftest.py` isolates `HOME` and default CIDR discovery before app construction. Patch functions at their lookup site, usually `pocketnet.app`.
- Mock destructive/device boundaries. Some tests run real local Python/shell/git processes; git integration skips when Git is unavailable. Installer tests source functions with isolated homes and stub privileged commands; they do not prove real systemd/polkit deployment.
- Run `python3 -m pytest` and a relevant noninteractive smoke check after behavioral changes. Headless tests do not prove real curses rendering, live networking, permissions, or PocketTerm35 readability; exercise the actual terminal/device when changing those surfaces.
