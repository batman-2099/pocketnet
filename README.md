# PocketNet TUI

Version: 1.10.0

A compact terminal user interface for network diagnostics on the Waveshare PocketTerm35 / Raspberry Pi 5 running Raspberry Pi OS 64-bit.

The app uses Python's built-in `curses` module and common Linux networking tools. It uses curses colors when the terminal supports them and falls back cleanly on monochrome terminals. It does not require a desktop environment or third-party Python packages.

## Features

- Quick connectivity check: gateway, target ping, DNS sanity, route
- Interface/IP dashboard
- Ping test
- Continuous ping that runs until stopped with `x`
- DNS lookup
- Traceroute/tracepath wrapper
- TCP connect checks for small authorized port lists
- HTTP/HTTPS status check
- IPv4 LAN sweep limited to `/24` or smaller
- Wi-Fi/link status
- Live `wavemon` SSID scanner
- Saveable SSID list with color-coded signal percentages
- Join Wi-Fi manually from the Join Wi-Fi menu
- Select a network from SSID list and join it directly
- Speedtest-cli internet bandwidth test
- Full curses color UI for header, menu, prompts, status bar, borders, sections, warnings, errors, and OK-style results
- Installer can authorize the current user for NetworkManager Wi-Fi management
- Tool availability check
- Save results to `~/pocketnet_logs`

## Install on the PocketTerm35

Copy this folder to the Pi, then run:

```bash
cd pocketnet_tui
chmod +x install.sh
./install.sh
```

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
sudo apt install traceroute iputils-tracepath wavemon iw dnsutils net-tools network-manager speedtest-cli libcap2-bin
```

For the best Wi-Fi join/select experience, enable NetworkManager:

```bash
sudo systemctl enable --now NetworkManager
```


### NetworkManager authorization for Join Wi-Fi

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
cd pocketnet_tui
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

For wavemon scanning without the CAP_NET_ADMIN error:

```bash
sudo setcap cap_net_admin=eip $(command -v wavemon)
getcap $(command -v wavemon)
```

## SSID list join flow

Choose **SSID list** and press `Enter`. PocketNet scans nearby networks and opens a picker.

Picker keys:

- `Up/Down` or `k/j`: move through SSIDs
- `Enter`: join the selected SSID using `nmcli`
- `r`: rescan
- `q` or `Esc`: return to the normal SSID list output

Hidden SSIDs are shown in the saveable text list, but are not selectable in the picker. Use **Join Wi-Fi** manually when you know the exact hidden SSID.


## Continuous ping

Choose **Continuous ping**, enter a target, and PocketNet will stream live ping output until you stop it.

```text
Continuous ping -> Enter -> Target -> press x to stop
```

This is useful for watching packet loss while moving around, changing Wi-Fi networks, testing NetBird, or checking whether a gateway stays reachable.

## Direct run without installing

```bash
python3 pocketnet.py
```

## Main keys

- `Up/Down` or `k/j`: move through tests
- `Enter`: run selected test
- `r`: repeat selected test using previous values
- `x`: stop Continuous ping
- `t`: set default target
- `s`: save current result
- `PgUp/PgDn`: scroll output
- `Home/End`: jump output
- `q`: quit

## Notes

Use this only on networks and systems you own or have permission to test. The LAN sweep is intentionally limited to `/24` or smaller, and TCP checks are capped per run to keep the tool friendly on a handheld terminal. The Speedtest feature contacts public test servers and may use significant data.
