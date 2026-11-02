import json
from pathlib import Path

import pytest

from pocketnet.config import DEFAULT_CONFIG, load_config, save_config
from pocketnet.profiles import PROFILE_FIELDS, decode_profiles, encode_profiles, validate_profile


def snapshot(**changes):
    return {**{field: DEFAULT_CONFIG[field] for field in PROFILE_FIELDS}, **changes}


def test_profiles_roundtrip_and_existing_config_storage(tmp_path):
    profiles = {"Home": snapshot(), "Office": snapshot(cidr="192.168.2.0/24", dns_server="1.1.1.1")}
    raw = encode_profiles(profiles)
    assert decode_profiles(raw) == profiles
    path = tmp_path / "config.json"
    save_config({**DEFAULT_CONFIG, "network_profiles": raw}, path)
    assert decode_profiles(load_config(path)["network_profiles"]) == profiles
    assert decode_profiles(DEFAULT_CONFIG["network_profiles"]) == {}


@pytest.mark.parametrize("raw", [None, True, {}, [], "", "{", "null", "[]", "1", '"text"'])
def test_profiles_reject_invalid_storage(raw):
    with pytest.raises(ValueError):
        decode_profiles(raw)


@pytest.mark.parametrize("name", ["", " ", " Home", "Home ", "a" * 65, "bad\nname", 42, None])
def test_profiles_reject_invalid_names(name):
    with pytest.raises(ValueError, match="names"):
        encode_profiles({name: snapshot()})


@pytest.mark.parametrize("values", [None, [], {}, {"target": "example.com"}, snapshot(ports=80), snapshot(target=True), {**snapshot(), "password": "secret"}])
def test_profiles_reject_invalid_shapes(values):
    with pytest.raises(ValueError):
        encode_profiles({"Home": values})
    with pytest.raises(ValueError):
        decode_profiles(json.dumps({"Home": values}))


@pytest.mark.parametrize("field,value", [
    ("ports", "0"), ("ports", "65536"), ("ports", "1-1000000"), ("ports", "bad"), ("ports", ""),
    ("cidr", "192.168.0.0/23"), ("cidr", "::1/128"), ("cidr", "invalid"),
    ("url", "file:///etc/passwd"), ("url", "file:/etc/passwd"), ("url", "ftp://example.com"),
    ("url", "https://"), ("url", "https:/example.com"), ("url", "http://example.com:65536"),
    ("url", "http://example.com:0"), ("url", "https://exa mple.com"),
    ("target", "-f"), ("target", "a b"), ("dns_host", ""), ("dns_server", "--help"),
])
def test_profiles_reject_unsafe_values_without_modifying_source(field, value):
    profiles = {"Good": snapshot(), "Bad": snapshot(**{field: value})}
    before = json.dumps(profiles)
    with pytest.raises(ValueError, match=field):
        encode_profiles(profiles)
    with pytest.raises(ValueError, match=field):
        decode_profiles(before)
    assert json.dumps(profiles) == before


@pytest.mark.parametrize("changes", [
    {"ports": "1,65535"}, {"cidr": "192.168.1.0/24"}, {"cidr": "192.168.1.0/31"},
    {"cidr": "192.168.1.1/32"}, {"url": "example.com:8080/path"},
    {"url": "https://[::1]:443/"}, {"target": "::1"},
])
def test_profiles_accept_safe_boundaries(changes):
    values = snapshot(**changes)
    assert validate_profile(values) == values


def test_profile_normalizes_network_inputs_without_mutation():
    values = snapshot(target=" example.com ", dns_server=" @1.1.1.1 ")
    result = validate_profile(values)
    assert result["target"] == "example.com"
    assert result["dns_server"] == "1.1.1.1"
    assert values["target"] == " example.com "


def test_profile_config_write_failure_preserves_previous_file(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    original = {**DEFAULT_CONFIG, "network_profiles": encode_profiles({"Home": snapshot()})}
    save_config(original, path)
    candidate = {**original, "network_profiles": encode_profiles({"Office": snapshot()})}

    def fail_replace(self, target):
        raise OSError("disk failure")

    monkeypatch.setattr(Path, "replace", fail_replace)
    with pytest.raises(OSError, match="disk failure"):
        save_config(candidate, path)
    assert load_config(path) == original
    assert list(decode_profiles(original["network_profiles"])) == ["Home"]
