# PocketNet TUI

Version: 1.25.42

A compact terminal user interface for network diagnostics on the Waveshare PocketTerm35 / Raspberry Pi 5 running Raspberry Pi OS 64-bit.

The app uses Python's built-in `curses` module and common Linux networking tools. It uses curses colors when the terminal supports them and falls back cleanly on monochrome terminals. It does not require a desktop environment or third-party Python packages.

## Features

- Quick connectivity check: gateway, target ping, DNS sanity, route
- Interface/IP dashboard
- Ping test
- Ping supports a fixed count or `c` for continuous live output stopped with `x`
- DNS lookup
- Traceroute/tracepath wrapper
- TCP connect checks for small authorized port lists
- HTTP/HTTPS status check
- IPv4 LAN scan limited to `/24` or smaller, with selectable discovered IPs for TCP port checks and reverse DNS lookups
- Wi-Fi status
- Live color-coded Wi-Fi signal-strength history graph, newest sample first, keeping the six most recent samples
- Saveable SSID list with color-coded signal percentages
- Manual Wi-Fi joining from the Wi-Fi Join menu
- Select a network from SSID list and join it directly
- Speedtest-cli internet bandwidth test
- iperf3 client bandwidth test against a chosen server
- ethtool link diagnostics for Ethernet adapters and negotiated link state
- Live Ethernet link/speed/duplex monitoring with error/drop-counter deltas and recent link transitions
- Wi-Fi status includes parsed `iw dev <iface> link` summaries with BSSID and bitrate details
- NetBird status/up/down/toggle controls when the NetBird CLI is installed
- Live mDNS traffic view using `tcpdump` on UDP/5353
- Bluetooth adapter status plus live scanning using BlueZ `bluetoothctl`
- Built-in serial terminal for USB/TTL adapters, with device and baud pickers
- Optional ttyd web terminal on port 7681, installed from the distribution package only; new services run as the installation user and retain localhost SSH login
- Existing ttyd service settings are preserved on reinstall and must be reviewed manually if created by an older installer
- Restrained terminal palette: neutral chrome, a highlighted selection, and semantic warning/error/result colors
- Scrollable menu for small handheld terminal sizes
- Friendly validation for bad TCP port lists and unsupported HTTP URL schemes
- Installer can authorize the current user for NetworkManager Wi-Fi management
- Installer can configure helper capabilities for `tcpdump`
- Installer adds the current user to `dialout` for serial adapters
- Optional delayed autostart on tty1 console logins
- PocketTerm35 compact mode auto-detected for `80x24` / smaller terminals
- Dashboard-first startup with summary-first results and severity icons
- Collapsible workflow menu with an instant toggle, compact labels, and quick number shortcuts for handheld use
- Color themes under System -> Themes: default, dark, contrast, mono
- Output density toggle: summary, normal, verbose
- Line truncation with `…` instead of wrapping on narrow screens
- Footer line-range indicator for scroll position
- Pickers for common targets, TCP port sets, NetBird actions, SSIDs, and LAN scan hosts
- Compare the latest two saved snapshots of a diagnostic, ignoring known timestamp metadata
- Named network test profiles for target, ports, CIDR, URL, and DNS settings
- Context-sensitive keyboard help with `?`/`F1`; text/password prompts use `F1`
- Esc/Ctrl-C cancellation for selected task prompts
- Update menu item runs `git pull` in the app repository and restarts PocketNet on success
- Reinstall menu item leaves the TUI, runs `install.sh` interactively, then restarts PocketNet
- Reboot menu item asks for typed confirmation, then requests an OS reboot
- Export bundle writes zipped support snapshots to `~/pocketnet_logs`
- Health screen shows uptime, load, CPU temp, memory, disk usage, group/service state, and ttyd warnings
- SSH helper leaves the TUI for an interactive ssh session, then restarts PocketNet

## Install on the PocketTerm35

Install from a git clone so the in-app **Update** menu has `.git` metadata available:

```bash
git clone https://github.com/batman-2099/pocketnet.git
cd pocketnet
chmod +x install.sh
./install.sh
```

The installer stages a replacement in `~/.local/share/pocketnet`, retaining `.git` for **Update** while excluding local virtual environments and caches. It refuses to overwrite a dirty or divergent installed Git checkout and restores the previous tree if promotion fails. Reconcile installed changes before reinstalling from another checkout; linked Git worktrees are not supported as installation sources.

Console autostart is off on a fresh installation unless you run `POCKETNET_AUTOSTART=1 ./install.sh`. Reinstall preserves an existing disabled state. To enable it afterward, create `~/.config/pocketnet/autostart`; remove that file to disable it. Incomplete legacy `.bashrc` blocks are preserved with a warning rather than deleted.

Run it:

```bash
pocketnet
```

If `pocketnet` is not found after install:

```bash
export PATH="$HOME/.local/bin:$PATH"
pocketnet
```

## Optional packages

The app works with the standard Python library. These packages improve diagnostics if they are not already installed:

```bash
sudo apt update
sudo apt install traceroute iputils-tracepath iw dnsutils net-tools network-manager speedtest-cli iperf3 ethtool tcpdump bluez bluetooth openssh-client openssh-server libcap2-bin rfkill
```

For the best Wi-Fi join/select experience, enable NetworkManager:

```bash
sudo systemctl enable --now NetworkManager
```


### NetworkManager authorization for Wi-Fi Join

`nmcli` may fail with this error when your normal user is not allowed to manage networking:

```text
Error: Failed to add/activate new connection: Not authorized to control networking.
```

The updated `install.sh` fixes this by:

1. adding your user to the `netdev` group
2. installing `/etc/polkit-1/rules.d/49-pocketnet-networkmanager.rules`
3. allowing members of `netdev` to control NetworkManager through `nmcli`

Run the installer again:

```bash
cd pocketnet
./install.sh
```

Then reboot, or fully log out and back in, so the new group membership is active:

```bash
sudo reboot
```

You can verify it after reboot with:

```bash
groups
```

The output should include `netdev`.

Temporary workaround for Wi-Fi joining only:

```bash
sudo pocketnet
```

Security note: PocketNet masks Wi-Fi passwords in its own output, but NetworkManager/nmcli may still receive the password as a command argument while connecting. Use PocketNet only on trusted local systems, and avoid saving connection output from other tools while joining networks.

### Optional web terminal

ttyd setup is opt-in. Choose a specific local/VPN bind address and a strong, unique web password; wildcard addresses and the old placeholder credential are rejected:

```bash
read -r -p "Web terminal bind IP: " POCKETNET_TTYD_BIND_IP
read -r -s -p "Web password: " POCKETNET_TTYD_PASSWORD; printf '\n'
export POCKETNET_TTYD_BIND_IP POCKETNET_TTYD_PASSWORD
POCKETNET_TTYD=1 ./install.sh
unset POCKETNET_TTYD_PASSWORD
```

The generated service accepts web user `pt`, then asks for a local SSH account. SSH uses normal host-key verification. Passwords must use letters, digits, or `_@+=.,:-` so they are safe in the systemd command. The installer uses the distribution's `ttyd` package and does not download unverified executables.

**HTTP is not encrypted.** Use a trusted VPN or a TLS proxy; do not expose the service directly to an untrusted network. Existing units are deliberately not overwritten: inspect `/etc/systemd/system/pocketnet-ttyd.service` for old root execution, placeholder credentials, and disabled host-key checks before exposing it.

PocketNet redacts ttyd credential flags from captured status output; other local process-inspection tools may still expose command arguments. The service file is private, so Health may ask an administrator to inspect its settings rather than reading them as an unprivileged user.

The NetworkManager polkit rule still authorizes all NetworkManager actions for `netdev` members. Review this broad grant for your deployment; narrowing it requires validating the required operations on the target OS.

### Packet-capture permissions

mDNS traffic uses `tcpdump` to capture UDP/5353 multicast packets. This is a system-wide capability, so the installer does not grant it unless you opt in:

```bash
POCKETNET_GRANT_CAPS=1 ./install.sh
```

Without that opt-in, PocketNet will show the manual fix or temporary `sudo pocketnet` workaround when packet capture needs extra permission.

## SSID list join flow

Choose **SSID list** and press `Enter`. PocketNet scans nearby networks and opens a picker.

Picker keys:

- `Up/Down` or `k/j`: move through SSIDs
- `Enter`: join the selected SSID using `nmcli`
- `m`: monitor the selected SSID/BSSID signal over time without joining
- `r`: rescan
- `q` or `Esc`: return to the normal SSID list output

If multiple WLAN devices are present, PocketNet opens a device picker before joining or monitoring.

Hidden SSIDs are shown in the saveable text list, but are not selectable in the picker. Use **Wi-Fi Join** manually when you know the exact hidden SSID.

## LAN scan host actions

After a LAN scan finds hosts, the picker supports:

- `Enter`: run TCP port checks against the selected host
- `d`: run reverse DNS on the selected host
- `r`: rescan the subnet
- `q` or `Esc`: return to the normal output

## Health and Export

- **Health** gives a support-oriented snapshot of tools, services, permissions, uptime, load, thermal state, memory, disk usage, and ttyd exposure.
- **Export** writes a zipped support bundle to `~/pocketnet_logs` containing the current view plus dashboard, tool check, health, Wi-Fi, NetBird, and ttyd snapshots.

## Ping

Choose **Ping**, enter a target, then enter a count or `c` for continuous output.

```text
Ping -> Enter -> Target -> Count or c -> press x to stop continuous mode
```

This is useful for watching packet loss while moving around, changing Wi-Fi networks, testing NetBird, or checking whether a gateway stays reachable.

## Direct run without installing

```bash
python3 pocketnet.py
```

## Development install and tests

PocketNet now includes standard Python packaging metadata while keeping the no-dependency runtime.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -e . pytest
python3 -m pytest
```

Non-interactive smoke checks are available for CI or terminal sessions without curses:

```bash
python3 -m pocketnet --check startup
python3 -m pocketnet --check config
python3 -m pocketnet --check tools
python3 -m pocketnet --check quick --target 1.1.1.1
```

The console entry point is:

```bash
pocketnet
```

The shell installer remains the recommended Raspberry Pi/PocketTerm setup path because it installs Linux diagnostic tools and configures optional permissions.

## PocketTerm35 screen optimization

PocketNet is tuned for the PocketTerm35's 3.5-inch 640×480 display. On terminals at `80x24` or smaller it automatically uses compact mode; on reduced row/column terminals from larger fonts it also enables large text mode:

- short compact menu labels and an adaptive narrow sidebar, leaving more room for results
- collapsible category menu with `m` to show/hide it instantly for full-width output
- dashboard-first startup
- summary-first output with `✓`, `!`, and `✗` status lines
- no wrapping: long command/output rows truncate with `…`
- compact header with target and output density
- separate status row with a right-aligned line range such as `Lines 12-31/90`; exit stays visible in the keyboard footer
- large text mode for terminals around `64` columns or `20` rows after increasing the real terminal font
- installer applies `/usr/share/consolefonts/Lat15-TerminusBold20x10.psf.gz` with a timeout and persists it with `pocketnet-console-font.service` for reboot
- pickers for common targets, port sets, NetBird actions, SSIDs, and LAN hosts
- SSID names first; narrow screens put selected network security/channel details below the list
- two-row prompts keep the field label and `Esc=cancel` visible while long input scrolls; passwords remain masked
- persisted recent target, ports, CIDR, density, and category
Handheld shortcuts:

- `Tab`: cycle menu categories
- `m`: show/hide the menu panel
- `1` Quick check
- `2` Dashboard
- `3` Ping
- `4` DNS lookup
- `5` Status
- `6` SSID list
- `7` NetBird
- `8` Tool check
- `v`: toggle output density between `summary`, `normal`, and `verbose`

Optional config file:

```json
{
  "compact_mode": "auto",
  "large_text_mode": "auto",
  "menu_category": "All",
  "menu_visible": false,
  "expanded_categories": "",
  "color_theme": "default",
  "output_density": "normal",
  "target": "1.1.1.1",
  "ports": "22,53,80,443",
  "serial_device": "",
  "serial_baud": "115200",
  "recent_targets": "[]",
  "recent_ports": "[]",
  "recent_urls": "[]",
  "recent_cidrs": "[]"
}
```

Output density defaults to `normal`. An explicitly saved `summary` or `verbose` preference is preserved; press `v` to cycle density.

Save it as:

```bash
mkdir -p ~/.config/pocketnet
nano ~/.config/pocketnet/config.json
```

Use `"compact_mode": true` to force compact mode, or `false` to force the wider layout.
Use `"large_text_mode": true` after increasing the console or terminal font if you want PocketNet to spend fewer rows on chrome and use the shortest footer/menu layout.

Settings are saved atomically; a failed write keeps the previous configuration. Invalid JSON or UTF-8 falls back to defaults. The former `profile` and `menu_style` keys had no effect and are no longer saved.

## Saved runs, profiles, and cable monitoring

- **Compare runs**: press `c` or choose **System → Compare runs**, then select a diagnostic. PocketNet compares its latest two readable snapshots in `~/pocketnet_logs`, showing removed (`-`) and added (`+`) lines. Known clock/date and saved-log metadata are ignored; targets, statuses, counters, and timings remain significant. One snapshot produces a request to run the diagnostic again. Comparisons are excluded from future comparison choices.
- **Profiles**: press `p` or choose **System → Profiles** to save current settings, load a named profile, or delete one. Profiles contain target, ports, CIDR, URL, DNS host, and DNS server, stored under `network_profiles` in the existing config. Loading does not connect to or reconfigure a network. Overwrite and delete require confirmation; a failed write leaves live settings unchanged. No Wi-Fi passwords are stored.
- **Link monitor**: choose **Network → Link monitor**, then a wired adapter. It samples `ethtool` and Linux sysfs counters, with a one-second pause between samples, and retains the ten latest link/speed/duplex transitions. Counter changes are relative to the previous sample; decreases are labeled as resets, and unavailable readings remain unknown. Press `x` to stop and save the final snapshot.
- **Context help**: press `?` or `F1` in the workspace, choice pickers, LAN/Wi-Fi pickers, or an active scan. Scroll with Up/Down and return with `q` or Esc; selection and results are preserved. In text/password prompts use `F1`, so `?` remains ordinary input. Serial sessions retain their native input and Esc/Ctrl-] exit keys without a modal help screen that could interrupt incoming data.

## Main keys

- `Up/Down` or `k/j`: move through visible menu/category items
- `Tab`: cycle menu category
- `1`-`8`: jump to common diagnostics
- `Enter`: run selected test
- `Update` menu item: run `git pull`, then restart the app when the pull succeeds
- `v`: toggle output density
- `r`: repeat the last diagnostic using its captured inputs, or run the selected action when no previous diagnostic exists
- `x`: request cancellation of active commands/live captures; platform DNS resolution and socket operations may finish only when their existing calls return
- `t`: set default target
- `s`: save current result
- `c`: compare saved runs of a diagnostic
- `p`: load, save, or delete network test profiles
- `?` or `F1`: context-sensitive keyboard help (`F1` only in text/password prompts)
- `PgUp/PgDn`: scroll output
- `Home/End`: jump output
- `q`: quit

## Notes

Use this only on networks and systems you own or have permission to test. The LAN scan is intentionally limited to `/24` or smaller, and TCP checks are capped per run to keep the tool friendly on a handheld terminal. Speedtest contacts public test servers and may use significant data. NetBird toggle refuses failed or ambiguous connection status; choose explicit up/down when the installed CLI's output is not recognized. Bluetooth scanning still powers/unblocks the adapter but does not change pairing or discoverability settings.
