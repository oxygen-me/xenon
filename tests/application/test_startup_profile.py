"""Exercise real Qt file locks and permanent startup profile discovery."""

import pytest
from PySide6.QtCore import QLockFile

from xenon.application.profile_migration import COMPLETION_MARKER
from xenon.application.startup import profile
from xenon.shared.errors import ConfigurationError


@pytest.fixture
def roots(tmp_path):
    return tmp_path / "xenon-122", tmp_path / "Xenon"


def write_legacy(old):
    old.mkdir()
    (old / "settings.json").write_bytes(b"legacy settings")


def lock_path(path):
    lock = QLockFile(str(path))
    lock.setStaleLockTime(0)
    assert lock.tryLock(0)
    return lock


def test_fresh_root_and_second_launch(roots):
    old, new = roots
    primary = profile.acquire_profile(old, new)
    try:
        assert not primary.forward_only
        assert new.is_dir()
        assert not old.exists()
        secondary = profile.acquire_profile(old, new)
        assert secondary.forward_only
        secondary.unlock()
        assert (new / profile.PROFILE_LOCK_NAME).exists()
    finally:
        primary.unlock()
    assert not (new / profile.PROFILE_LOCK_NAME).exists()


def test_migration_and_repeat_launch(roots):
    old, new = roots
    write_legacy(old)
    primary = profile.acquire_profile(old, new)
    try:
        assert not primary.forward_only
        assert (new / COMPLETION_MARKER).is_file()
        assert (new / "settings.json").read_bytes() == b"legacy settings"
        assert (old / "settings.json").read_bytes() == b"legacy settings"
        assert (old / profile.PROFILE_LOCK_NAME).exists()
        assert profile.acquire_profile(old, new).forward_only
        (new / "settings.json").write_bytes(b"newer")
    finally:
        primary.unlock()
    assert not (old / profile.PROFILE_LOCK_NAME).exists()
    other = profile.acquire_profile(old, new)
    try:
        assert not other.forward_only
        assert (new / "settings.json").read_bytes() == b"newer"
    finally:
        other.unlock()


def test_legacy_primary_blocks_migration(roots):
    old, new = roots
    write_legacy(old)
    legacy = lock_path(old / profile.PROFILE_LOCK_NAME)
    try:
        with pytest.raises(ConfigurationError, match="legacy Xenon profile is in use"):
            profile.acquire_profile(old, new)
        assert not new.exists()
        assert not (new.parent / profile.STARTUP_LOCK_NAME).exists()
    finally:
        legacy.unlock()
    ownership = profile.acquire_profile(old, new)
    ownership.unlock()
    assert (new / COMPLETION_MARKER).exists()


def test_old_binary_cannot_run_alongside_migrated_primary(roots):
    old, new = roots
    write_legacy(old)
    primary = profile.acquire_profile(old, new)
    legacy = QLockFile(str(old / profile.PROFILE_LOCK_NAME))
    legacy.setStaleLockTime(0)
    try:
        assert not legacy.tryLock(0)
    finally:
        primary.unlock()
    assert legacy.tryLock(0)
    try:
        with pytest.raises(ConfigurationError, match="legacy Xenon profile is in use"):
            profile.acquire_profile(old, new)
        assert not (new / profile.PROFILE_LOCK_NAME).exists()
    finally:
        legacy.unlock()


def test_failed_migration_releases_both_guards(roots, monkeypatch):
    old, new = roots
    write_legacy(old)
    def fail(*args):
        raise ConfigurationError("injected migration failure")
    monkeypatch.setattr(profile, "migrate_profile", fail)
    with pytest.raises(ConfigurationError, match="injected migration failure"):
        profile.acquire_profile(old, new)
    assert not new.exists()
    assert not (old / profile.PROFILE_LOCK_NAME).exists()
    assert not (new.parent / profile.STARTUP_LOCK_NAME).exists()


def test_startup_guard_blocks_concurrent_migration(roots, monkeypatch):
    old, new = roots
    write_legacy(old)
    monkeypatch.setattr(profile, "STARTUP_LOCK_TIMEOUT_MS", 0)
    guard = lock_path(new.parent / profile.STARTUP_LOCK_NAME)
    try:
        with pytest.raises(ConfigurationError, match="startup or migration"):
            profile.acquire_profile(old, new)
        assert not new.exists()
        assert not (old / profile.PROFILE_LOCK_NAME).exists()
    finally:
        guard.unlock()


def test_independent_profiles_are_not_opened(roots):
    old, new = roots
    write_legacy(old)
    new.mkdir()
    (new / "settings.json").write_bytes(b"independent")
    with pytest.raises(ConfigurationError, match="Conflicting profiles"):
        profile.acquire_profile(old, new)
    assert (new / "settings.json").read_bytes() == b"independent"
    assert not (new / profile.PROFILE_LOCK_NAME).exists()
    assert not (old / profile.PROFILE_LOCK_NAME).exists()


def test_declining_migration_releases_locks_without_creating_profile(roots):
    old, new = roots
    write_legacy(old)
    def decline(legacy, canonical):
        assert (legacy / profile.PROFILE_LOCK_NAME).exists()
        assert (canonical.parent / profile.STARTUP_LOCK_NAME).exists()
        assert not canonical.exists()
        return False
    with pytest.raises(profile.MigrationDeclined):
        profile.acquire_profile(old, new, perform_migration=decline)
    assert not new.exists()
    assert (old / "settings.json").read_bytes() == b"legacy settings"
    assert not (old / profile.PROFILE_LOCK_NAME).exists()
    assert not (new.parent / profile.STARTUP_LOCK_NAME).exists()
