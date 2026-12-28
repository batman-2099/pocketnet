import os
from pathlib import Path
import shlex
import subprocess

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "uninstall.sh"


@pytest.fixture
def installation(tmp_path):
    home = tmp_path / "home"
    for directory in (".local/bin", ".local/share/pocketnet", ".config/pocketnet", "pocketnet_logs"):
        (home / directory).mkdir(parents=True, exist_ok=True)
    for relative in (".local/bin/pocketnet", ".local/bin/pocketnet-autostart",
                     ".config/pocketnet/autostart", ".local/share/pocketnet/valuable.txt",
                     ".config/pocketnet/config.json", "pocketnet_logs/session.txt"):
        (home / relative).write_text("keep this data\n")
    (home / ".bashrc").write_bytes(
        b'export KEEP=1\nexport PATH="$HOME/.local/bin:$PATH"\n'
        b'# PocketNet TUI autostart\necho launch\n# End PocketNet TUI autostart\n'
        b'echo after\n# non-UTF8 user comment: \xff\n'
    )
    (home / ".bashrc").chmod(0o640)
    env = {key: value for key, value in os.environ.items() if key != "SUDO_USER"}
    env["HOME"] = str(home)
    return home, env


def test_uninstall_preserves_data_and_is_repeatable(installation):
    home, env = installation
    original = (home / ".bashrc").read_bytes()
    for _ in range(2):
        result = subprocess.run([str(SCRIPT), "--yes"], env=env, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, result.stderr
        assert not (home / ".local/bin/pocketnet").exists()
        assert not (home / ".local/bin/pocketnet-autostart").exists()
        assert not (home / ".config/pocketnet/autostart").exists()
        assert not (home / ".local/share/pocketnet").exists()
        assert (home / ".config/pocketnet/config.json").read_text() == "keep this data\n"
        assert (home / "pocketnet_logs/session.txt").read_text() == "keep this data\n"
    backups = list((home / ".local/share").glob("pocketnet.backup.*"))
    assert len(backups) == 1
    assert (backups[0] / "valuable.txt").read_text() == "keep this data\n"
    assert (home / ".bashrc").read_bytes() == original.replace(
        b'# PocketNet TUI autostart\necho launch\n# End PocketNet TUI autostart\n', b''
    )
    assert (home / ".bashrc").stat().st_mode & 0o777 == 0o640


@pytest.mark.parametrize("args,input_text", [([], "no\n"), ([], ""), (["--bogus"], "")])
def test_uninstall_rejects_without_mutation(installation, args, input_text):
    home, env = installation
    original = (home / ".bashrc").read_bytes()
    result = subprocess.run([str(SCRIPT), *args], env=env, input=input_text,
                            capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert (home / ".bashrc").read_bytes() == original
    assert (home / ".local/share/pocketnet/valuable.txt").read_text() == "keep this data\n"
    assert (home / ".local/bin/pocketnet").exists()


@pytest.mark.parametrize("system", [False, True])
def test_uninstall_refuses_parent_symlink_outside_home(installation, tmp_path, system):
    home, env = installation
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "pocketnet").write_text("unrelated launcher")
    (home / ".local/bin").rename(home / ".local/saved-bin")
    (home / ".local/bin").symlink_to(outside, target_is_directory=True)
    original = (home / ".bashrc").read_bytes()
    probe = f"source {shlex.quote(str(SCRIPT))}\n" + r'''
sudo() { echo "$*" >> "$HOME/privileged"; }
run_root() { echo "$*" >> "$HOME/privileged"; }
main --yes "$@"
'''
    args = ["--system"] if system else []
    result = subprocess.run(["bash", "-c", probe, "uninstall", *args], env=env,
                            capture_output=True, text=True, timeout=10)
    assert result.returncode != 0
    assert not (home / "privileged").exists()
    assert (outside / "pocketnet").read_text() == "unrelated launcher"
    assert (home / ".bashrc").read_bytes() == original
    assert (home / ".config/pocketnet/autostart").exists()


@pytest.mark.parametrize("symlink", [False, True])
def test_uninstall_preserves_unowned_bashrc_content(installation, tmp_path, symlink):
    home, env = installation
    bashrc = home / ".bashrc"
    original = b'# PocketNet TUI autostart\necho unrelated\n'
    bashrc.unlink()
    if symlink:
        outside = tmp_path / "external-bashrc"
        outside.write_bytes(original)
        bashrc.symlink_to(outside)
    else:
        bashrc.write_bytes(original)
    result = subprocess.run([str(SCRIPT), "--yes"], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stderr
    assert "Warning:" in result.stderr
    assert bashrc.read_bytes() == original
    assert not (home / ".config/pocketnet/autostart").exists()


@pytest.mark.parametrize("failure", [None, "stop", "invalid_rule"])
def test_system_uninstall_scopes_cleanup_and_stops_on_failure(installation, tmp_path, failure):
    home, env = installation
    artifacts = tmp_path / "system"
    artifacts.mkdir()
    managed = ("pocketnet-ttyd.service", "pocketnet-console-font.service", "49-pocketnet-networkmanager.rules")
    for name in (*managed, "ssh.service", "NetworkManager.service"):
        (artifacts / name).write_text("system configuration")
    if failure == "invalid_rule":
        rule = artifacts / managed[-1]
        rule.unlink()
        rule.mkdir()
    env.update(ARTIFACTS=str(artifacts), FAIL_STOP="1" if failure == "stop" else "0")
    probe = f"source {shlex.quote(str(SCRIPT))}\n" + r'''
sudo() { :; }
run_root() {
  printf '%s\n' "$*" >> "$ARTIFACTS/commands"
  case "$1" in
    test) command test "$2" "$ARTIFACTS/${3##*/}" ;;
    rm) command rm -f -- "$ARTIFACTS/${4##*/}" ;;
    systemctl)
      if [[ "$2" == disable && "$FAIL_STOP" == 1 ]]; then return 1; fi ;;
    *) return 99 ;;
  esac
}
main --yes --system
'''
    result = subprocess.run(["bash", "-c", probe], env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == (1 if failure else 0), result.stderr
    for name in managed:
        assert (artifacts / name).exists() == bool(failure)
    for name in ("ssh.service", "NetworkManager.service"):
        assert (artifacts / name).read_text() == "system configuration"
    calls = (artifacts / "commands").read_text().splitlines()
    if failure:
        assert (home / ".local/bin/pocketnet").exists()
        if failure == "invalid_rule":
            assert not any(call.startswith(("systemctl ", "rm ")) for call in calls)
    else:
        assert calls.index("systemctl disable --now pocketnet-ttyd.service") < calls.index(
            "rm -f -- /etc/systemd/system/pocketnet-ttyd.service")
        assert not (home / ".local/bin/pocketnet").exists()
