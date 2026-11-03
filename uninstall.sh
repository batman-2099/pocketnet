#!/usr/bin/env bash
set -euo pipefail

run_root() {
  if [ "$(id -u)" -eq 0 ]; then
    "$@"
  else
    sudo "$@"
  fi
}

remove_system_setup() {
  local unit path
  for unit in pocketnet-ttyd.service pocketnet-console-font.service; do
    path="/etc/systemd/system/$unit"
    if run_root test -e "$path" || run_root test -L "$path"; then
      run_root systemctl disable --now "$unit"
      run_root rm -f -- "$path"
      run_root systemctl daemon-reload
    fi
  done
  run_root rm -f -- /etc/polkit-1/rules.d/49-pocketnet-networkmanager.rules
}

remove_user_setup() {
  python3 - "$1" <<'PYEOF'
import os
from pathlib import Path
import re
import sys
import tempfile

home = Path(sys.argv[1])
if not home.is_absolute() or not home.is_dir() or home.resolve() == Path('/'):
    sys.exit('Uninstall refused: home must be an existing absolute directory other than /.')
home = home.resolve()
paths = [home / name for name in (
    '.local/bin/pocketnet', '.local/bin/pocketnet-autostart',
    '.config/pocketnet/autostart', '.local/share/pocketnet',
)]
# Validate parents before changing anything; unlinking a leaf symlink is safe.
for path in paths:
    if not path.parent.resolve().is_relative_to(home):
        sys.exit(f'Uninstall refused: parent directory escapes home: {path}')
    if path != paths[-1] and path.is_dir() and not path.is_symlink():
        sys.exit(f'Uninstall refused: expected a file, found a directory: {path}')

bashrc = home / '.bashrc'
if bashrc.exists():
    target = bashrc.resolve()
    if not target.is_relative_to(home):
        print('Warning: .bashrc points outside home; preserved. Remove its PocketNet block manually.', file=sys.stderr)
    else:
        original = target.read_bytes()
        start = b'# PocketNet TUI autostart'
        end = b'# End PocketNet TUI autostart'
        pattern = rb'^' + re.escape(start) + rb'\n(?:(?!^' + re.escape(start) + rb'$).*\n)*?^' + re.escape(end) + rb'(?:\n|$)'
        updated = re.sub(pattern, b'', original, flags=re.MULTILINE)
        if start in updated or end in updated:
            print('Warning: malformed/legacy PocketNet block preserved in .bashrc; review manually.', file=sys.stderr)
        if updated != original:
            attrs = target.stat()
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.pocketnet-uninstall-', delete=False) as handle:
                    temporary = Path(handle.name)
                    handle.write(updated)
                    handle.flush()
                    os.fsync(handle.fileno())
                    if os.geteuid() == 0:
                        os.fchown(handle.fileno(), attrs.st_uid, attrs.st_gid)
                    os.fchmod(handle.fileno(), attrs.st_mode & 0o7777)
                os.replace(temporary, target)
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)

app = paths[-1]
if app.is_symlink():
    app.unlink()
elif app.exists():
    # Keep ignored files and local edits rather than guessing which data is disposable.
    backup = Path(tempfile.mkdtemp(prefix='pocketnet.backup.', dir=app.parent))
    backup.rmdir()
    app.rename(backup)
    print(f'Previous installation retained at {backup}')
for path in paths[:-1]:
    path.unlink(missing_ok=True)
print(f'PocketNet user installation removed from {home}')
PYEOF
}

main() {
  local system=0 yes=0 answer install_home="${HOME:-}" user
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --system) system=1 ;;
      --yes) yes=1 ;;
      -h|--help)
        echo 'Usage: ./uninstall.sh [--system] [--yes]'
        echo 'Remove user launchers/autostart; retain settings, logs, and an installation backup.'
        echo '--system also removes machine-wide PocketNet services and the NetworkManager rule.'
        return 0 ;;
      *) echo "Unknown option: $1" >&2; return 2 ;;
    esac
    shift
  done
  if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    user="$SUDO_USER"
    install_home="$(python3 -c 'import pwd, sys; print(pwd.getpwnam(sys.argv[1]).pw_dir)' "$user")"
  fi
  if [[ "$install_home" != /* ]] || [ "$install_home" = / ] || [ ! -d "$install_home" ]; then
    echo 'Uninstall refused: invalid home directory.' >&2
    return 1
  fi
  echo "Remove PocketNet launchers and autostart for: $install_home"
  echo 'Settings, logs, install backups, packages, groups, and shared services are preserved.'
  if [ "$system" -eq 1 ]; then
    echo 'WARNING: also removing PocketNet ttyd/font services and NetworkManager policy for ALL users.'
    echo 'Run from a local terminal or SSH, not the PocketNet web terminal being stopped.'
  else
    echo 'System-wide PocketNet services/policy are unchanged; use --system to remove them.'
  fi
  if [ "$yes" -ne 1 ]; then
    read -r -p 'Type UNINSTALL to continue: ' answer || return 1
    if [ "$answer" != UNINSTALL ]; then
      echo 'Uninstall cancelled.'
      return 1
    fi
  fi
  if [ "$system" -eq 1 ]; then
    if [ "$(id -u)" -ne 0 ]; then sudo -v; fi
    remove_system_setup
  fi
  remove_user_setup "$install_home"
  echo 'Uninstall complete. Exit any already-running PocketNet sessions.'
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
