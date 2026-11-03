#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_USER="${SUDO_USER:-$(id -un)}"
INSTALL_HOME="${HOME}"
if [ -n "${SUDO_USER:-}" ] && command -v getent >/dev/null 2>&1; then
  INSTALL_HOME="$(getent passwd "$SUDO_USER" | cut -d: -f6)"
fi

CONSOLE_FONT="/usr/share/consolefonts/Lat15-TerminusBold20x10.psf.gz"
SUDO_CMD=""
if [ "$(id -u)" -ne 0 ]; then
  if command -v sudo >/dev/null 2>&1; then
    SUDO_CMD="sudo"
  else
    echo "Some setup steps need root. Install sudo or re-run this installer as root."
    SUDO_CMD=""
  fi
fi

run_root() {
  if [ -n "$SUDO_CMD" ]; then
    $SUDO_CMD "$@"
  else
    "$@"
  fi
}

make_user_dir() {
  local directory="$1"
  [ -d "$directory" ] && return 0
  make_user_dir "$(dirname "$directory")"
  mkdir -- "$directory"
  if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    chown "$INSTALL_USER:" "$directory"
  fi
}

install_required_apps() {
  if ! command -v apt-get >/dev/null 2>&1; then
    echo "Package install skipped: apt-get was not found."
    return 0
  fi

  if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
    echo "Package install skipped: root/sudo is required."
    return 0
  fi

  echo "Installing PocketNet runtime tools..."
  run_root apt-get update

  local packages=(
    python3
    iproute2
    iputils-ping
    iputils-tracepath
    dnsutils
    traceroute
    curl
    iw
    wireless-tools
    network-manager
    speedtest-cli
    iperf3
    ethtool
    openssh-client
    tcpdump
    bluez
    bluetooth
    libcap2-bin
    usbutils
    net-tools
    rfkill
    polkitd
    pkexec
    kbd
    console-setup
  )
  if [ "${POCKETNET_SSH:-0}" = "1" ] || [ "${POCKETNET_TTYD:-0}" = "1" ]; then
    packages+=(openssh-server)
  else
    echo "SSH server setup skipped. Set POCKETNET_SSH=1 to opt in; existing SSH services are unchanged."
  fi

  if ! DEBIAN_FRONTEND=noninteractive run_root apt-get install -y "${packages[@]}"; then
    echo "Bulk package install had an issue. Retrying packages one at a time..."
    local pkg
    for pkg in "${packages[@]}"; do
      DEBIAN_FRONTEND=noninteractive run_root apt-get install -y "$pkg" || echo "Warning: could not install $pkg"
    done
  fi

  if command -v systemctl >/dev/null 2>&1; then
    if [ "${POCKETNET_SSH:-0}" = "1" ] || [ "${POCKETNET_TTYD:-0}" = "1" ]; then
      run_root systemctl enable --now ssh >/dev/null 2>&1 || true
    fi
    run_root systemctl enable --now NetworkManager >/dev/null 2>&1 || true
    run_root systemctl enable --now bluetooth >/dev/null 2>&1 || true
  fi

  if [ "${POCKETNET_GRANT_CAPS:-0}" = "1" ]; then
    if command -v tcpdump >/dev/null 2>&1 && command -v setcap >/dev/null 2>&1; then
      run_root setcap cap_net_raw,cap_net_admin=eip "$(command -v tcpdump)" >/dev/null 2>&1 || true
    fi
  else
    echo "Capability grants skipped. Set POCKETNET_GRANT_CAPS=1 to allow tcpdump mDNS capture without sudo."
  fi
}

install_ttyd_binary() {
  [ "${POCKETNET_TTYD:-0}" = "1" ] || return 0
  if command -v ttyd >/dev/null 2>&1; then
    return 0
  fi
  if command -v apt-get >/dev/null 2>&1 && { [ "$(id -u)" -eq 0 ] || [ -n "$SUDO_CMD" ]; }; then
    DEBIAN_FRONTEND=noninteractive run_root apt-get install -y ttyd || true
  fi
  if ! command -v ttyd >/dev/null 2>&1; then
    echo "Optional ttyd unavailable. Install ttyd from your distribution, then rerun with POCKETNET_TTYD=1."
  fi
}

setup_console_font() {
  if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
    echo "Console font setup skipped: root/sudo is required."
    return 0
  fi

  if ! command -v setfont >/dev/null 2>&1; then
    echo "Console font setup skipped: setfont was not found."
    return 0
  fi

  if [ ! -f "$CONSOLE_FONT" ]; then
    echo "Console font setup skipped: $CONSOLE_FONT was not found."
    return 0
  fi

  if [ -t 0 ] && [ "$(tty 2>/dev/null)" = "/dev/tty1" ] && command -v timeout >/dev/null 2>&1; then
    echo "Applying larger console font for current tty1 session..."
    run_root timeout 3s setfont "$CONSOLE_FONT" >/dev/null 2>&1 || echo "Warning: immediate setfont failed or timed out; persistent setup will apply after reboot."
  else
    echo "Immediate console font apply skipped; persistent setup will apply on tty1 after reboot."
  fi

  if command -v systemctl >/dev/null 2>&1; then
    local setfont_bin
    local service_tmp
    setfont_bin="$(command -v setfont)"
    service_tmp="$(mktemp)"
    cat > "$service_tmp" <<EOF
[Unit]
Description=PocketNet PocketTerm35 console font
After=local-fs.target

[Service]
Type=oneshot
ExecStart=/bin/sh -c '$setfont_bin $CONSOLE_FONT < /dev/tty1'
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
    if run_root install -m 0644 "$service_tmp" /etc/systemd/system/pocketnet-console-font.service; then
      run_root systemctl daemon-reload >/dev/null 2>&1 || true
      run_root systemctl enable pocketnet-console-font.service >/dev/null 2>&1 || true
      echo "Persistent console font service enabled: pocketnet-console-font.service"
    else
      echo "Warning: could not install persistent console font service."
    fi
    rm -f "$service_tmp"
  else
    echo "Persistent console font service skipped: systemctl was not found."
  fi
}

install_pocketnet() (
  local app_dir="$INSTALL_HOME/.local/share/pocketnet"
  local stage="" backup="" script_real app_real installed_head installed_status
  make_user_dir "$INSTALL_HOME/.local/bin"
  make_user_dir "$(dirname "$app_dir")"
  script_real="$(cd "$SCRIPT_DIR" && pwd -P)"
  app_real="$(realpath -m "$app_dir")"
  if [ -f "$SCRIPT_DIR/.git" ]; then
    echo "Install refused: use a full git clone, not a linked worktree." >&2
    return 1
  fi
  if [ -e "$app_dir/.git" ]; then
    installed_status="$(git -C "$app_dir" status --porcelain --untracked-files=all)"
    if [ -n "$installed_status" ]; then
      echo "Install refused: $app_dir has local changes. Commit or back them up first." >&2
      return 1
    fi
    installed_head="$(git -C "$app_dir" rev-parse HEAD)"
    if ! git -C "$SCRIPT_DIR" merge-base --is-ancestor "$installed_head" HEAD; then
      echo "Install refused: installed git history is not an ancestor of the source. Reconcile it first." >&2
      return 1
    fi
  fi
  if [ "$script_real" != "$app_real" ]; then
    stage="$(mktemp -d "${app_dir}.stage.XXXXXX")"
    trap 'if [ -n "$stage" ]; then rm -rf -- "$stage"; fi' EXIT
    # Keep full .git for Update, but omit local environments and generated caches.
    tar -C "$SCRIPT_DIR" --exclude=./.git --exclude=.venv --exclude=venv --exclude=__pycache__ \
      --exclude=.pytest_cache --exclude='*.pyc' -cf - . | tar -C "$stage" -xf -
    if [ -d "$SCRIPT_DIR/.git" ]; then cp -a "$SCRIPT_DIR/.git" "$stage/.git"; fi
    if [ -e "$app_dir" ]; then
      backup="$(mktemp -d "${app_dir}.backup.XXXXXX")"
      rmdir "$backup"
      mv -- "$app_dir" "$backup"
    fi
    if ! mv -- "$stage" "$app_dir"; then
      if [ -n "$backup" ]; then
        mv -- "$backup" "$app_dir" || echo "Restore failed; original install is safe at $backup" >&2
      fi
      return 1
    fi
    stage=""
    if [ -n "$backup" ]; then echo "Previous installation retained at $backup"; fi
  else
    echo "Install source is already $app_dir; skipping self-copy."
  fi
  cat > "$INSTALL_HOME/.local/bin/pocketnet" <<EOF
#!/usr/bin/env bash
exec python3 "$app_dir/pocketnet.py" "\$@"
EOF
  chmod +x "$INSTALL_HOME/.local/bin/pocketnet"

  if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    chown -R "$INSTALL_USER:" "$app_dir"
    chown "$INSTALL_USER:" "$INSTALL_HOME/.local/bin/pocketnet"
  fi

  case ":${PATH}:" in
    *":$INSTALL_HOME/.local/bin:"*) ;;
    *)
      BASHRC="$INSTALL_HOME/.bashrc"
      touch "$BASHRC"
      if ! grep -Fq 'export PATH="$HOME/.local/bin:$PATH"' "$BASHRC"; then
        printf '\nexport PATH="$HOME/.local/bin:$PATH"\n' >> "$BASHRC"
      fi
      if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
        chown "$INSTALL_USER:" "$BASHRC"
      fi
      ;;
  esac
)

setup_networkmanager_permissions() {
  local target_user="$1"
  local rules_dir="/etc/polkit-1/rules.d"
  local rules_file="$rules_dir/49-pocketnet-networkmanager.rules"

  if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
    echo "NetworkManager permission setup skipped: root/sudo is required; existing rules were not reviewed."
    return 0
  fi

  if run_root test -e "$rules_file"; then
    echo "Existing NetworkManager permission rule preserved: $rules_file"
    echo "SECURITY WARNING: existing NetworkManager grants remain unchanged and may allow remote/inactive sessions. Review or remove the rule manually; reinstall does not secure deployed rules." >&2
    return 0
  fi
  if [ "${POCKETNET_NETWORKMANAGER_PERMISSIONS:-0}" != "1" ]; then
    echo "NetworkManager permission grant skipped. Set POCKETNET_NETWORKMANAGER_PERMISSIONS=1 to allow active local netdev sessions."
    return 0
  fi

  echo "Setting up NetworkManager permissions for user: $target_user"

  if ! getent group netdev >/dev/null 2>&1; then
    run_root groupadd netdev
  fi

  run_root usermod -aG netdev "$target_user"

  run_root mkdir -p "$rules_dir"
  run_root tee "$rules_file" >/dev/null <<'RULEEOF'
// Allow active local netdev sessions to manage NetworkManager from PocketNet/nmcli.
// Created by PocketNet TUI install.sh.
polkit.addRule(function(action, subject) {
    if (action.id.indexOf("org.freedesktop.NetworkManager.") === 0 &&
        subject.local && subject.active && subject.isInGroup("netdev")) {
        return polkit.Result.YES;
    }
});
RULEEOF
  run_root chmod 0644 "$rules_file"

  if command -v systemctl >/dev/null 2>&1; then
    run_root systemctl reload polkit.service >/dev/null 2>&1 || run_root systemctl restart polkit.service >/dev/null 2>&1 || true
  fi

  echo "NetworkManager permission rule installed: $rules_file"
}


setup_bluetooth_permissions() {
  local target_user="$1"

  if command -v bluetoothctl >/dev/null 2>&1; then
    echo "Bluetooth tools detected. PocketNet will use BlueZ/bluetoothctl for Bluetooth scan/list controls."

    if getent group bluetooth >/dev/null 2>&1; then
      if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
        echo "Bluetooth group setup skipped: root/sudo is required."
      else
        run_root usermod -aG bluetooth "$target_user" || true
        echo "Added $target_user to existing bluetooth group. Log out/in or reboot before testing Bluetooth scanning."
      fi
    fi

    if command -v rfkill >/dev/null 2>&1; then
      run_root rfkill unblock bluetooth >/dev/null 2>&1 || true
    fi
  else
    echo "Bluetooth tools not found; bluetoothctl should be installed by the package step when apt is available."
  fi
}


setup_serial_permissions() {
  local target_user="$1"

  if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
    echo "Serial permission setup skipped: root/sudo is required."
    return 0
  fi

  if ! getent group dialout >/dev/null 2>&1; then
    run_root groupadd dialout || true
  fi
  if getent group dialout >/dev/null 2>&1; then
    run_root usermod -aG dialout "$target_user" || true
    echo "Added $target_user to dialout for USB serial adapters. Log out/in or reboot before opening serial devices."
  else
    echo "Warning: dialout group is unavailable; Serial may require manual permissions."
  fi
}

setup_netbird_permissions() {
  local target_user="$1"

  if command -v netbird >/dev/null 2>&1; then
    echo "NetBird CLI detected. PocketNet will show NetBird status/toggle controls."

    if getent group netbird >/dev/null 2>&1; then
      if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
        echo "NetBird group setup skipped: root/sudo is required."
      else
        run_root usermod -aG netbird "$target_user" || true
        echo "Added $target_user to existing netbird group. Log out/in or reboot before testing NetBird controls."
      fi
    fi

    if command -v systemctl >/dev/null 2>&1; then
      run_root systemctl enable --now netbird >/dev/null 2>&1 || true
    fi
  else
    echo "NetBird CLI not found; skipping NetBird setup. Install/configure NetBird separately if you want that menu item."
  fi
}

setup_ttyd_service() {
  if [ -e /etc/systemd/system/pocketnet-ttyd.service ]; then
    echo "Existing ttyd deployment preserved; review its user, bind address and credentials manually."
    echo "SECURITY WARNING: existing ttyd units may expose root sessions, HTTP on the network, or passwords in process arguments. They remain unchanged. Manually migrate to an unprivileged service bound only to 127.0.0.1, remove basic-auth credentials, and use an SSH tunnel or HTTPS reverse proxy. Rotate previously exposed passwords; reinstall does not secure deployed units." >&2
    return 0
  fi
  if [ "${POCKETNET_TTYD:-0}" != "1" ]; then
    echo "Web terminal skipped. Opt in with POCKETNET_TTYD=1 for loopback-only access through an SSH tunnel or HTTPS reverse proxy."
    return 0
  fi
  if ! command -v ttyd >/dev/null 2>&1 || ! command -v systemctl >/dev/null 2>&1; then
    echo "ttyd service setup skipped: install distribution ttyd and systemd first."
    return 0
  fi
  if [ "$(id -u)" -ne 0 ] && [ -z "$SUDO_CMD" ]; then
    echo "ttyd service setup skipped: root/sudo is required."
    return 0
  fi
  if [ "$INSTALL_USER" = root ]; then
    echo "ttyd setup refused: run the installer as the intended unprivileged user (sudo is supported)." >&2
    return 1
  fi
  local ttyd_bin service_tmp
  ttyd_bin="$(command -v ttyd)"
  service_tmp="$(mktemp)"
  cat > "$service_tmp" <<EOF
[Unit]
Description=PocketNet ttyd web terminal
After=network-online.target ssh.service
Wants=network-online.target
Requires=ssh.service

[Service]
Type=simple
User=$INSTALL_USER
WorkingDirectory=$INSTALL_HOME
Environment=TERM=xterm-256color
ExecStart=$ttyd_bin -W -p 7681 -i 127.0.0.1 /bin/bash -lc 'clear; echo "PocketNet Web Terminal"; echo; read -r -p "Username: " u; exec ssh -o PreferredAuthentications=password -o PubkeyAuthentication=no -- "\$\$u@localhost"'
Restart=on-failure
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
  if run_root install -m 0600 "$service_tmp" /etc/systemd/system/pocketnet-ttyd.service; then
    rm -f "$service_tmp"
    run_root systemctl daemon-reload
    run_root systemctl enable --now pocketnet-ttyd.service
    echo "ttyd enabled for $INSTALL_USER on 127.0.0.1:7681 only. Access through an SSH tunnel or HTTPS reverse proxy; localhost SSH login is required."
  else
    rm -f "$service_tmp"
    return 1
  fi
}


setup_autostart() {
  local bashrc="$INSTALL_HOME/.bashrc"
  local autostart_dir="$INSTALL_HOME/.config/pocketnet"
  local autostart_flag="$autostart_dir/autostart"
  local launcher="$INSTALL_HOME/.local/bin/pocketnet-autostart"

  # The existing launcher distinguishes a disabled installation from a first install.
  if [ ! -e "$launcher" ] && [ ! -e "$autostart_flag" ]; then
    case "${POCKETNET_AUTOSTART:-0}" in
      1) make_user_dir "$autostart_dir"; touch "$autostart_flag" ;;
      0) ;;
      *) echo "POCKETNET_AUTOSTART must be 0 or 1." >&2; return 1 ;;
    esac
  fi
  make_user_dir "$autostart_dir"
  make_user_dir "$INSTALL_HOME/.local/bin"
  touch "$bashrc"

  cat > "$launcher" <<'LAUNCHEREOF'
#!/usr/bin/env bash
set -u

# PocketNet delayed console autostart helper.
# Raspberry Pi OS may still print boot/config status lines to tty1 after login.
# Wait briefly, then reset the terminal before opening the curses UI.
[ -f "$HOME/.config/pocketnet/autostart" ] || exit 0
[ -z "${SSH_CONNECTION:-}" ] || exit 0
[ -t 0 ] && [ -t 1 ] || exit 0
[ "$(tty 2>/dev/null)" = "/dev/tty1" ] || exit 0

sleep "${POCKETNET_BOOT_DELAY:-12}"

if command -v systemctl >/dev/null 2>&1; then
  i=0
  while [ "$i" -lt 20 ]; do
    state="$(systemctl is-system-running 2>/dev/null || true)"
    case "$state" in
      running|degraded|maintenance|stopping) break ;;
    esac
    i=$((i + 1))
    sleep 1
  done
fi

if command -v setfont >/dev/null 2>&1 && command -v timeout >/dev/null 2>&1 && [ -f /usr/share/consolefonts/Lat15-TerminusBold20x10.psf.gz ]; then
  timeout 3s setfont /usr/share/consolefonts/Lat15-TerminusBold20x10.psf.gz >/dev/null 2>&1 || true
fi

# Reset/clear the console so late boot messages do not corrupt curses drawing.
printf '\033c' 2>/dev/null || clear 2>/dev/null || true

if command -v pocketnet >/dev/null 2>&1; then
  exec pocketnet
elif [ -x "$HOME/.local/bin/pocketnet" ]; then
  exec "$HOME/.local/bin/pocketnet"
fi
LAUNCHEREOF
  chmod +x "$launcher"

  python3 - "$bashrc" <<'PYEOF'
from pathlib import Path
import sys
path = Path(sys.argv[1])
text = path.read_text() if path.exists() else ""
import re
start = "# PocketNet TUI autostart"
end = "# End PocketNet TUI autostart"
# Only complete, line-delimited blocks are owned by this installer.
pattern = re.compile(r"^" + re.escape(start) + r"\n(?:(?!^" + re.escape(start)
                     + r"$).*\n)*?^" + re.escape(end) + r"(?:\n|$)", re.MULTILINE)
text = pattern.sub("", text)
if start in text or end in text:
    print("Warning: malformed/legacy PocketNet autostart block preserved; review .bashrc manually.", file=sys.stderr)
    sys.exit(0)
block = r'''
# PocketNet TUI autostart
# Delayed launch on tty1 so Raspberry Pi boot/config console messages finish first.
# Disable with: rm ~/.config/pocketnet/autostart
if [ -f "$HOME/.config/pocketnet/autostart" ] && \
   [ -z "${POCKETNET_AUTOSTARTED:-}" ] && \
   [ -z "${SSH_CONNECTION:-}" ] && \
   [ -t 0 ] && [ -t 1 ] && \
   [ "$(tty 2>/dev/null)" = "/dev/tty1" ]; then
  export POCKETNET_AUTOSTARTED=1
  "$HOME/.local/bin/pocketnet-autostart"
fi
# End PocketNet TUI autostart
'''
path.write_text(text.rstrip() + "\n" + block.lstrip())
PYEOF

  if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    if [ -f "$autostart_flag" ]; then chown "$INSTALL_USER:" "$autostart_flag"; fi
    chown "$INSTALL_USER:" "$launcher"
    chown "$INSTALL_USER:" "$bashrc"
  fi

  if [ -f "$autostart_flag" ]; then
    echo "PocketNet delayed autostart enabled for tty1 console logins."
    echo "Disable it with: rm $autostart_flag"
  else
    echo "PocketNet autostart disabled. Enable it with: touch $autostart_flag"
  fi
  echo "Boot delay defaults to 12 seconds; override with POCKETNET_BOOT_DELAY in your shell if needed."
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
install_required_apps
install_ttyd_binary
install_pocketnet
setup_networkmanager_permissions "$INSTALL_USER"
setup_bluetooth_permissions "$INSTALL_USER"
setup_serial_permissions "$INSTALL_USER"
setup_netbird_permissions "$INSTALL_USER"
setup_ttyd_service
setup_autostart

setup_console_font
echo "Installed PocketNet TUI as: $INSTALL_HOME/.local/bin/pocketnet"
echo "Open a new terminal or run: export PATH=\"$INSTALL_HOME/.local/bin:\$PATH\""
echo "Then start it with: pocketnet"
echo "IMPORTANT: reboot or fully log out/in so NetworkManager/Bluetooth permissions and autostart apply."
fi
