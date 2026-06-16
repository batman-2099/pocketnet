from pathlib import Path

import pytest

import pocketnet


@pytest.mark.parametrize("raw", ["65535-65536", "70000-70001", "1-1000000"])
def test_parse_ports_rejects_out_of_bounds_or_huge_ranges_before_expansion(raw):
    with pytest.raises(ValueError, match="Invalid port range|Too many ports"):
        pocketnet.parse_ports(raw)


def test_installer_capability_grants_are_opt_in():
    text = Path("install.sh").read_text()
    assert "POCKETNET_GRANT_CAPS" in text
    assert "Set POCKETNET_GRANT_CAPS=1" in text


def test_installer_copies_git_metadata_for_update_menu():
    text = Path("install.sh").read_text()
    assert 'cp -R "$SCRIPT_DIR/." "$app_dir/"' in text
    assert "including .git" in text


def test_installer_sets_large_console_font_when_available():
    text = Path("install.sh").read_text()
    assert 'CONSOLE_FONT="/usr/share/consolefonts/Lat15-TerminusBold20x10.psf.gz"' in text
    assert "/etc/default/console-setup" in text
    assert '"FONTFACE": \'"TerminusBold"\'' in text
    assert '"FONTSIZE": \'"20x10"\'' in text
    assert '"CODESET": \'"Lat15"\'' in text
    assert "pocketnet-console-font.service" not in text
    assert 'run_root timeout 3s setfont "$CONSOLE_FONT"' in text
