"""Persistent job destination preferences and lossless schema migration."""

import json
from dataclasses import asdict, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from xenon.features.settings.application.service import SettingsService
from xenon.features.settings.domain.models import (
    ApplicationSettings, DirectoryPreferences, validate_directories,
)
from xenon.features.settings.persistence.store import SettingsStore
from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.shared.tasks.preferences import SchedulingPreferences


class TestDirectoryPreferences(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "settings.json"
        self.store = SettingsStore(self.path)
        self.folders = DirectoryPreferences(Path(r"D:\Downloads"), Path(r"E:\Media exports"))
        self.scheduling = SchedulingPreferences(max_concurrent_downloads=4)

    def test_defaults_and_roundtrip(self):
        self.assertEqual(self.store.load().directories, DirectoryPreferences())
        self.assertFalse(self.path.exists())
        settings = ApplicationSettings(Path(r"C:\Tools"), scheduling=self.scheduling, directories=self.folders)
        self.store.save(settings)
        self.assertEqual(self.store.load(), settings)
        document = json.loads(self.path.read_bytes())
        self.assertEqual(document["version"], 3)
        self.assertEqual(document["directories"], {
            "download_directory": str(self.folders.download_directory),
            "export_directory": str(self.folders.export_directory),
        })

    def write_v2(self):
        original = json.dumps({
            "version": 2, "ffmpeg_directory": r"C:\Tools", "ytdlp_path": None,
            "scheduling": asdict(self.scheduling),
        }, indent=1).encode()
        self.path.write_bytes(original)
        return original

    def test_legacy_schema_two_does_not_write_until_save(self):
        original = self.write_v2()
        previous = self.store.load()
        self.assertEqual(previous.scheduling, self.scheduling)
        self.assertEqual(previous.directories, DirectoryPreferences())
        self.assertEqual(previous.ffmpeg_directory, Path(r"C:\Tools"))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.bak")))
        changed = replace(previous, directories=self.folders)
        self.store.save(changed)
        self.assertEqual(self.store.load(), changed)
        backup, = self.path.parent.glob("settings.json.v2-*.bak")
        self.assertEqual(backup.read_bytes(), original)

    def test_failed_schema_two_migration_retains_original(self):
        original = self.write_v2()
        with patch("xenon.features.settings.persistence.store.os.replace", side_effect=PermissionError):
            with self.assertRaises(ConfigurationError):
                self.store.save(replace(self.store.load(), directories=self.folders))
        self.assertEqual(self.path.read_bytes(), original)
        backup, = self.path.parent.glob("settings.json.v2-*.bak")
        self.assertEqual(backup.read_bytes(), original)

    def test_existing_configuration_protected_from_invalid_directory_fields(self):
        self.store.save(ApplicationSettings())
        valid = json.loads(self.path.read_bytes())
        for directories in (None, {}, [], {"download_directory": None, "export_directory": False},
                            {"download_directory": "relative", "export_directory": None},
                            {"download_directory": None, "export_directory": None, "unknown": 1}):
            with self.subTest(directories=directories):
                data = json.dumps({**valid, "directories": directories}).encode()
                self.path.write_bytes(data)
                with self.assertRaises(ConfigurationError):
                    self.store.load()
                with self.assertRaises(ConfigurationError):
                    self.store.save(ApplicationSettings())
                self.assertEqual(self.path.read_bytes(), data)

    def test_directory_validation_matches_local_path_contract(self):
        validate_directories(self.folders)
        for value in ("C:\\Tools", Path("relative"), Path(r"C:relative"), Path(r"\\server\share"),
                      Path(r"C:\Root\..\Elsewhere"), Path(r"C:\Root\NUL"),
                      Path(r"C:\Root\.xenon-direct-abcd1234"), Path(r"C:\Root\.xenon-edit-abcd1234")):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    validate_directories(DirectoryPreferences(download_directory=value))

    def test_active_folders_change_only_at_restart(self):
        service = SettingsService(self.store)
        settings = replace(service.saved, directories=self.folders, scheduling=self.scheduling)
        service.save(settings)
        self.assertEqual(service.saved, settings)
        self.assertEqual(service.active.directories, DirectoryPreferences())
        self.assertEqual(service.active.scheduling, self.scheduling)
        self.assertTrue(service.restart_required)
        self.assertEqual(SettingsService(self.store).active, settings)
        service.save(replace(service.saved, directories=DirectoryPreferences()))
        self.assertFalse(service.restart_required)
