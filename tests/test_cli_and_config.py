import sys

from pocketnet.cli import main
from pocketnet.commands import CommandRunner
from pocketnet.config import normalize_config
from pocketnet.results import DiagnosticResult, diagnostic_from_lines
from pocketnet.safety import MAX_TCP_PORTS


def test_cli_startup_check_prints_dashboard(capsys):
    assert main(["--check", "startup", "--target", "example.local"]) == 0
    out = capsys.readouterr().out
    assert "PocketNet ready" in out
    assert "Target: example.local" in out


def test_config_normalization_rejects_invalid_choices():
    cfg = normalize_config({"output_density": "huge", "menu_category": "Nope", "compact_mode": "sideways"})
    assert cfg["output_density"] == "normal"
    assert cfg["menu_category"] == "All"
    assert cfg["compact_mode"] == "auto"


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
