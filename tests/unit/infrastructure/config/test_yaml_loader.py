"""Tests for ProfileLoader."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest

from domain.models import ConnectionInfo, Profile
from infrastructure.config.yaml_loader import ProfileLoader
from shared.errors import ProfileLoadError

if TYPE_CHECKING:
    from pathlib import Path


def _make_profile(name: str, src_host: str = "src", tgt_host: str = "tgt") -> Profile:
    src = ConnectionInfo(host=src_host, database="db", user="user")
    tgt = ConnectionInfo(host=tgt_host, database="db", user="user")
    return Profile(name=name, source=src, target=tgt)


def test_load_nonexistent_file(tmp_path: Path) -> None:
    loader = ProfileLoader(tmp_path / "nonexistent.yaml")
    assert loader.load() == []


def test_load_empty_file(tmp_path: Path) -> None:
    p = tmp_path / "profiles.yaml"
    p.write_text("")
    assert ProfileLoader(p).load() == []


def test_load_no_profiles_key(tmp_path: Path) -> None:
    p = tmp_path / "profiles.yaml"
    p.write_text("other_key: value\n")
    assert ProfileLoader(p).load() == []


def test_roundtrip_single_profile(tmp_path: Path) -> None:
    profile = _make_profile("test-profile", "localhost", "remote")
    config_file = tmp_path / "profiles.yaml"

    loader = ProfileLoader(config_file)
    loader.save([profile])

    loaded = loader.load()
    assert len(loaded) == 1
    assert loaded[0].name == "test-profile"
    assert loaded[0].source.host == "localhost"
    assert loaded[0].target.host == "remote"


def test_roundtrip_multiple_profiles(tmp_path: Path) -> None:
    profiles = [_make_profile(f"profile-{i}") for i in range(3)]
    config_file = tmp_path / "profiles.yaml"

    loader = ProfileLoader(config_file)
    loader.save(profiles)

    loaded = loader.load()
    assert len(loaded) == 3
    assert [p.name for p in loaded] == ["profile-0", "profile-1", "profile-2"]


def test_save_creates_parent_dirs(tmp_path: Path) -> None:
    config_file = tmp_path / "nested" / "deep" / "profiles.yaml"
    loader = ProfileLoader(config_file)
    loader.save([_make_profile("p")])
    assert config_file.exists()


def test_roundtrip_preserves_unicode(tmp_path: Path) -> None:
    profile = _make_profile("dev → staging")
    loader = ProfileLoader(tmp_path / "profiles.yaml")
    loader.save([profile])

    loaded = loader.load()
    assert loaded[0].name == "dev → staging"


def test_save_preserves_original_when_replace_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file = tmp_path / "profiles.yaml"
    loader = ProfileLoader(config_file)
    original = _make_profile("original")
    loader.save([original])
    original_bytes = config_file.read_bytes()

    def fail_replace(src: Path, dst: Path) -> None:
        raise OSError("replacement failed")

    monkeypatch.setattr(os, "replace", fail_replace)
    try:
        with pytest.raises(OSError, match="replacement failed"):
            loader.save([_make_profile("replacement")])
    finally:
        assert loader.load() == [original]
        assert config_file.read_bytes() == original_bytes
        assert list(tmp_path.iterdir()) == [config_file]


def test_load_names_invalid_entry_and_field_without_value(tmp_path: Path) -> None:
    path = tmp_path / "profiles.yaml"
    path.write_text(
        "profiles:\n"
        "  - name: ok\n"
        "    source: {host: a, database: d, user: u}\n"
        "    target: {host: b, database: d, user: u}\n"
        "  - name: broken\n"
        "    source: {host: a, database: d, user: u, port: SECRET_VALUE}\n"
        "    target: {host: b, database: d, user: u}\n",
        encoding="utf-8",
    )

    with pytest.raises(ProfileLoadError) as caught:
        ProfileLoader(path).load()

    message = str(caught.value)
    assert message == "Profile 2 ('broken') has an invalid field: source.port."
    assert "SECRET_VALUE" not in message


def test_load_names_entry_that_is_not_a_mapping(tmp_path: Path) -> None:
    path = tmp_path / "profiles.yaml"
    path.write_text("profiles:\n  - SECRET_VALUE\n", encoding="utf-8")

    with pytest.raises(ProfileLoadError) as caught:
        ProfileLoader(path).load()

    assert str(caught.value) == "Profile 1 is not a mapping of profile fields."
