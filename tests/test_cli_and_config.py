from pathlib import Path
import os
import shutil
import subprocess
import sys

import pytest

from pocketnet.cli import main
from pocketnet.commands import run_cmd
from pocketnet.config import DEFAULT_CONFIG, load_config, normalize_config, save_config
from pocketnet.results import DiagnosticResult, diagnostic_from_lines
from pocketnet.updates import git_pull, repository_root, run_install_script_interactive


def test_cli_startup_check_prints_dashboard(capsys):
    assert main(["--check", "startup", "--target", "example.local"]) == 0
    out = capsys.readouterr().out
    assert "PocketNet ready" in out
    assert "Target: example.local" in out


def test_cli_config_check_omits_setting_values(capsys):
    secret = "private-config-token"
    save_config({**DEFAULT_CONFIG, "url": f"https://example.com/?token={secret}",
                 "recent_urls": secret, "network_profiles": secret})
    assert main(["--check", "config"]) == 0
    output = capsys.readouterr().out
    assert "PocketNet config" in output
    assert "values omitted for privacy" in output
    assert secret not in output
    assert "https://example.com" not in output


def test_config_normalization_rejects_invalid_choices():
    cfg = normalize_config({"output_density": "huge", "menu_category": "Nope", "compact_mode": "sideways", "large_text_mode": "giant", "color_theme": "infrared"})
    assert cfg["output_density"] == DEFAULT_CONFIG["output_density"]
    assert cfg["menu_category"] == "All"
    assert cfg["compact_mode"] == "auto"
    assert cfg["large_text_mode"] == "auto"
    assert cfg["color_theme"] == "default"




def test_config_defaults_and_save_include_recent_values(tmp_path):
    cfg = load_config(tmp_path / "missing.json")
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


def test_command_captures_successful_output():
    result = run_cmd([sys.executable, "-c", "print('runner-ok')"], timeout=5)
    assert result.returncode == 0
    assert result.output == "runner-ok"


def test_commands_preserve_login_path_and_inherit_standard_sbin_directories(tmp_path):
    tool = tmp_path / "path-probe"
    tool.write_text('#!/bin/sh\nprintf "%s" "$PATH"\n', encoding="utf-8")
    tool.chmod(0o755)
    probe = subprocess.run(
        [sys.executable, "-B", "-c",
         "from pocketnet.commands import command_exists, run_cmd; "
         "assert command_exists('path-probe'); "
         "print(run_cmd(['path-probe']).output)"],
        env={**os.environ, "PATH": str(tmp_path)},
        capture_output=True, text=True, timeout=10,
    )
    assert probe.returncode == 0, probe.stderr
    assert probe.stdout.strip().split(os.pathsep) == [str(tmp_path), "/usr/local/sbin", "/usr/sbin", "/sbin"]




def test_update_helper_reports_missing_git_directory(tmp_path):
    rc, lines = git_pull(tmp_path)
    joined = "\n".join(lines)
    assert rc == 128
    assert "No .git directory" in joined


def test_repository_root_requires_immediate_pocketnet_project(tmp_path):
    package = tmp_path / "pocketnet"
    package.mkdir()
    module = package / "updates.py"
    module.touch()
    (tmp_path / ".git").mkdir()
    (tmp_path / "install.sh").touch()
    (tmp_path / "pyproject.toml").touch()
    assert repository_root(module) is None
    (tmp_path / "pocketnet.py").touch()
    assert repository_root(module) == tmp_path
    assert repository_root(package) == tmp_path


def test_installed_package_cannot_maintain_an_unrelated_parent_checkout(tmp_path, monkeypatch, capsys):
    (tmp_path / ".git").mkdir()
    (tmp_path / "install.sh").touch()
    package = tmp_path / ".venv/lib/python3.12/site-packages/pocketnet"
    package.mkdir(parents=True)
    module = package / "updates.py"
    module.touch()
    monkeypatch.setattr("pocketnet.updates.__file__", str(module))
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: pytest.fail("unexpected maintenance command"))

    assert repository_root() is None
    rc, lines = git_pull()
    assert rc == 128
    assert "PocketNet source" in "\n".join(lines)
    assert run_install_script_interactive() == 127
    assert "PocketNet source" in capsys.readouterr().out





def test_git_pull_update_helper_runs_in_repo(tmp_path):
    if not shutil.which("git"):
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

    writer = tmp_path / "writer"
    subprocess.run(["git", "clone", str(remote), str(writer)], check=True, capture_output=True)
    (writer / "README.txt").write_text("updated remotely\n", encoding="utf-8")
    subprocess.run(["git", "-c", "user.name=PocketNet Test", "-c", "user.email=pocketnet@example.invalid", "commit", "-am", "update"], cwd=writer, check=True, capture_output=True)
    subprocess.run(["git", "push"], cwd=writer, check=True, capture_output=True)

    rc, lines = git_pull(repo)

    assert rc == 0
    assert (repo / "README.txt").read_text(encoding="utf-8") == "updated remotely\n"


@pytest.mark.parametrize("contents", [b"\xff", b"{", b"null", b"[]"])
def test_config_load_recovers_from_invalid_document(tmp_path, contents):
    path = tmp_path / "config.json"
    path.write_bytes(contents)
    assert load_config(path) == normalize_config()


def test_config_failed_replacement_preserves_saved_settings(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    save_config({"target": "192.0.2.1"}, path)
    original = path.read_bytes()

    def fail_replace(self, target):
        raise OSError("disk failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="disk failure"):
        save_config({"target": "192.0.2.2"}, path)
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("entry", [["-m", "pocketnet"], ["pocketnet.py"]])
def test_executable_startup_check(entry):
    result = subprocess.run(
        [sys.executable, *entry, "--check", "startup", "--target", "192.0.2.9"],
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "Target: 192.0.2.9" in result.stdout


def test_cli_rejects_unknown_check():
    with pytest.raises(SystemExit) as exc:
        main(["--check", "not-a-check"])
    assert exc.value.code == 2


def test_local_launcher_works_outside_checkout(tmp_path):
    launcher = Path(__file__).resolve().parents[1] / "run_local.sh"
    result = subprocess.run(
        ["bash", str(launcher), "--check", "startup", "--target", "192.0.2.10"],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr
    assert "Target: 192.0.2.10" in result.stdout
