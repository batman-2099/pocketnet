import shutil
import subprocess
import sys

from pocketnet.cli import main
from pocketnet.commands import CommandRunner
from pocketnet.config import load_config, normalize_config, save_config
from pocketnet.results import DiagnosticResult, diagnostic_from_lines
from pocketnet.safety import MAX_TCP_PORTS
from pocketnet.updates import git_pull, repository_root, request_reboot, run_install_script


def test_cli_startup_check_prints_dashboard(capsys):
    assert main(["--check", "startup", "--target", "example.local"]) == 0
    out = capsys.readouterr().out
    assert "PocketNet ready" in out
    assert "Target: example.local" in out


def test_config_normalization_rejects_invalid_choices():
    cfg = normalize_config({"output_density": "huge", "menu_category": "Nope", "compact_mode": "sideways", "large_text_mode": "giant", "color_theme": "infrared"})
    assert cfg["output_density"] == "summary"
    assert cfg["menu_category"] == "All"
    assert cfg["compact_mode"] == "auto"
    assert cfg["large_text_mode"] == "auto"
    assert cfg["color_theme"] == "default"


def test_request_reboot_uses_systemctl_first():
    calls: list[list[str]] = []

    def fake_popen(command: list[str]) -> object:
        calls.append(command)
        return object()

    ok, message = request_reboot(fake_popen)

    assert ok is True
    assert message == "systemctl reboot"
    assert calls == [["systemctl", "reboot"]]


def test_config_defaults_and_save_include_recent_values(tmp_path):
    cfg = load_config(tmp_path / "missing.json")
    assert cfg["output_density"] == "summary"
    cfg["target"] = "192.0.2.1"
    cfg["ports"] = "22,443"
    cfg["serial_device"] = "/dev/ttyUSB0"
    cfg["serial_baud"] = "115200"
    cfg["recent_targets"] = "[\"192.0.2.1\"]"
    cfg["recent_ports"] = "[\"22,443\"]"
    cfg["recent_urls"] = "[\"https://example.com\"]"
    cfg["recent_cidrs"] = "[\"192.168.1.0/24\"]"
    path = tmp_path / "config.json"
    save_config(cfg, path)
    loaded = load_config(path)
    assert loaded["target"] == "192.0.2.1"
    assert loaded["ports"] == "22,443"
    assert loaded["serial_device"] == "/dev/ttyUSB0"
    assert loaded["serial_baud"] == "115200"
    assert loaded["recent_targets"] == "[\"192.0.2.1\"]"
    assert loaded["recent_ports"] == "[\"22,443\"]"
    assert loaded["recent_urls"] == "[\"https://example.com\"]"
    assert loaded["recent_cidrs"] == "[\"192.168.1.0/24\"]"


def test_diagnostic_result_uses_explicit_status_before_word_scanning():
    result = DiagnosticResult("Tool check", "warn", ["all lines are otherwise fine"])
    assert result.as_display_lines()[0] == "! Tool check: check warnings"
    inferred = diagnostic_from_lines("HTTP", ["GET failed: timeout"])
    assert inferred.status == "error"


def test_command_runner_is_injectable_wrapper():
    result = CommandRunner().run([sys.executable, "-c", "print('runner-ok')"], timeout=5)
    assert result.returncode == 0
    assert result.output == "runner-ok"


def test_safety_policy_names_tcp_limit():
    assert MAX_TCP_PORTS == 96


def test_update_helper_reports_missing_git_directory(tmp_path):
    rc, lines = git_pull(tmp_path)
    joined = "\n".join(lines)
    assert rc == 128
    assert "No .git directory" in joined


def test_repository_root_walks_up_to_git_directory(tmp_path):
    root = tmp_path / "install"
    nested = root / "pocketnet"
    nested.mkdir(parents=True)
    (root / ".git").mkdir()
    assert repository_root(nested) == root




def test_run_install_script_reports_missing_script(tmp_path):
    rc, lines = run_install_script(tmp_path)
    assert rc == 127
    assert "install.sh was not found" in "\n".join(lines)


def test_run_install_script_runs_existing_script(tmp_path):
    script = tmp_path / "install.sh"
    script.write_text("#!/usr/bin/env bash\necho reinstall-ok\n", encoding="utf-8")
    script.chmod(0o755)

    rc, lines = run_install_script(tmp_path)

    assert rc == 0
    assert "reinstall-ok" in "\n".join(lines)

def test_git_pull_update_helper_runs_in_repo(tmp_path):
    if not shutil.which("git"):
        import pytest

        pytest.skip("git is required for update helper test")

    remote = tmp_path / "remote.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "--bare", str(remote)], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    subprocess.run(["git", "clone", str(remote), str(repo)], check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    subprocess.run(["git", "config", "user.email", "pocketnet@example.invalid"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "PocketNet Test"], cwd=repo, check=True)
    (repo / "README.txt").write_text("initial\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.txt"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "initial"], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    subprocess.run(["git", "push", "-u", "origin", "HEAD"], cwd=repo, check=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    rc, lines = git_pull(repo)

    assert rc == 0
    assert "git pull" in "\n".join(lines)
