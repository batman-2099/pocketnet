# Repository Guidelines

## Project Overview

PocketNet TUI is a keyboard-driven network diagnostic tool for Raspberry Pi, PocketTerm35 and Linux terminals. Keep the Python runtime standard-library-only and the curses UI usable on small screens.

## Architecture & Data Flow

- `pocketnet`, `python3 -m pocketnet` and `pocketnet.py` enter `pocketnet.cli.main()`. `--check` prints results without curses; otherwise `app.main()` starts `PocketNetApp`. The public `pocketnet.main` is the **curses** entry point, not the CLI dispatcher.
- `pocketnet/app.py` owns prompts, selection, preferences, output and scrolling. A menu action collects input, then calls `start_task()`. Backends return display-ready `list[str]`; picker scans also return selectable records. Keep full results for snapshots; `display_lines()` filters by density before `draw()`.
- Use the existing worker thread and `busy` guard. Publish results under `self.lock`, reset scroll and clear busy state in `finally`. Propagate `cancellation_scope(stop_event)` into executor jobs with a fresh `copy_context()` per submission.
- Live sessions own timing, cancellation and cleanup. For example, `diagnostics.ethernet_link_sample()` reads once; `PocketNetApp.start_link_monitor()` tracks changes and saves the final result. Keep streams interruptible, reap owned processes and bound the quit wait. SSH and reinstall need a real terminal; restore serial settings on exit.

## Key Directories

- `pocketnet/`: application and diagnostic backends. `tests/`: pytest suites and isolated device fixtures.
- `assets/screenshots/`: sanitized terminal captures for `README.md`.
- `~/.config/pocketnet/config.json` and `~/pocketnet_logs/`: private local settings, snapshots and support bundles. Never commit them.

## Development Commands

Run from the repository root:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e . pytest
python3 -m pip wheel --no-deps -w dist .  # optional package build
python3 -m pytest tests/test_pocketterm35_ui.py
python3 -m pytest
python3 -m pocketnet --check startup
python3 -m pocketnet                     # m: menu, Enter: run, q: quit
bash -n install.sh && bash -n uninstall.sh && bash -n run_local.sh
```

`./run_local.sh` forwards CLI arguments from any working directory. Other checks: `config`, `tools`, `dashboard`, `quick --target 1.1.1.1`. Read the output: completed checks return zero even for failed diagnostics. No lint, formatting or type-check command is configured.

## Code Conventions & Common Patterns

- Use four spaces, type hints, `snake_case`, relative imports and small module-level helpers. Reuse `commands.command_exists()` and `run_cmd(argv, timeout=...)`. `CmdResult` carries merged output and a return code: 127 missing, 124 timeout, 130 cancelled.
- Return actionable messages for invalid input, missing tools and permission failures. Set `DiagnosticResult(title, status, lines).as_display_lines()` from actual outcomes (`ok`, `warn`, `error`). Keyword inference is a fallback for unmarked lists; SSIDs and tool text can mislead it.
- Validate before expanding ranges or starting work. Preserve `safety.py` limits: 96 unique TCP ports in 1–65535, IPv4 `/24` or narrower, 254 hosts maximum, HTTP(S) only. Only test authorized targets.
- Pass Wi-Fi secrets to `nmcli --ask` via stdin, never argv or logs. Redact URL userinfo, queries and fragments from HTTP output. Keep support ZIPs `0600` and exclude config, URL history and profiles.
- For menu edits, align `PocketNetApp.menu`, `MENU_CATEGORIES`, `QUICK_SHORTCUTS`, `COMPACT_LABELS` and `tests/test_menu_order.py`. Preserve Esc/Ctrl-C/Ctrl-G cancellation and typed reinstall/reboot confirmations.
- Add settings to `config.py`’s `DEFAULT_CONFIG`, `normalize_config()` and the UI load/save path. Only known keys persist. Preserve malformed-file fallback and atomic replacement. Validate profile collections as a whole and save the candidate before changing live state.

## Important Files

- `pocketnet/diagnostics.py`, `wireless.py`, `bluetooth.py`: diagnostic logic and parsers. Keep curses out of these modules. Preserve public exports in `pocketnet/__init__.py`.
- `pocketnet/profiles.py`: validated test inputs stored as JSON text in `network_profiles`. `pocketnet/comparison.py`: compares the two newest valid snapshots by exact title. Preserve snapshot headers when changing logging.
- `pocketnet/updates.py`, `install.sh`, `uninstall.sh`: preserve `.git` for updates, local edits and backups. Never auto-reset a checkout. Only `uninstall.sh --system` removes PocketNet services and policy.
- Update `README.md` for user-visible changes. Before commit or push, bump and synchronize `pocketnet/config.py:VERSION`, `pyproject.toml` and `README.md`. `tests/test_core_behaviors.py` compares package and runtime versions dynamically.

## Runtime/Tooling Preferences

Use Linux, Python 3.10+, curses, venv, pip and setuptools. Install pytest explicitly. Missing optional commands such as `iw`, `nmcli` or `ethtool` should affect only their features.

`install.sh` provisions Debian/Raspberry Pi OS, not a development environment. Never run it as test setup. Keep SSH, ttyd, NetworkManager permissions, capture capabilities and tty1 autostart opt-in. New ttyd services require SSH and run unprivileged on loopback.

## Testing & QA

- Run affected pytest files first, then the suite and a relevant smoke check for behavior changes. `.github/workflows/test.yml` runs pytest on Ubuntu with Python 3.10–3.12. No coverage threshold is configured. Test changed behavior, boundaries and failures.
- `tests/conftest.py` isolates `HOME` and default CIDR discovery, not network or subprocess access. Patch dependencies where looked up, e.g. `monkeypatch.setattr("pocketnet.diagnostics.run_cmd", fake_run)`. Stub privileged operations; reuse `tests/test_safety.py` and `tests/test_uninstall.py` fixtures.
- Reuse `DummyScreen` and `PromptScreen` in `tests/test_pocketterm35_ui.py`; see `tests/test_workflows.py` for multi-step actions. Check real curses at 80×24 and 64×20 for summary-first output, truncation and scroll hints. Headless tests cannot prove hardware access or readability.
