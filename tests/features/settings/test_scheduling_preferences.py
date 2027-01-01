"""Scheduling schema, migration, and live preference regression tests."""

import json
import unittest
from dataclasses import asdict, replace, FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from xenon.features.settings.application.service import SettingsService
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import SettingsStore
from xenon.features.settings.presentation.formatting import path_summary, active_saved_description
from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.shared.tasks.preferences import SchedulingPreferences, validate_scheduling


class TestSchedulingPreferences(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "settings.json"
        self.store = SettingsStore(self.path)
        self.preferences = SchedulingPreferences(
            max_concurrent_downloads=4, max_concurrent_conversions=5,
            max_concurrent_processing=3,
        )

    def legacy(self):
        original = {
            "version": 1, "ffmpeg_directory": r"C:\Tools\ffmpeg",
            "ytdlp_path": r"D:\Tools\yt-dlp.exe",
        }
        data = json.dumps(original, indent=1).encode()
        self.path.write_bytes(data)
        return data

    def test_limits_and_immutability(self):
        with self.assertRaises(FrozenInstanceError):
            self.preferences.max_concurrent_downloads = 3
        for key in asdict(self.preferences):
            ceiling = 16 if key == "max_concurrent_downloads" else 8
            for value in (1, ceiling):
                validate_scheduling(replace(self.preferences, **{key: value}))
            for value in (False, True, 0, -1, ceiling + 1, 1.0, "2", None):
                with self.subTest(key=key, value=value):
                    with self.assertRaises(ValidationError):
                        validate_scheduling(replace(self.preferences, **{key: value}))

    def test_legacy_load_is_read_only_and_first_save_backs_up(self):
        original = self.legacy()
        loaded = self.store.load()
        self.assertEqual(loaded.ffmpeg_directory, Path(r"C:\Tools\ffmpeg"))
        self.assertEqual(loaded.ytdlp_path, Path(r"D:\Tools\yt-dlp.exe"))
        self.assertEqual(loaded.scheduling, SchedulingPreferences())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.bak")))

        settings = replace(loaded, scheduling=self.preferences)
        self.store.save(settings)
        self.assertEqual(self.store.load(), settings)
        document = json.loads(self.path.read_bytes())
        self.assertEqual(document["version"], 2)
        self.assertEqual(document["scheduling"], asdict(self.preferences))
        self.assertEqual(document["ffmpeg_directory"], str(loaded.ffmpeg_directory))
        self.assertEqual(document["ytdlp_path"], str(loaded.ytdlp_path))
        backup, = self.path.parent.glob("settings.json.v1-*.bak")
        self.assertEqual(backup.read_bytes(), original)
        self.store.save(loaded)
        self.assertEqual(list(self.path.parent.glob("*.bak")), [backup])

    def test_failed_migration_retains_original_and_backup(self):
        original = self.legacy()
        with patch("xenon.features.settings.persistence.store.os.replace",
                   side_effect=PermissionError):
            with self.assertRaises(ConfigurationError):
                self.store.save(self.store.load())
        self.assertEqual(self.path.read_bytes(), original)
        backup, = self.path.parent.glob("*.bak")
        self.assertEqual(backup.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_failed_backup_refuses_migration(self):
        original = self.legacy()
        with patch("xenon.features.settings.persistence.store.os.fsync",
                   side_effect=OSError("backup failed")):
            with self.assertRaises(ConfigurationError):
                self.store.save(self.store.load())
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.bak")))

    def test_invalid_and_future_documents_not_overwritten(self):
        self.store.save(ApplicationSettings(scheduling=self.preferences))
        valid = json.loads(self.path.read_bytes())
        for scheduling in (
            None, [], {}, {**valid["scheduling"], "unknown": 1},
            {**valid["scheduling"], "max_concurrent_downloads": True},
            {**valid["scheduling"], "max_concurrent_processing": 9},
            {**valid["scheduling"], "max_concurrent_conversions": 2.0},
        ):
            with self.subTest(scheduling=scheduling):
                original = json.dumps({**valid, "scheduling": scheduling}).encode()
                self.path.write_bytes(original)
                with self.assertRaises(ConfigurationError):
                    self.store.load()
                with self.assertRaises(ConfigurationError):
                    self.store.save(ApplicationSettings())
                self.assertEqual(self.path.read_bytes(), original)
        for data in (json.dumps({**valid, "version": 3}),
                     json.dumps(valid).replace('"max_concurrent_downloads": 4',
                                               '"max_concurrent_downloads": 4, "max_concurrent_downloads": 4')):
            self.path.write_text(data, encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                self.store.save(ApplicationSettings())
            self.assertEqual(self.path.read_text(encoding="utf-8"), data)

    def test_live_preferences_do_not_change_dependency_restart_state(self):
        service = SettingsService(self.store)
        service.save(replace(service.saved, scheduling=self.preferences))
        self.assertEqual(service.active.scheduling, self.preferences)
        self.assertEqual(service.active, service.saved)
        self.assertFalse(service.restart_required)
        self.assertEqual(path_summary(service.saved), "Automatic discovery for both tools.")
        self.assertEqual(active_saved_description(ApplicationSettings(), service.saved), "")

        service.save(replace(service.saved, ffmpeg_directory=Path(r"C:\Tools")))
        self.assertTrue(service.restart_required)
        updated = replace(self.preferences, max_concurrent_processing=2)
        service.save(replace(service.saved, scheduling=updated))
        self.assertEqual(service.active.scheduling, updated)
        self.assertIsNone(service.active.ffmpeg_directory)
        self.assertTrue(service.restart_required)
        self.assertEqual(SettingsService(self.store).active, service.saved)

    def test_failed_live_save_preserves_snapshots(self):
        service = SettingsService(self.store)
        original = service.saved
        with patch("xenon.features.settings.persistence.store.os.replace",
                   side_effect=PermissionError):
            with self.assertRaises(ConfigurationError):
                service.save(replace(original, scheduling=self.preferences))
        self.assertEqual(service.active, original)
        self.assertEqual(service.saved, original)
