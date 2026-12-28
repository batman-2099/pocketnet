import pytest


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr("pocketnet.app.detect_default_cidr", lambda: "192.0.2.0/24")
    monkeypatch.setattr("pocketnet.app.local_dashboard", lambda: ("192.0.2.0/24", ["✓ PocketNet ready"]))
    monkeypatch.setattr("pocketnet.app.passive_signal_sample", lambda: None)
