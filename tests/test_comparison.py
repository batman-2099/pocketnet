"""Behavioral coverage for comparisons of the existing snapshot format."""

import os
from pathlib import Path

from pocketnet.comparison import COMPARISON_TITLE, available_comparisons, compare_saved_runs, scan_saved_runs
from pocketnet.config import APP_NAME


def snapshot(directory, name, title, body, modified=1, stamp="2026-01-01 12:00:00"):
    path = directory / name
    path.write_text(f"{APP_NAME} 1.0\nTitle: {title}\nSaved: {stamp}\n\n{body}\n", encoding="utf-8")
    os.utime(path, ns=(modified, modified))
    return path


def test_comparison_preserves_network_status_targets_timings_and_counters(tmp_path):
    snapshot(tmp_path, "old.txt", "Quick check", "\n".join([
        "Quick connectivity check at 2026-01-01 12:00:00", "Target: example.com",
        "Gateway: 192.168.1.1", "DNS server: 1.1.1.1", "Status: connected",
        "Resolver time: 1.0 ms", "RX packets: 100", "Custom date: 2026-01-01",
    ]), modified=1)
    snapshot(tmp_path, "new.txt", "Quick check", "\n".join([
        "Quick connectivity check at 2026-01-02 12:00:00", "Target: other.example",
        "Gateway: 192.168.2.1", "DNS server: 8.8.8.8", "Status: disconnected",
        "Resolver time: 2.0 ms", "RX packets: 101", "Custom date: 2026-01-02",
    ]), modified=2)
    lines = compare_saved_runs(tmp_path, "Quick check")
    for old, new in [
        ("Target: example.com", "Target: other.example"),
        ("Gateway: 192.168.1.1", "Gateway: 192.168.2.1"),
        ("DNS server: 1.1.1.1", "DNS server: 8.8.8.8"),
        ("Status: connected", "Status: disconnected"),
        ("Resolver time: 1.0 ms", "Resolver time: 2.0 ms"),
        ("RX packets: 100", "RX packets: 101"),
        ("Custom date: 2026-01-01", "Custom date: 2026-01-02"),
    ]:
        assert f"-{old}" in lines
        assert f"+{new}" in lines
    assert "--- old.txt" in lines
    assert "+++ new.txt" in lines
    assert not any(line.startswith(("-Saved:", "+Saved:", "-Quick connectivity", "+Quick connectivity")) for line in lines)


def test_comparison_ignores_only_known_clock_boilerplate(tmp_path):
    for number, stamp in enumerate(("2026-01-01 12:00:00", "2026-01-02 13:00:00")):
        body = f"DNS lookup at {stamp}\nTime: {stamp}\nStarted: {stamp}\nEnded: {stamp}\n;; WHEN: {stamp}\nDNS server: 1.1.1.1\nResolver time: 1.0 ms"
        snapshot(tmp_path, f"dns{number}.txt", "DNS lookup", body, modified=number, stamp=stamp)
    assert any("No diagnostic changes" in line for line in compare_saved_runs(tmp_path, "DNS lookup"))
    for number, day in enumerate(("01", "02")):
        snapshot(tmp_path, f"http{number}.txt", "HTTP check", f"date: Thu, {day} Jan 2026 12:00:00 GMT\nStatus: 200", modified=number)
    assert any("No diagnostic changes" in line for line in compare_saved_runs(tmp_path, "HTTP check"))


def test_explicit_server_dns_ignores_dig_clock_but_not_answers(tmp_path):
    title = "DNS lookup @1.1.1.1"
    for number, answer in enumerate(("192.0.2.1", "192.0.2.2")):
        body = f";; WHEN: Thu Jan 0{number + 1} 12:00:00 UTC 2026\nAnswer: {answer}"
        snapshot(tmp_path, f"dns{number}.txt", title, body, modified=number)
    snapshot(tmp_path, "other.txt", "DNS lookup @8.8.8.8", "Answer: other", modified=3)
    lines = compare_saved_runs(tmp_path, title)
    assert "-Answer: 192.0.2.1" in lines
    assert "+Answer: 192.0.2.2" in lines
    assert not any(";; WHEN:" in line for line in lines)


def test_discovery_validates_entire_bodies_and_reuses_results_for_selection(tmp_path, monkeypatch):
    unrelated = snapshot(tmp_path, "unrelated.txt", "Other", "Other output")
    snapshot(tmp_path, "empty.txt", "Empty", " \n\t")
    invalid = snapshot(tmp_path, "invalid.txt", "Invalid", "first line\n" * 1000)
    with invalid.open("ab") as stream:
        stream.write(b"\xff")
    snapshot(tmp_path, "comparison.txt", "Re-saved", "some output\nSaved run comparison: Ping")
    snapshot(tmp_path, "profile.txt", "Profiles", "Private profile fields")
    snapshot(tmp_path, "old.txt", "Ping", "old", modified=1)
    snapshot(tmp_path, "new.txt", "Ping", "new", modified=2)
    link = snapshot(tmp_path, "latest.txt", "Ping", "replaced", modified=3)

    scan = scan_saved_runs(tmp_path)
    assert sorted(scan.by_title) == ["Other", "Ping"]
    link.unlink()
    link.symlink_to(tmp_path / "old.txt")
    original_open = Path.open

    def selected_only(path, *args, **kwargs):
        assert path != unrelated, "selection should not read unrelated snapshots again"
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", selected_only)
    lines = compare_saved_runs(tmp_path, "Ping", scan=scan)
    assert "Older: old.txt" in lines and "Newer: new.txt" in lines
    assert "Skipped malformed snapshot empty.txt." in lines
    assert any("Skipped unreadable snapshot invalid.txt" in line for line in lines)
    assert not any("Private profile fields" in line for line in compare_saved_runs(tmp_path, "Profiles", scan=scan))


def test_latest_runs_use_nanoseconds_then_filename_and_exact_title(tmp_path):
    snapshot(tmp_path, "z_old.txt", "DNS lookup", "DNS server: old", modified=100)
    snapshot(tmp_path, "b.txt", "DNS lookup", "DNS server: newer", modified=101)
    snapshot(tmp_path, "a.txt", "DNS lookup", "DNS server: previous", modified=101)
    snapshot(tmp_path, "unrelated.txt", "DNS lookup other", "DNS server: unrelated", modified=102)
    lines = compare_saved_runs(tmp_path, "DNS lookup")
    assert "Older: a.txt" in lines
    assert "Newer: b.txt" in lines
    assert "-DNS server: previous" in lines
    assert "+DNS server: newer" in lines
    assert "-DNS server: old" not in lines
    assert available_comparisons(tmp_path) == ["DNS lookup", "DNS lookup other"]


def test_missing_and_insufficient_runs_do_not_create_directory(tmp_path):
    missing = tmp_path / "missing"
    assert available_comparisons(missing) == []
    assert any("No saved runs" in line for line in compare_saved_runs(missing, "Ping"))
    assert not missing.exists()
    snapshot(tmp_path, "ping.txt", "Ping", "Target: localhost")
    assert available_comparisons(tmp_path) == ["Ping"]
    assert "Saved run: ping.txt" in compare_saved_runs(tmp_path, "Ping")
    assert any("Only one saved run" in line for line in compare_saved_runs(tmp_path, "Ping"))
    assert any("No saved runs" in line for line in compare_saved_runs(tmp_path, "ping"))


def test_malformed_unreadable_and_comparison_snapshots_are_skipped(tmp_path, monkeypatch):
    snapshot(tmp_path, "first.txt", "Ping", "Target: localhost", modified=1)
    snapshot(tmp_path, "second.txt", "Ping", "Target: localhost", modified=2)
    malformed = tmp_path / "malformed.txt"
    malformed.write_text(f"{APP_NAME} 1.0\nTitle: Ping\nmissing saved header\n\nTarget: wrong", encoding="utf-8")
    unreadable = snapshot(tmp_path, "unreadable.txt", "Ping", "Target: wrong", modified=3)
    (tmp_path / "invalid_utf8.txt").write_bytes(b"\xff")
    snapshot(tmp_path, "comparison.txt", COMPARISON_TITLE, "Saved run comparison: Ping", modified=4)
    snapshot(tmp_path, "comparison_with_other_title.txt", "Ping", "Saved run comparison: Ping\nNo changes", modified=5)
    bundle = tmp_path / "bundle_test"
    bundle.mkdir()
    snapshot(bundle, "current.txt", "Bundle only", "Target: wrong", modified=6)
    (tmp_path / "link.txt").symlink_to(tmp_path / "second.txt")
    original_open = Path.open

    def open_with_failure(path, *args, **kwargs):
        if path == unreadable:
            raise PermissionError("Permission denied")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_with_failure)
    assert available_comparisons(tmp_path) == ["Ping"]
    lines = compare_saved_runs(tmp_path, "Ping")
    assert "Older: first.txt" in lines
    assert "Newer: second.txt" in lines
    assert any("No diagnostic changes" in line for line in lines)
    assert "Skipped malformed snapshot malformed.txt." in lines
    assert any("Skipped unreadable snapshot unreadable.txt" in line for line in lines)
    assert any("Skipped unreadable snapshot invalid_utf8.txt" in line for line in lines)


def test_unreadable_log_directory_has_friendly_result(tmp_path, monkeypatch):
    def denied(path):
        raise PermissionError("Permission denied")

    monkeypatch.setattr(Path, "iterdir", denied)
    assert available_comparisons(tmp_path) == []
    assert any("Cannot read saved runs: Permission denied" in line for line in compare_saved_runs(tmp_path, "Ping"))


def test_manual_save_metadata_does_not_change_results_or_wrap_comparison(tmp_path):
    from pocketnet.results import diagnostic_from_lines

    body = "Ping test at 2026-01-01 12:00:00\nTarget: localhost\nReturn code: 0"
    snapshot(tmp_path, "automatic.txt", "Ping", body, modified=1)
    snapshot(tmp_path, "manual.txt", "Ping", body + "\n\nSaved session log: /logs/automatic.txt", modified=2)
    lines = compare_saved_runs(tmp_path, "Ping")
    assert lines[0] == "✓ Compare runs: complete"
    assert "Saved run comparison: Ping" in lines
    assert any("No diagnostic changes" in line for line in lines)
    assert diagnostic_from_lines(COMPARISON_TITLE, lines).as_display_lines() is lines
    assert compare_saved_runs(tmp_path, "Missing")[0] == "! Compare runs: check warnings"
    (tmp_path / "broken.txt").write_text("Not a snapshot", encoding="utf-8")
    assert compare_saved_runs(tmp_path, "Ping")[0] == "! Compare runs: check warnings"
