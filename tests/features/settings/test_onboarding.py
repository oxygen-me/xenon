"""One-time setup does not reset or rewrite existing profiles implicitly."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.features.settings.domain.models import ApplicationSettings, DirectoryPreferences
from xenon.features.settings.persistence import onboarding
from xenon.features.settings.persistence.store import AppearanceStore, SettingsStore
from xenon.shared.appearance import AppearancePreferences, Theme
from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.shared.tasks.preferences import SchedulingPreferences


class TestOnboardingStore(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.store = onboarding.OnboardingStore(self.root)
        self.old_settings = b'{"version":1,"ffmpeg_directory":"C:\\\\Tools","ytdlp_path":null}'
        self.old_appearance = b'{"version":1,"theme":"light"}'

    def upgrade_files(self):
        (self.root / "settings.json").write_bytes(self.old_settings)
        (self.root / "appearance.json").write_bytes(self.old_appearance)
        (self.root / "library.sqlite3").write_bytes(b"library")

    def test_skip_does_not_rewrite_preferences(self):
        self.upgrade_files()
        initial = self.store.load()
        assert initial.existing_profile
        assert initial.settings.ffmpeg_directory == Path(r"C:\Tools")
        assert initial.appearance.theme is Theme.LIGHT
        self.store.complete(initial, initial.settings, initial.appearance, skipped=True)
        assert self.store.load() is None
        assert json.loads(self.store.marker.read_bytes())["status"] == "skipped"
        assert (self.root / "settings.json").read_bytes() == self.old_settings
        assert (self.root / "appearance.json").read_bytes() == self.old_appearance
        assert not list(self.root.glob("*.bak"))

    def test_completed_default_setup_creates_only_marker(self):
        initial = self.store.load()
        assert not initial.existing_profile
        self.store.complete(initial, ApplicationSettings(), AppearancePreferences())
        assert self.store.load() is None
        assert list(self.root.iterdir()) == [self.store.marker]

    def test_changed_preferences_retain_legacy_bytes_and_other_state(self):
        self.upgrade_files()
        initial = self.store.load()
        settings = replace(initial.settings, directories=DirectoryPreferences(Path(r"C:\Media")))
        appearance = AppearancePreferences(Theme.DARK, "#88AABB")
        self.store.complete(initial, settings, appearance)
        assert SettingsStore(self.root / "settings.json").load() == settings
        assert AppearanceStore(self.root / "appearance.json").load() == appearance
        assert (self.root / "library.sqlite3").read_bytes() == b"library"
        for name, original in (("settings", self.old_settings), ("appearance", self.old_appearance)):
            backups = list(self.root.glob(f"{name}.json.*.bak"))
            assert len(backups) == 2
            assert all(path.read_bytes() == original for path in backups)
        assert self.store.load() is None

    def test_invalid_preferences_are_preserved(self):
        settings = self.root / "settings.json"
        appearance = self.root / "appearance.json"
        settings.write_bytes(b"invalid settings")
        appearance.write_bytes(b"invalid appearance")
        initial = self.store.load()
        assert initial.settings_error and initial.appearance_error
        with self.assertRaises(ConfigurationError):
            self.store.complete(initial, initial.settings, AppearancePreferences(Theme.LIGHT))
        assert not self.store.marker.exists()
        self.store.complete(initial, initial.settings, initial.appearance)
        assert settings.read_bytes() == b"invalid settings"
        assert appearance.read_bytes() == b"invalid appearance"

    def test_changed_settings_after_read_are_not_overwritten(self):
        self.upgrade_files()
        initial = self.store.load()
        path = self.root / "settings.json"
        path.write_bytes(b"new external settings")
        with self.assertRaises(ConfigurationError):
            self.store.complete(initial, replace(initial.settings, scheduling=SchedulingPreferences(
                max_concurrent_downloads=3)), initial.appearance)
        assert path.read_bytes() == b"new external settings"
        assert not self.store.marker.exists()

    def test_custom_tool_paths_cannot_be_changed(self):
        self.upgrade_files()
        initial = self.store.load()
        with self.assertRaises(ValidationError):
            self.store.complete(initial, ApplicationSettings(), initial.appearance)
        assert not self.store.marker.exists()

    def test_marker_failure_restores_both_documents(self):
        self.upgrade_files()
        initial = self.store.load()
        write = onboarding._write_atomic

        def fail_marker(path, data, *, prefix):
            if path == self.store.marker:
                raise ConfigurationError("test write failure")
            return write(path, data, prefix=prefix)

        with patch.object(onboarding, "_write_atomic", side_effect=fail_marker):
            with self.assertRaises(ConfigurationError):
                self.store.complete(initial, replace(initial.settings, directories=DirectoryPreferences(
                    Path(r"C:\Media"))), AppearancePreferences(Theme.DARK, "#AABBCC"))
        assert not self.store.marker.exists()
        assert (self.root / "settings.json").read_bytes() == self.old_settings
        assert (self.root / "appearance.json").read_bytes() == self.old_appearance
        assert self.store.load() is not None

    def test_marker_failure_removes_only_new_preferences(self):
        initial = self.store.load()
        with patch.object(onboarding, "_write_atomic", side_effect=ConfigurationError("test failure")):
            with self.assertRaises(ConfigurationError):
                self.store.complete(initial, replace(initial.settings, directories=DirectoryPreferences(
                    Path(r"C:\Media"))), AppearancePreferences(Theme.LIGHT))
        assert not list(self.root.iterdir())

    def test_future_or_damaged_marker_is_preserved(self):
        for record in (b"invalid", b'{"version":1,"generation":10,"status":"completed"}',
                       b'{"version":9,"generation":2,"status":"skipped"}'):
            with self.subTest(record=record):
                self.store.marker.write_bytes(record)
                assert self.store.load() is None
                assert self.store.marker.read_bytes() == record
