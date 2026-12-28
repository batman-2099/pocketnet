import os
from pathlib import Path
import shlex
import shutil
import subprocess

import pytest

import pocketnet


@pytest.mark.parametrize("raw", ["65535-65536", "70000-70001", "1-1000000"])
def test_parse_ports_rejects_out_of_bounds_or_huge_ranges_before_expansion(raw):
    with pytest.raises(ValueError, match="Invalid port range|Too many ports"):
        pocketnet.parse_ports(raw)


@pytest.fixture
def installer(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    artifacts = tmp_path / "artifacts"
    artifacts.mkdir()
    script = Path(__file__).resolve().parents[1] / "install.sh"
    prelude = f"source {shlex.quote(str(script))}\n" + r'''
INSTALL_HOME="$HOME"
INSTALL_USER=tester
SUDO_CMD="stub"
systemctl() { :; }
ttyd() { :; }
apt-get() { :; }
tcpdump() { :; }
setcap() { :; }
setfont() { :; }
getent() { return 0; }
run_root() {
  printf '%s\n' "$*" >> "$ARTIFACTS/commands"
  if [[ "$1" == install ]]; then
    local destination="${@: -1}"
    command install "${@:2:$#-2}" "$ARTIFACTS/${destination##*/}"
  elif [[ "$1" == tee ]]; then
    command tee "$ARTIFACTS/${2##*/}"
  elif [[ "$1" == test && "$2" == -e ]]; then
    command test -e "$ARTIFACTS/${3##*/}"
  fi
}
function [() {
  if [[ $# == 3 && "$1" == -e && "$2" == /etc/systemd/system/pocketnet-ttyd.service ]]; then
    builtin [ -e "$ARTIFACTS/pocketnet-ttyd.service" ]
  else
    builtin [ "$@"
  fi
}
'''

    def run(code, **variables):
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("POCKETNET_") and key != "SUDO_USER"}
        env.update(HOME=str(home), ARTIFACTS=str(artifacts), **variables)
        return subprocess.run(["bash", "-c", prelude + code], env=env,
                              text=True, capture_output=True, check=False)

    return run, home, artifacts


def test_installer_capability_grants_require_opt_in(installer):
    run, _, artifacts = installer
    assert run("install_required_apps").returncode == 0
    assert "setcap " not in (artifacts / "commands").read_text()
    assert run("install_required_apps", POCKETNET_GRANT_CAPS="1").returncode == 0
    assert "setcap cap_net_raw,cap_net_admin=eip" in (artifacts / "commands").read_text()


@pytest.mark.parametrize("variables,enabled", [
    ({}, False),
    ({"POCKETNET_SSH": "0", "POCKETNET_TTYD": "0"}, False),
    ({"POCKETNET_SSH": "yes", "POCKETNET_TTYD": "true"}, False),
    ({"POCKETNET_SSH": "1"}, True),
    ({"POCKETNET_TTYD": "1"}, True),
])
def test_installer_ssh_server_requires_explicit_opt_in(installer, variables, enabled):
    run, _, artifacts = installer
    result = run("install_required_apps", **variables)
    assert result.returncode == 0, result.stderr
    commands = (artifacts / "commands").read_text().splitlines()
    packages = next(shlex.split(line)[3:] for line in commands
                    if line.startswith("apt-get install -y "))
    assert "openssh-client" in packages
    assert ("openssh-server" in packages) == enabled
    assert ("systemctl enable --now ssh" in commands) == enabled
    assert not any("disable" in line or "remove" in line for line in commands)


@pytest.mark.parametrize("opt_in", [None, "0", "yes", "1"])
def test_networkmanager_grant_requires_opt_in_and_local_active_sessions(installer, opt_in):
    run, _, artifacts = installer
    variables = {} if opt_in is None else {"POCKETNET_NETWORKMANAGER_PERMISSIONS": opt_in}
    result = run('setup_networkmanager_permissions "$INSTALL_USER"', **variables)
    assert result.returncode == 0, result.stderr
    rule = artifacts / "49-pocketnet-networkmanager.rules"
    commands = (artifacts / "commands").read_text().splitlines()
    assert rule.exists() == (opt_in == "1")
    if opt_in == "1":
        text = rule.read_text()
        assert 'action.id.indexOf("org.freedesktop.NetworkManager.") === 0' in text
        assert 'subject.local && subject.active && subject.isInGroup("netdev")' in text
        assert "usermod -aG netdev tester" in commands
        assert "systemctl reload polkit.service" in commands
    else:
        assert commands == ["test -e /etc/polkit-1/rules.d/49-pocketnet-networkmanager.rules"]


@pytest.mark.parametrize("opt_in", ["0", "1"])
def test_networkmanager_existing_grant_is_preserved_with_warning(installer, opt_in):
    run, _, artifacts = installer
    rule = artifacts / "49-pocketnet-networkmanager.rules"
    original = "polkit.addRule(function() { return polkit.Result.YES; });\n"
    rule.write_text(original)
    result = run('setup_networkmanager_permissions "$INSTALL_USER"',
                 POCKETNET_NETWORKMANAGER_PERMISSIONS=opt_in)
    assert result.returncode == 0, result.stderr
    assert rule.read_text() == original
    assert "SECURITY WARNING" in result.stderr
    assert "remote/inactive" in result.stderr
    assert "manually" in result.stderr
    assert (artifacts / "commands").read_text().splitlines() == [
        "test -e /etc/polkit-1/rules.d/49-pocketnet-networkmanager.rules"]


def test_installer_generates_font_service_without_starting_it(installer):
    run, home, artifacts = installer
    font = home / "font.psf"
    font.touch()
    result = run('CONSOLE_FONT="$HOME/font.psf"; setup_console_font')
    assert result.returncode == 0, result.stderr
    unit = (artifacts / "pocketnet-console-font.service").read_text()
    assert f"setfont {font} < /dev/tty1" in unit
    commands = (artifacts / "commands").read_text()
    assert "systemctl enable pocketnet-console-font.service" in commands
    assert "systemctl start pocketnet-console-font.service" not in commands


def test_installer_adds_install_user_to_dialout(installer):
    run, _, artifacts = installer
    assert run('setup_serial_permissions "$INSTALL_USER"').returncode == 0
    assert "usermod -aG dialout tester" in (artifacts / "commands").read_text()


@pytest.mark.parametrize("setup,group", [
    ("setup_serial_permissions", "dialout"),
    ("setup_bluetooth_permissions", "bluetooth"),
    ("setup_netbird_permissions", "netbird"),
])
def test_group_membership_failure_warns_instead_of_claiming_success(installer, setup, group):
    run, _, _ = installer
    result = run(r'''
bluetoothctl() { :; }
netbird() { :; }
run_root() { [[ "$1" != usermod ]]; }
''' + setup + ' "$INSTALL_USER"')
    assert result.returncode == 0
    assert "Added tester" not in result.stdout
    assert "Warning:" in result.stderr and group in result.stderr and "tester" in result.stderr


@pytest.mark.parametrize("opt_in", ["0", "1"])
def test_ttyd_is_opt_in_and_preserves_existing_deployment(installer, opt_in):
    run, _, artifacts = installer
    assert run("install_ttyd_binary; setup_ttyd_service").returncode == 0
    assert not (artifacts / "commands").exists()
    unit = artifacts / "pocketnet-ttyd.service"
    unit.write_text("custom deployment\n")
    result = run("setup_ttyd_service", POCKETNET_TTYD=opt_in)
    assert result.returncode == 0
    assert "preserved" in result.stdout
    assert "SECURITY WARNING" in result.stderr
    assert "passwords in process arguments" in result.stderr
    assert "Manually migrate" in result.stderr
    assert "Rotate previously exposed passwords" in result.stderr
    assert unit.read_text() == "custom deployment\n"
    assert not (artifacts / "commands").exists()


def test_ttyd_rejects_root_service_user_before_provisioning(installer):
    run, _, artifacts = installer
    result = run("INSTALL_USER=root; main", POCKETNET_TTYD="1")
    assert result.returncode != 0 and "ttyd setup refused" in result.stderr
    assert not (artifacts / "commands").exists()
    assert not (artifacts / "pocketnet-ttyd.service").exists()


@pytest.mark.parametrize("legacy_settings", [
    {},
    {"POCKETNET_TTYD_BIND_IP": "0.0.0.0", "POCKETNET_TTYD_PASSWORD": "old-secret"},
    {"POCKETNET_TTYD_BIND_IP": "192.0.2.1", "POCKETNET_TTYD_PASSWORD": "secret\nExecStart=bad"},
])
def test_ttyd_generates_unprivileged_loopback_unit_without_password(installer, legacy_settings):
    run, _, artifacts = installer
    result = run("setup_ttyd_service", POCKETNET_TTYD="1", **legacy_settings)
    assert result.returncode == 0, result.stderr
    unit = artifacts / "pocketnet-ttyd.service"
    text = unit.read_text()
    assert "User=tester\n" in text
    assert "-i 127.0.0.1 /bin/bash -lc" in text
    assert " -c " not in text
    for value in legacy_settings.values():
        assert value not in text
        assert value not in result.stdout + result.stderr
    assert 'exec ssh -o PreferredAuthentications=password -o PubkeyAuthentication=no -- "$$u@localhost"' in text
    assert "StrictHostKeyChecking=no" not in text
    assert "Requires=ssh.service" in text
    assert unit.stat().st_mode & 0o777 == 0o600
    assert "systemctl enable --now pocketnet-ttyd.service" in (artifacts / "commands").read_text()
    assert "SSH tunnel or HTTPS reverse proxy" in result.stdout


def test_ttyd_optional_package_failure_never_downloads_binary(installer):
    run, _, artifacts = installer
    result = run(r'''
command() {
  if [[ "$*" == '-v ttyd' ]]; then return 1; fi
  builtin command "$@"
}
run_root() { printf '%s\n' "$*" >> "$ARTIFACTS/commands"; return 1; }
install_ttyd_binary
''', POCKETNET_TTYD="1")
    assert result.returncode == 0
    assert (artifacts / "commands").read_text().strip() == "apt-get install -y ttyd"
    assert "Install ttyd from your distribution" in result.stdout


def test_autostart_first_install_opt_in_and_reinstall_preserves_disable(installer):
    run, home, _ = installer
    assert run("setup_autostart", POCKETNET_AUTOSTART="1").returncode == 0
    flag = home / ".config/pocketnet/autostart"
    assert flag.exists()
    flag.unlink()
    assert run("setup_autostart", POCKETNET_AUTOSTART="1").returncode == 0
    assert not flag.exists()
    assert (home / ".bashrc").read_text().count("# PocketNet TUI autostart\n") == 1


def test_autostart_defaults_off_and_preserves_malformed_bashrc(installer):
    run, home, _ = installer
    bashrc = home / ".bashrc"
    original = "export KEEP=1\n# PocketNet TUI autostart\nif true; then\necho mine\n"
    bashrc.write_text(original)
    result = run("setup_autostart")
    assert result.returncode == 0
    assert "preserved" in result.stderr
    assert bashrc.read_text() == original
    assert not (home / ".config/pocketnet/autostart").exists()


def test_autostart_replaces_complete_blocks_without_touching_other_shell_code(installer):
    run, home, _ = installer
    bashrc = home / ".bashrc"
    bashrc.write_text("export KEEP=1\n# PocketNet TUI autostart\necho old\n"
                      "# End PocketNet TUI autostart\necho after\n")
    assert run("setup_autostart").returncode == 0
    text = bashrc.read_text()
    assert "export KEEP=1\n" in text and "echo after\n" in text
    assert "echo old" not in text
    assert text.count("# PocketNet TUI autostart\n") == 1


def test_installer_preserves_bashrc_bytes_and_mode_on_reinstall(installer, tmp_path):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    bashrc = home / ".bashrc"
    original = b"# non-UTF8: \xff\r\nexport KEEP=1  \n\n  "
    bashrc.write_bytes(original)
    bashrc.chmod(0o640)
    for _ in range(2):
        result = run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
        assert result.returncode == 0, result.stderr
        data = bashrc.read_bytes()
        assert data.startswith(original + b"\n")
        assert data.count(b'export PATH="$HOME/.local/bin:$PATH"') == 1
        assert data.count(b"# PocketNet TUI autostart\n") == 1
        assert bashrc.stat().st_mode & 0o777 == 0o640


def test_installer_replaces_path_and_autostart_together_or_neither(installer, tmp_path):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    bashrc = home / ".bashrc"
    bashrc.write_bytes(b"export KEEP=1\n")
    result = run(r'''
python3() {
  command python3 -c '
import os, sys
def reject(*args):
    raise OSError("replacement refused")
os.replace = reject
exec(sys.stdin.read())
' "${@: -1}"
}
SCRIPT_DIR="$SOURCE"
install_pocketnet
''', SOURCE=str(source))
    assert result.returncode != 0 and "replacement refused" in result.stderr
    assert bashrc.read_bytes() == b"export KEEP=1\n"


def test_install_preserves_external_bashrc_link(installer, tmp_path):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    external = tmp_path / "external"
    external.write_bytes(b"export KEEP=1\n")
    (home / ".bashrc").symlink_to(external)
    result = run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
    assert result.returncode == 0, result.stderr
    assert "Warning:" in result.stderr
    assert (home / ".bashrc").is_symlink()
    assert external.read_bytes() == b"export KEEP=1\n"


@pytest.mark.parametrize("relative", [
    ".local", ".local/bin", ".local/share", ".local/share/pocketnet",
    ".local/bin/pocketnet", ".local/bin/pocketnet-autostart",
    ".config", ".config/pocketnet", ".config/pocketnet/autostart",
])
def test_install_rejects_linked_targets_before_provisioning(installer, tmp_path, relative):
    run, home, artifacts = installer
    source = tmp_path / "source"
    init_repository(source)
    outside = tmp_path / "outside"
    if relative.startswith(".local/bin/") or relative.endswith("/autostart"):
        outside.write_bytes(b"unrelated\n")
    else:
        outside.mkdir()
    attrs = outside.stat()
    link = home / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(outside)
    result = run('SCRIPT_DIR="$SOURCE"; main', SOURCE=str(source), POCKETNET_AUTOSTART="1")
    assert result.returncode != 0 and "refused" in result.stderr
    assert not (artifacts / "commands").exists()
    assert link.is_symlink()
    assert outside.stat().st_uid == attrs.st_uid and outside.stat().st_mode == attrs.st_mode
    if outside.is_file():
        assert outside.read_bytes() == b"unrelated\n"
    else:
        assert not list(outside.iterdir())


@pytest.mark.parametrize("failure", ["worktree", "dirty"])
def test_install_checks_git_before_provisioning(installer, tmp_path, failure):
    run, home, artifacts = installer
    source = tmp_path / "source"
    if failure == "worktree":
        source.mkdir()
        (source / ".git").write_text("gitdir: elsewhere\n")
    else:
        init_repository(source)
        assert run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source)).returncode == 0
        (home / ".local/share/pocketnet/pocketnet.py").write_text("local changes\n")
    result = run('SCRIPT_DIR="$SOURCE"; main', SOURCE=str(source))
    assert result.returncode != 0 and "refused" in result.stderr
    assert not (artifacts / "commands").exists()


def init_repository(path):
    if not shutil.which("git"):
        pytest.skip("git is required for installed-history checks")
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True)
    (path / "pocketnet.py").write_text("print('installed')\n")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "initial"], check=True)


@pytest.mark.parametrize("git", [False, True])
def test_installer_stages_working_source_without_private_data(installer, tmp_path, git):
    run, home, _ = installer
    source = tmp_path / "source"
    if git:
        init_repository(source)
        (source / ".gitignore").write_text(".env\nprivate/\n")
        (source / "untracked.py").touch()
    else:
        source.mkdir()
    (source / "pocketnet.py").write_text("# working-tree edit\n")
    local = (".env", ".env.local", ".ssh/config", "id_rsa", "cert.pem", "key.pfx",
             "config.json", ".config/pocketnet/local", "env/bin/python", "nested/.venv/key",
             "pocketnet_bundle_123.zip", "pocketnet_logs/session", "build/tmp", ".ruff_cache/data")
    for name in local:
        path = source / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("private\n")
    result = run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
    assert result.returncode == 0, result.stderr
    installed = home / ".local/share/pocketnet"
    assert (installed / "pocketnet.py").read_text() == "# working-tree edit\n"
    assert not any((installed / name).exists() for name in local)
    assert not (installed / "untracked.py").exists()


def test_installer_stages_git_metadata_without_local_caches(installer, tmp_path):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    subprocess.run(["git", "-C", str(source), "branch", "venv"], check=True)
    for directory in (".venv", "venv", "__pycache__", ".pytest_cache"):
        (source / directory).mkdir()
        (source / directory / "ignored").touch()
    result = run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
    assert result.returncode == 0, result.stderr
    installed = home / ".local/share/pocketnet"
    assert (installed / ".git/HEAD").read_text() == (source / ".git/HEAD").read_text()
    assert (installed / ".git/refs/heads/venv").read_bytes() == (source / ".git/refs/heads/venv").read_bytes()
    assert (installed / "pocketnet.py").read_text() == (source / "pocketnet.py").read_text()
    assert not (installed / ".venv").exists()
    assert not (installed / "venv").exists()
    assert not (installed / "__pycache__").exists()
    assert not (installed / ".pytest_cache").exists()
    assert (home / ".local/bin/pocketnet").stat().st_mode & 0o111


@pytest.mark.parametrize("failure", ["dirty", "divergent", "promotion", "copy"])
def test_installer_preserves_working_install_on_failure(installer, tmp_path, failure):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    assert run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source)).returncode == 0
    installed = home / ".local/share/pocketnet"
    original = (installed / "pocketnet.py").read_text()
    if failure in ("dirty", "divergent"):
        original += "# local work\n"
        (installed / "pocketnet.py").write_text(original)
        if failure == "divergent":
            subprocess.run(["git", "-C", str(installed), "-c", "user.name=Test", "-c",
                            "user.email=test@example.invalid", "commit", "-am", "local"], check=True)
    stub = {
        "promotion": 'mv() { if [[ "$2" == *.stage.* ]]; then return 1; fi; command mv "$@"; }\n',
        "copy": 'tar() { return 1; }\n',
    }.get(failure, "")
    result = run(stub + 'SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
    assert result.returncode != 0
    assert (installed / "pocketnet.py").read_text() == original
    assert (installed / ".git/HEAD").exists()
    assert not list(installed.parent.glob("pocketnet.stage.*"))


def test_installer_retains_and_reports_ignored_installed_data(installer, tmp_path):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    assert run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source)).returncode == 0
    installed = home / ".local/share/pocketnet"
    (installed / ".git/info/exclude").write_text("valuable.log\n")
    (installed / "valuable.log").write_text("irreplaceable data\n")
    result = run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
    assert result.returncode == 0, result.stderr
    backups = list(installed.parent.glob("pocketnet.backup.*"))
    assert len(backups) == 1
    assert (backups[0] / "valuable.log").read_text() == "irreplaceable data\n"
    assert str(backups[0]) in result.stdout
    assert (installed / "pocketnet.py").exists()


def test_installer_rejects_untracked_files_hidden_by_git_config(installer, tmp_path):
    run, home, _ = installer
    source = tmp_path / "source"
    init_repository(source)
    assert run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source)).returncode == 0
    installed = home / ".local/share/pocketnet"
    subprocess.run(["git", "-C", str(installed), "config", "status.showUntrackedFiles", "no"],
                   check=True)
    valuable = installed / "valuable.txt"
    valuable.write_text("keep me\n")
    result = run('SCRIPT_DIR="$SOURCE"; install_pocketnet', SOURCE=str(source))
    assert result.returncode != 0
    assert "has local changes" in result.stderr
    assert valuable.read_text() == "keep me\n"
    assert not list(installed.parent.glob("pocketnet.backup.*"))


@pytest.mark.parametrize("sudo", [False, True])
@pytest.mark.parametrize("existing_parents", [False, True])
def test_installer_creates_directories_as_install_user(installer, tmp_path, sudo, existing_parents):
    run, home, artifacts = installer
    source = tmp_path / "source"
    init_repository(source)
    shutil.copyfile(Path(__file__).resolve().parents[1] / "install.sh", source / "install.sh")
    if existing_parents:
        (home / ".local").mkdir()
        (home / ".config").mkdir()
        (home / ".config/unrelated").write_text("untouched")
    result = run(r'''
id() { if [[ "$1" == -u ]]; then printf '%s\n' "$FAKE_UID"; else command id "$@"; fi; }
runuser() {
  [[ "$1" == -u && "$2" == tester && "$3" == -- ]] || return 1
  printf '%s\n' "$2" > "$ARTIFACTS/account"
  "${@:4}"
}
SUDO_USER="$FAKE_SUDO_USER"
SCRIPT_DIR="$SOURCE"
install_pocketnet
''', SOURCE=str(source), FAKE_UID="0" if sudo else "1000",
                 FAKE_SUDO_USER="tester" if sudo else "", POCKETNET_AUTOSTART="1")
    assert result.returncode == 0, result.stderr
    assert (artifacts / "account").exists() == sudo
    for relative in (".local/bin/pocketnet", ".local/share/pocketnet/pocketnet.py",
                     ".config/pocketnet/autostart", ".bashrc"):
        assert (home / relative).is_file()
    if existing_parents:
        assert (home / ".config/unrelated").read_text() == "untouched"
