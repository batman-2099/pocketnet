from pathlib import Path

import pocketnet.app as app_module
from pocketnet.app import PocketNetApp
from pocketnet.config import load_config
from pocketnet.profiles import PROFILE_FIELDS, decode_profiles


class Screen:
    def __init__(self, keys):
        self.keys = list(keys)
        self.writes = []

    def getmaxyx(self):
        return 20, 64

    def getch(self):
        assert self.keys, "Unexpected extra prompt"
        return self.keys.pop(0)

    def get_wch(self):
        key = self.getch()
        return chr(key) if isinstance(key, int) and 0 <= key < 256 else key

    def addnstr(self, y, x, text, count, attr=0):
        self.writes.append(text[:count])

    def erase(self):
        pass

    def refresh(self):
        pass

    def nodelay(self, value):
        pass

    def timeout(self, value):
        pass


def test_profile_save_load_and_delete_confirmation(monkeypatch):
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    screen = Screen(map(ord, "2Field\n"))
    app = PocketNetApp(screen)
    app.url = "profile-user:profile-password@example.com/?token=profile-token#profile-fragment"
    settings = {field: getattr(app, field) for field in PROFILE_FIELDS}
    app.action_profiles(True)
    assert decode_profiles(load_config()["network_profiles"]) == {"Field": settings}
    assert "url: https://example.com/?[redacted]#[redacted]" in app.output_lines
    assert "profile-" not in "\n".join(app.output_lines)
    app.target = "other.example"
    screen.keys = list(map(ord, "11"))
    app.action_profiles(True)
    assert {field: getattr(app, field) for field in PROFILE_FIELDS} == settings
    assert load_config()["target"] == settings["target"]
    assert "url: https://example.com/?[redacted]#[redacted]" in app.output_lines
    assert "profile-" not in "\n".join(app.output_lines)
    screen.keys = list(map(ord, "31\n"))
    app.action_profiles(True)
    assert "Field" in decode_profiles(load_config()["network_profiles"])
    screen.keys = list(map(ord, "312"))
    app.action_profiles(True)
    assert decode_profiles(load_config()["network_profiles"]) == {}


def test_profile_write_failure_preserves_live_settings(monkeypatch):
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    app = PocketNetApp(Screen(map(ord, "2Field\n")))
    previous = dict(app.config)
    target = app.target
    path = Path.home() / ".config/pocketnet/config.json"
    path.mkdir(parents=True)
    app.action_profiles(True)
    assert app.config == previous
    assert app.target == target
    assert "Profile save failed" in app.config_warning
    assert path.is_dir()


def test_failed_profile_delete_keeps_live_and_saved_profile(monkeypatch):
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    app = PocketNetApp(Screen(map(ord, "2Office\n312")))
    app.action_profiles(True)
    previous = load_config()

    def fail_replace(*args):
        raise OSError("disk failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    app.action_profiles(True)
    assert "disk failure" in app.config_warning
    assert "Office" in decode_profiles(previous["network_profiles"])
    assert app.config == load_config() == previous


def test_export_after_profile_load_omits_profile_fields(monkeypatch):
    import zipfile

    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    app = PocketNetApp(Screen(map(ord, "2Office\n11")))
    app.target = "private-target.example"
    app.action_profiles(True)
    app.action_profiles(True)
    assert "target: private-target.example" in app.output_lines
    for name in ("collect_dashboard", "installed_tools", "health_check", "wifi_status", "netbird_control", "ttyd_control"):
        monkeypatch.setattr(app_module, name, lambda *args: ["details"])
    with zipfile.ZipFile(app.export_support_bundle()) as archive:
        assert b"private-target" not in archive.read("current.txt")
        assert b"Office" not in archive.read("current.txt")


def test_picker_help_preserves_selection_and_prompt_help_preserves_input(monkeypatch):
    screen = Screen(map(ord, "j?q\n"))
    app = PocketNetApp(screen)
    original_output = app.output_lines
    assert app.choose_from_list("Target", ["first", "second"], "Choose target") == "second"
    assert app.output_lines is original_output
    monkeypatch.setattr(app_module.curses, "noecho", lambda: None)
    monkeypatch.setattr(app_module.curses, "curs_set", lambda value: None)
    screen.keys = [ord("a"), app_module.curses.KEY_F1, ord("q"), ord("?"), ord("b"), 10]
    assert app.prompt_secret("Password") == "a?b"
    assert not any("a?b" in text for text in screen.writes)


def test_link_monitor_tracks_transitions_and_stops_with_saved_output(monkeypatch):
    app = PocketNetApp(Screen([]))
    frames = iter([
        {"interface": "eth0", "link": "up", "speed": "1000Mb/s", "duplex": "full", "counters": {key: 0 for key in ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped")}, "status": "ok", "errors": []},
        {"interface": "eth0", "link": "down", "speed": None, "duplex": None, "counters": {key: 2 for key in ("rx_errors", "tx_errors", "rx_dropped", "tx_dropped")}, "status": "warn", "errors": []},
    ])
    monkeypatch.setattr(app_module, "ethernet_link_sample", lambda interface: next(frames))
    waits = []

    def wait(timeout):
        waits.append(timeout)
        if len(waits) == 2:
            app.stop_running_process()
        return app.stop_event.is_set()

    monkeypatch.setattr(app.stop_event, "wait", wait)
    app.start_link_monitor("eth0")
    app.task_thread.join(timeout=2)
    assert not app.task_thread.is_alive()
    assert not app.busy
    assert app.busy_title == ""
    output = "\n".join(app.output_lines)
    assert "Link changed: up -> down" in output
    assert "rx_errors: 2 (+2)" in output
    assert "1000Mb/s full" in output
    assert "Stopped." in output
    assert "Link: down" in "\n".join(app.display_lines(app.output_lines, large_text=True))
    saved = list((Path.home() / "pocketnet_logs").glob("*.txt"))
    assert len(saved) == 1
    assert "Link changed: up -> down" in saved[0].read_text()
