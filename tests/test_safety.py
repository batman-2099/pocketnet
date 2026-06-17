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
    assert 'run_root timeout 3s setfont "$CONSOLE_FONT"' in text
    assert "pocketnet-console-font.service" in text
    assert "ExecStart=/bin/sh -c" in text
    assert "systemctl enable pocketnet-console-font.service" in text
    assert "systemctl start pocketnet-console-font.service" not in text
    assert "timeout 3s setfont /usr/share/consolefonts/Lat15-TerminusBold20x10.psf.gz" in text


def test_installer_adds_user_to_dialout_for_serial():
    text = Path("install.sh").read_text()
    assert "usbutils" in text
    assert "setup_serial_permissions" in text
    assert "usermod -aG dialout" in text


def test_installer_sets_up_ttyd_service():
    text = Path("install.sh").read_text()
    assert "ttyd" in text
    assert "pocketnet-ttyd.service" in text
    assert "ExecStart=$ttyd_bin -p 7681 -i 0.0.0.0 login" in text
    assert "systemctl enable --now pocketnet-ttyd.service" in text
    assert 'TTYD_VERSION="1.7.7"' in text
    assert "https://github.com/tsl0922/ttyd/releases/download/${TTYD_VERSION}/${asset}" in text
    assert "install_ttyd_binary" in text
    assert "Install source is already" in text
