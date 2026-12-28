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
  local path rule=/etc/polkit-1/rules.d/49-pocketnet-networkmanager.rules
  local units=(/etc/systemd/system/pocketnet-{ttyd,console-font}.service)
  for path in "${units[@]}" "$rule"; do
    if run_root test -e "$path" && ! run_root test -f "$path" && ! run_root test -L "$path"; then
      echo "Uninstall refused: expected a file at $path" >&2
      return 1
    fi
  done
  for path in "${units[@]}"; do
    if run_root test -e "$path" || run_root test -L "$path"; then
      run_root systemctl disable --now "${path##*/}"
      run_root rm -f -- "$path"
      run_root systemctl daemon-reload
    fi
  done
  run_root rm -f -- "$rule"
}

remove_user_setup() {
  local -a command=(python3 -I - "$1" "${2:-}")
  if [ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ]; then
    command=(runuser -u "$SUDO_USER" -- "${command[@]}")
  fi
  "${command[@]}" <<'PYEOF'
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
    for parent in path.parents:
        if parent == home:
            break
        if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
            sys.exit(f'Uninstall refused: invalid parent directory: {parent}')
    if path.exists() and not path.is_symlink():
        if path == paths[-1] and not path.is_dir():
            sys.exit(f'Uninstall refused: expected an installation directory at {path}')
        if path != paths[-1] and not path.is_file():
            sys.exit(f'Uninstall refused: expected a file at {path}')

bashrc = home / '.bashrc'
target = bashrc.resolve()
if target.is_relative_to(home) and target.exists() and not target.is_file():
    sys.exit(f'Uninstall refused: expected a file at {target}')
if sys.argv[2] == '--check':
    sys.exit(0)

if bashrc.exists():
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
    install_home="$(python3 -I -c 'import pwd, sys; print(pwd.getpwnam(sys.argv[1]).pw_dir)' "$user")"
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
    remove_user_setup "$install_home" --check
    if [ "$(id -u)" -ne 0 ]; then sudo -v; fi
    remove_system_setup
  fi
  remove_user_setup "$install_home"
  echo 'Uninstall complete. Exit any already-running PocketNet sessions.'
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  main "$@"
fi
