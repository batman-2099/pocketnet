<p>
  <img src="assets/logo.svg" width="112" height="112" alt="PocketNet logo: a terminal prompt connected to three network nodes.">
</p>

# PocketNet TUI

Version: 1.25.54

Network diagnostics in a keyboard-driven terminal interface, designed for the Waveshare PocketTerm35 and Raspberry Pi 5 running Raspberry Pi OS 64-bit. PocketNet also runs in Linux terminals without a desktop environment.

Use it to check connectivity, inspect Wi-Fi and Ethernet, troubleshoot local devices, and compare diagnostic runs. The Python runtime uses only the standard library; individual features call optional Linux tools.

[Screenshots](#screenshots) · [Getting started](#getting-started) · [Usage](#usage) · [Security and privacy](#security-and-privacy) · [Contributing](#contributing) · [License](#license)

## Features

- **Connectivity:** gateway and WAN checks, DNS, ping, trace routes, bounded TCP port checks, and HTTP/HTTPS status.
- **Local networks:** IPv4 LAN discovery with selectable hosts, reverse DNS, and per-host TCP checks.
- **Wireless:** Wi-Fi status, SSID selection and joining, live signal history, and Bluetooth scanning.
- **Performance and links:** Speedtest, iperf3, Ethernet diagnostics, live link transitions, and error/drop-counter changes.
- **Device access:** an interactive SSH handoff, USB/TTL serial terminal, NetBird controls, and an optional loopback-only web terminal.
- **Repeatable troubleshooting:** saved results, comparison of the latest two runs, named test profiles, health checks, and support exports.
- **Handheld-friendly display:** a live clock and target bar, collapsible tool groups, contextual shortcuts, summary-first results and adjustable density. The default theme uses a dark background and turquoise highlights on 256-color terminals. Choose **System → Themes** for other palettes.

## Screenshots

Captured from 80×24 curses sessions using the default 256-color theme. The host, network settings, Wi-Fi measurements and DNS responses are sample data.

**Dashboard and keyboard-driven menu**

![PocketNet dashboard at 80 columns by 24 rows, with the Network menu expanded and keyboard shortcuts along the footer.](assets/screenshots/dashboard-80x24.png)

**Live Wi-Fi signal**

![PocketNet Wi-Fi monitor showing 30 readings for Workshop, a current signal of 78%, and a graph with a dip to 42%.](assets/screenshots/signal-80x24.png)

<details>
<summary>View a completed DNS lookup</summary>

![PocketNet DNS results for example.com showing a sample IPv4 answer, query time and scroll range.](assets/screenshots/dns-lookup-80x24.png)

</details>

## Requirements

- Linux with Python **3.10 or newer** and `curses` support.
- A terminal; `80×24` and smaller layouts are supported, with large-text adaptations around `64` columns or `20` rows.
- Git for clone-based installation and the in-app Update action.
- Optional system tools for their corresponding diagnostics. **Tool check** lists availability; missing tools do not prevent the rest of the app from starting.

The device installer targets Debian/Raspberry Pi OS with `apt`. On other Linux distributions, run from source and install the tools you need through your distribution's package manager.

## Getting started

### Run from source

This starts PocketNet without running the system-provisioning installer:

```bash
git clone https://github.com/batman-2099/pocketnet.git
cd pocketnet
python3 -m pocketnet
```

Open the menu with `m`, select **Quick check**, and press `Enter`. Press `?` for help or `q` to quit. Diagnostics may contact external hosts; use only networks and systems you are authorized to test.

For a noninteractive startup check:

```bash
python3 -m pocketnet --check startup
```

`python3 pocketnet.py` and `./run_local.sh` are alternative entry points. The shell launcher forwards CLI arguments and works when invoked from outside the repository.

All launch modes append `/usr/local/sbin`, `/usr/sbin`, and `/sbin` to the existing command search path, so installed administration tools such as `iw` are found even when the login environment omits those directories.

### Install on a PocketTerm35 or Raspberry Pi

> [!IMPORTANT]
> Read [install.sh](install.sh) before running it. It installs system packages, changes service/group settings, and configures the console font. This is device provisioning, not a development-environment setup command.

From the cloned repository:

```bash
./install.sh
pocketnet
```

The installer places the application in `~/.local/share/pocketnet` and its launcher in `~/.local/bin`. If your shell cannot find `pocketnet`, open a new terminal or run:

```bash
export PATH="$HOME/.local/bin:$PATH"
```

From a Git checkout, the installer copies tracked working-tree files and `.git` for updates. Untracked files are not installed. Without Git metadata, the installer excludes common local credentials, configuration, logs, environments and build artifacts. Use a trusted, clean source tree. Linked Git worktrees are not supported as installation sources.

The installer refuses unsafe symlink destinations and dirty or divergent installed Git checkouts. Reconcile local changes before reinstalling. Failed promotion restores the previous tree. Successful replacement keeps it as `~/.local/share/pocketnet.backup.*`, including any installed-only ignored files. Review and remove old backups manually.

### Optional system tools

| Capability | Tools |
| --- | --- |
| Interfaces, routes, connectivity | `ip`, `ping`, `tracepath` or `traceroute` |
| DNS | `dig` and other distribution DNS utilities |
| Wi-Fi | NetworkManager/`nmcli`, `iw` |
| Throughput and Ethernet | `speedtest-cli`, `iperf3`, `ethtool` |
| mDNS capture | `tcpdump` |
| Bluetooth | BlueZ/`bluetoothctl` |
| Remote access | `ssh`; optional `ttyd` |
| VPN controls | `netbird` installed and configured separately |

An SSH **client** is installed by the device installer. Server installation/activation requires an explicit opt-in; see below. Serial access uses Python's standard library, and the installer adds the installation user to `dialout` where available.

## Usage

### Main controls

| Key | Action |
| --- | --- |
| `m` | Show or hide the menu |
| `↑` / `↓` or `k` / `j` | Move through visible menu items |
| `Tab` | Cycle menu categories |
| `Enter` | Run the selected action |
| `1`–`8` | Select Quick check, Dashboard, Ping, DNS, Status, SSID list, NetBird or Tools. Press `Enter` to run. |
| `t` | Set the default target |
| `r` | Repeat the last diagnostic with its captured inputs, never a Wi-Fi join, service change or export |
| `x` | Request cancellation or stop a live tool |
| `v` | Cycle summary, normal, and verbose output |
| `s` | Save the current result |
| `c` / `p` | Compare saved runs / manage test profiles |
| `PgUp` / `PgDn`, `Home` / `End` | Scroll results |
| `?` / `F1` | Context-sensitive help; use `F1` inside text/password prompts |
| `q` | Quit |

Prompts accept Unicode text and support Esc/Ctrl-C cancellation, including while prompt help is open. Cancelled diagnostic snapshots are marked partial. Cancellation and timeouts stop captured commands' process groups; platform DNS resolution and socket calls may take longer to return.

Serial sessions use 8N1 without hardware flow control, restore prior port settings on exit, and show current output independently of diagnostic density. PocketNet remembers the device and baud rate only after the port opens. Exit serial with Esc or Ctrl-].

### Common workflows

- **Startup:** the dashboard reads local interface, route, resolver and available Wi-Fi link information without probing external hosts or scanning. Unknown values stay unknown. Press `1`, then `Enter` to start a Quick check.
- **Continuous ping:** choose **Ping**, enter a target, then enter `c` instead of a count. Stop with `x`.
- **Wi-Fi:** choose **SSID list**. Use `Enter` to join, `m` to monitor signal without joining, `r` to rescan, or `q`/Esc to return. Scanning and monitoring can use `iw` alone; joining requires `nmcli`. Multiple WLAN devices trigger a device picker. Hidden SSIDs appear in text results; enter their exact name through **Wi-Fi Join** and choose **Hidden** under **Network visibility**. Monitoring searches all parsed APs even when the text scan limits displayed rows. Missing readings are unavailable, not zero.
- **Signal:** monitor the current connection or press `m` on a selected SSID. The graph shows the last 30 polls, newest on the right. `?` means unavailable; `0` is a valid reading. Low, average and high cover the whole session. Narrow panes show text history instead. Press `x` to stop and save a text summary.
- **LAN scan:** select a discovered host and press `Enter` for TCP checks or `d` for reverse DNS. Use `r` to rescan and `q`/Esc to return.
- **Link monitor:** choose **Network → Link monitor**, then a wired adapter. Watch link/speed/duplex transitions and counter deltas; `x` stops and saves the final snapshot. Counter decreases are shown as resets, and missing readings remain unknown.
- **Compare runs:** choose **System → Compare runs** or press `c`. The latest two readable snapshots are compared, ignoring known timestamp metadata but retaining meaningful differences in targets, status, counters, and timings.
- **Profiles:** choose **System → Profiles** or press `p` to save, load, or delete named target, port, CIDR, URL, and DNS settings. Loading a profile does not connect to or reconfigure a network. Overwrite/delete require confirmation; failed saves leave live settings unchanged.
- **Health and Export:** inspect system/tool/service status with **Health**. **Export** creates a ZIP containing the current view and dashboard, tools, health, Wi-Fi, NetBird, and ttyd snapshots. Review the [privacy guidance](#security-and-privacy) before sharing it.

### Noninteractive checks

```bash
python3 -m pocketnet --check startup
python3 -m pocketnet --check tools
python3 -m pocketnet --check config
python3 -m pocketnet --check dashboard
python3 -m pocketnet --check quick --target 1.1.1.1
```

Network checks depend on the host and available tools. A zero exit status does **not** mean every displayed diagnostic passed; inspect the output. The config check reports the setting count, not private values.

DNS checks distinguish response status (including NXDOMAIN/SERVFAIL) from tool execution success. An unavailable supplemental `resolvectl` query produces a warning rather than overriding successful primary resolution. Kernel-route checks resolve hostname targets to numeric addresses.

## Configuration and saved data

| Location | Contents |
| --- | --- |
| `~/.config/pocketnet/config.json` | Preferences, recent inputs, and named network profiles |
| `~/pocketnet_logs` | Saved diagnostic snapshots and support ZIPs |
| `~/.config/pocketnet/autostart` | Presence enables the installed tty1 autostart launcher |

Settings are saved atomically. Invalid JSON or UTF-8 falls back to defaults; a failed save keeps the previous configuration. For the complete defaults, see [pocketnet/config.py](pocketnet/config.py).

Output density defaults to `normal`; saved choices are preserved. Choose **System → Themes** for default, dark, contrast, or mono colors. Compact mode keeps DNS answers and response errors above the raw output. When `v Details` appears, press `v` to expand the results. Long lines are truncated rather than wrapped. The footer shows the visible line range.

To override layout detection, set `compact_mode` or `large_text_mode` to `true` or `false` in the config; use `"auto"` to restore automatic behavior. Large-text layout does not change the terminal's font itself.

## Installer opt-ins

Run these from the repository checkout. Group changes require a new login or reboot. Existing services, permission rules, and group memberships are not automatically removed when an opt-in is absent.

| Opt-in | Effect |
| --- | --- |
| `POCKETNET_SSH=1 ./install.sh` | Install and enable the SSH server |
| `POCKETNET_NETWORKMANAGER_PERMISSIONS=1 ./install.sh` | Grant active local `netdev` sessions NetworkManager control |
| `POCKETNET_GRANT_CAPS=1 ./install.sh` | Grant `tcpdump` packet-capture capabilities |
| `POCKETNET_AUTOSTART=1 ./install.sh` | Enable delayed tty1 startup on a fresh installation |
| `POCKETNET_TTYD=1 ./install.sh` | Configure loopback-only ttyd; also opt in to the SSH server |

### Wi-Fi authorization

If joining reports **Not authorized to control networking**, the NetworkManager opt-in can authorize active local sessions. It installs `/etc/polkit-1/rules.d/49-pocketnet-networkmanager.rules` and adds the user to `netdev`. Check membership with `groups` after logging in again.

The rule grants **all NetworkManager actions** to those sessions, not just PocketNet operations. Existing rules are preserved and may be broader; review them manually. Remote sessions need administrator-configured authorization. Prefer targeted permissions over running the whole app as root.

### Console autostart

Autostart is off by default. Reinstall preserves an existing disabled state. After installation, create `~/.config/pocketnet/autostart` to enable it or remove that flag to disable it. The launcher defaults to a 12-second delay, configurable through `POCKETNET_BOOT_DELAY`. Incomplete legacy shell-startup blocks are preserved with a warning.

### Web terminal

New ttyd units run as the installation user on **`127.0.0.1:7681`** and require a local account's SSH login. They contain no basic-auth web password and retain normal SSH host-key verification. The installer uses the distribution's ttyd package rather than downloading an unverified binary.

After opting in, connect from another machine with an SSH tunnel:

```bash
ssh -L 7681:127.0.0.1:7681 user@device
```

Replace `user@device` with your device's SSH account and host, then open `http://127.0.0.1:7681` on the client. An HTTPS reverse proxy with WebSocket support is another option.

> [!WARNING]
> Do not expose ttyd's unencrypted HTTP port directly. Browser traffic includes the SSH password entered in the web terminal. The old `POCKETNET_TTYD_BIND_IP` and `POCKETNET_TTYD_PASSWORD` options no longer configure new services.

**Older deployments need manual migration.** Reinstall preserves existing ttyd units. Before exposing one, stop it and review `/etc/systemd/system/pocketnet-ttyd.service`: replace root execution with an unprivileged user, bind to loopback, remove `-c` credentials, and remove any `StrictHostKeyChecking=no` option. Rotate previously exposed passwords, reload systemd, and restart only after protected access is configured.

## Security and privacy

- **Authorized use only.** IPv4 LAN scans are limited to `/24` or smaller and at most 254 hosts. TCP checks accept at most 96 unique ports in the range 1–65535. HTTP checks accept only HTTP/HTTPS URLs.
- **Exports are sensitive.** New ZIPs are owner-readable/writable only (`0600`) and omit configuration, URL history, and profiles. They still contain network identifiers and diagnostic output. Inspect and redact them before sharing.
- **Keep local secrets out of Git.** Ignore rules cover dotenv files, common key/credential files, root-level `config.json`, copied `.config/pocketnet/` data, and `pocketnet_bundle_*.zip` exports. Dotenv example/sample/template files remain trackable and must contain placeholders only. Ignore rules do not remove files already tracked or erase Git history.
- **URL redaction is not complete anonymization.** HTTP output removes userinfo, queries, and fragments; hostnames and paths remain visible. Exact URLs remain in private local configuration for reuse. Do not share that file or assume old logs/bundles/screenshots were retroactively sanitized.
- **Wi-Fi passwords are sent through stdin**, not process arguments. Control characters are rejected by the line-based prompt protocol. NetworkManager may save connection secrets; privileged tracing or configured sudo I/O auditing can still observe input. PocketNet profiles do not store Wi-Fi passwords. The current `nmcli --ask` path is not a general multi-prompt conversation: saved credentials may be reused, and authorization or additional secret prompts require separate NetworkManager setup. Verify credential replacement and authorization behavior on your target system.
- **External services see requests.** Speedtest contacts public test servers and may transfer significant data. If the `speedtest` client requires first-time consent, run it in a terminal to review its terms. PocketNet does not accept them for you. Other diagnostics contact the targets you choose.
- **Provisioning changes the device.** Review SSH authentication/firewall settings, packet-capture capabilities, and NetworkManager policy before enabling them. Bluetooth scanning powers/unblocks the adapter but does not change pairing or discoverability settings.

## Updates and maintenance

Update and Reinstall require the PocketNet source tree containing the running package. A standalone wheel installation cannot use an enclosing project's checkout.

- **Update** pulls from the installation's configured Git upstream and restarts after success. This executes upstream code; use a repository you trust. Local changes are not automatically stashed or reset.
- **Reinstall** leaves curses and runs `install.sh` interactively so privilege prompts have a real terminal. It requires typed confirmation.
- **Reboot** requires typed confirmation before requesting an OS reboot.

If an update is rejected, resolve the checkout's local changes or divergent history explicitly. Do not discard local work just to make an update succeed.

### Uninstall

Run from the repository, or use `~/.local/share/pocketnet/uninstall.sh`:

```bash
./uninstall.sh
```

Type `UNINSTALL` when prompted. This removes your command launcher, tty1 autostart helper/flag, and complete PocketNet autostart blocks from `.bashrc`. Settings, diagnostic logs, and existing backups are preserved. The installed tree is moved to a reported `pocketnet.backup.*` directory so local edits and ignored files are not lost; review and delete that backup yourself when no longer needed. A separate source checkout is untouched.

To also stop/remove the **machine-wide** PocketNet ttyd and console-font services and NetworkManager polkit rule:

```bash
./uninstall.sh --system
```

This affects all users and requests sudo when needed. Run it from a local terminal or SSH, not the web terminal it will stop. Without `--system`, those services and the policy remain installed. `--yes` skips the confirmation prompt; `--help` prints usage. Running through sudo still targets the invoking user's home.

Shared packages/services (including SSH, NetworkManager, and Bluetooth), group memberships, `tcpdump` capabilities, and the general `~/.local/bin` PATH entry remain unchanged because other applications may rely on them. Malformed or externally symlinked shell-startup files are preserved with a manual-review warning. Exit already-running PocketNet sessions after uninstalling.

## Troubleshooting and support

| Symptom | First step |
| --- | --- |
| `pocketnet: command not found` | Open a new shell or add `~/.local/bin` to `PATH` |
| A diagnostic tool is missing | Run **Tool check** or `python3 -m pocketnet --check tools` |
| Wi-Fi Join is unauthorized | Review [Wi-Fi authorization](#wi-fi-authorization) and log in again after group changes |
| Serial or capture access is denied | Check `dialout` membership or the packet-capture opt-in |
| Results appear cut off | Scroll the output, change density with `v`, or hide the menu with `m` |
| Old web-terminal settings remain | Follow the manual migration guidance under [Web terminal](#web-terminal) |

For bugs and feature requests, open a [GitHub issue](https://github.com/batman-2099/pocketnet/issues). Include the PocketNet version, OS/Python version, terminal dimensions, reproduction steps, and expected versus actual behavior. Include only reviewed, redacted output—never passwords, tokens, private configuration, or unreviewed support bundles. Do not post sensitive vulnerability details in a public issue.

## Contributing

Maintained by [@batman-2099](https://github.com/batman-2099). Bug reports, documentation improvements, and focused pull requests are welcome.

From the repository root, create an isolated development environment:

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e . pytest
python3 -m pytest
python3 -m pocketnet --check startup
bash -n install.sh && bash -n uninstall.sh && bash -n run_local.sh
```

Keep the Python runtime standard-library-only. Add behavioral regression coverage for changed contracts, preserve safety limits, and do not run the device installer as routine test setup. For terminal changes, exercise the actual curses interface at small terminal sizes; headless tests do not prove device readability or real hardware permissions.

The [CI workflow](.github/workflows/test.yml) tests Python 3.10, 3.11, and 3.12 on Ubuntu. See [AGENTS.md](AGENTS.md) for repository architecture, development commands, and conventions.

## License

[MIT](LICENSE). Copyright © 2026 batman-2099.
