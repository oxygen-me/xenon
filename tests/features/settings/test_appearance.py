"""Pure appearance persistence and color-role regression tests."""

import json
from itertools import product
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.features.settings.application.service import AppearanceService, SettingsService
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import AppearanceStore, SettingsStore
from xenon.gui.theme.tokens import DARK_COLORS, LIGHT_COLORS, colors_for
from xenon.shared.appearance import AppearancePreferences, Theme
from xenon.shared.errors import ConfigurationError, ValidationError


class TestAppearance(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "appearance.json"
        self.store = AppearanceStore(self.path)

    def test_missing_file_defaults_to_dark_without_writing(self):
        self.assertEqual(self.store.load(), AppearancePreferences())
        self.assertFalse(self.path.exists())

    def test_theme_is_persisted_without_changing_dependencies(self):
        settings_path = self.path.with_name("settings.json")
        legacy = b'{"version":1,"ffmpeg_directory":"C:\\\\Tools","ytdlp_path":null}'
        settings_path.write_bytes(legacy)
        dependency_service = SettingsService(SettingsStore(settings_path))
        original = dependency_service.saved
        dependency_service.save(ApplicationSettings(ytdlp_path=Path(r"D:\Tools\yt-dlp.exe")))
        pending = dependency_service.saved
        dependency_bytes = settings_path.read_bytes()
        service = AppearanceService(self.store)

        for theme in (Theme.LIGHT, Theme.DARK, Theme.LIGHT):
            with self.subTest(theme=theme):
                service.set_theme(theme)
                self.assertEqual(service.theme, theme)
                self.assertEqual(AppearanceService(self.store).theme, theme)
                self.assertEqual(json.loads(self.path.read_bytes()), {"version": 2, "theme": theme.value, "accent": None})
                self.assertEqual(settings_path.read_bytes(), dependency_bytes)
                self.assertEqual(dependency_service.active, original)
                self.assertEqual(dependency_service.saved, pending)
                self.assertTrue(dependency_service.restart_required)

    def test_appearance_save_does_not_require_dependency_restart(self):
        dependency_service = SettingsService(SettingsStore(self.path.with_name("settings.json")))
        AppearanceService(self.store).set_theme(Theme.LIGHT)
        self.assertFalse(dependency_service.restart_required)

    def test_invalid_document_falls_back_until_explicit_choice(self):
        for document in (b'broken', b'{"version":1,"theme":"system"}',
                         b'{"version":true,"theme":"light"}',
                         b'{"version":1,"theme":"light","theme":"dark"}',
                         b'{"version":2,"theme":"dark"}',
                         b'{"version":2,"theme":"dark","accent":"red"}',
                         b'{"version":2,"theme":"light","accent":"#12345678"}',
                         b'{"version":2,"theme":"dark","accent":true}',
                         b'{"version":3,"theme":"dark","accent":null}'):
            with self.subTest(document=document):
                previous_backups = set(self.path.parent.glob("*.bak"))
                self.path.write_bytes(document)
                service = AppearanceService(self.store)
                self.assertEqual(service.theme, Theme.DARK)
                self.assertIsNotNone(service.startup_error)
                self.assertEqual(self.path.read_bytes(), document)
                service.set_theme(Theme.LIGHT)
                self.assertIsNone(service.startup_error)
                self.assertEqual(self.store.load(), AppearancePreferences(Theme.LIGHT))
                backup, = set(self.path.parent.glob("*.bak")) - previous_backups
                self.assertEqual(backup.read_bytes(), document)

    def test_failed_save_preserves_previous_live_and_stored_theme(self):
        service = AppearanceService(self.store)
        service.set_theme(Theme.LIGHT)
        original = self.path.read_bytes()
        with patch("xenon.features.settings.persistence.store.os.replace", side_effect=PermissionError):
            with self.assertRaises(ConfigurationError):
                service.set_theme(Theme.DARK)
        self.assertEqual(service.theme, Theme.LIGHT)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob(".appearance-*.tmp")))

    def test_invalid_preference_cannot_be_saved(self):
        with self.assertRaises(ValidationError):
            AppearanceService(self.store).set_theme("system")
        self.assertFalse(self.path.exists())


    def test_legacy_appearance_read_only_then_backup_and_migrate(self):
        original = b'{ "theme": "light", "version": 1 }\n'
        self.path.write_bytes(original)
        service = AppearanceService(self.store)
        self.assertEqual(service.preferences, AppearancePreferences(Theme.LIGHT))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(list(self.path.parent.glob("*.bak")))

        service.set_accent("#Ab12cD")
        self.assertEqual(service.preferences, AppearancePreferences(Theme.LIGHT, "#AB12CD"))
        self.assertEqual(self.store.load(), service.preferences)
        backup, = self.path.parent.glob("appearance.json.v1-*.bak")
        self.assertEqual(backup.read_bytes(), original)

        service.set_theme(Theme.DARK)
        self.assertEqual(self.store.load(), AppearancePreferences(Theme.DARK, "#AB12CD"))
        service.set_accent(None)
        self.assertEqual(self.store.load(), AppearancePreferences())
        self.assertEqual(list(self.path.parent.glob("*.bak")), [backup])

    def test_failed_appearance_backup_leaves_legacy_bytes_and_live_choice(self):
        original = b'{"version":1,"theme":"light"}'
        self.path.write_bytes(original)
        service = AppearanceService(self.store)
        with patch("xenon.features.settings.persistence.store.os.fsync", side_effect=OSError):
            with self.assertRaises(ConfigurationError):
                service.set_accent("#AABBCC")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(service.preferences, AppearancePreferences(Theme.LIGHT))
        self.assertFalse(list(self.path.parent.glob("*.bak")))

    def test_failed_accent_write_preserves_both_preferences(self):
        service = AppearanceService(self.store)
        service.set_preferences(AppearancePreferences(Theme.LIGHT, "#ABCDEF"))
        original = self.path.read_bytes()
        with patch("xenon.features.settings.persistence.store.os.replace", side_effect=PermissionError):
            with self.assertRaises(ConfigurationError):
                service.set_accent(None)
        self.assertEqual(service.preferences, AppearancePreferences(Theme.LIGHT, "#ABCDEF"))
        self.assertEqual(self.path.read_bytes(), original)

    def test_invalid_accents_are_rejected_before_writing(self):
        for value in ("red", "#ABC", "#ABCDEF12", "#12AG56", False, 1, " #ABCDEF", "#ABCDEF\n"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    AppearanceService(self.store).set_accent(value)
                self.assertFalse(self.path.exists())


def _luminance(color):
    values = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return sum(
        weight * (value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)
        for weight, value in zip((0.2126, 0.7152, 0.0722), values)
    )


def _contrast(first, second):
    low, high = sorted((_luminance(first), _luminance(second)))
    return (high + 0.05) / (low + 0.05)


class TestThemeColors(unittest.TestCase):
    def test_text_and_semantic_colors_have_readable_contrast(self):
        for theme in Theme:
            colors = colors_for(theme)
            for foreground in ("TEXT_PRIMARY", "TEXT_SECONDARY", "TEXT_MUTED",
                               "SUCCESS", "WARNING", "ERROR", "INFO"):
                for background in ("BACKGROUND", "SURFACE", "SIDEBAR", "CONTROL"):
                    with self.subTest(theme=theme, foreground=foreground, background=background):
                        self.assertGreaterEqual(
                            _contrast(getattr(colors, foreground), getattr(colors, background)), 4.5
                        )
            self.assertGreaterEqual(_contrast(colors.SELECTION_TEXT, colors.SELECTION), 4.5)
            self.assertGreaterEqual(_contrast(colors.ACCENT, colors.SELECTED), 3)
            self.assertGreaterEqual(_contrast(colors.TEXT_PRIMARY, colors.PROGRESS_FILL), 4.5)
            self.assertGreaterEqual(_contrast(colors.FOCUS, colors.BACKGROUND), 3)

    def test_focus_indicator_contrasts_with_every_interactive_surface(self):
        for theme in Theme:
            colors = colors_for(theme)
            for background in ("BACKGROUND", "SIDEBAR", "SURFACE", "CONTROL",
                               "HOVER", "SELECTED", "PRESSED"):
                with self.subTest(theme=theme, background=background):
                    self.assertGreaterEqual(
                        _contrast(colors.FOCUS, getattr(colors, background)), 3
                    )


    def test_default_palettes_unchanged_and_custom_accents_readable(self):
        for theme, base in ((Theme.DARK, DARK_COLORS), (Theme.LIGHT, LIGHT_COLORS)):
            self.assertIs(colors_for(theme), base)
            for channels in product((0, 51, 102, 153, 204, 255), repeat=3):
                seed = "#" + "".join(f"{channel:02X}" for channel in channels)
                colors = colors_for(theme, seed)
                with self.subTest(theme=theme, seed=seed):
                    for role in ("BACKGROUND", "SIDEBAR", "SURFACE", "CONTROL", "SUCCESS",
                                 "WARNING", "ERROR", "INFO", "TEXT_PRIMARY", "TEXT_SECONDARY"):
                        self.assertEqual(getattr(colors, role), getattr(base, role))
                    for role in ("BACKGROUND", "SIDEBAR", "SURFACE", "CONTROL"):
                        self.assertGreaterEqual(_contrast(colors.ACCENT, getattr(colors, role)), 4.5)
                    for role in ("HOVER", "SELECTED", "PRESSED"):
                        background = getattr(colors, role)
                        self.assertGreaterEqual(_contrast(colors.FOCUS, background), 3)
                        self.assertGreaterEqual(_contrast(colors.TEXT_PRIMARY, background), 4.5)
                        self.assertGreaterEqual(_contrast(colors.TEXT_SECONDARY, background), 4.5)
                    self.assertGreaterEqual(_contrast(colors.SELECTION_TEXT, colors.SELECTION), 4.5)
                    self.assertGreaterEqual(_contrast(colors.TEXT_PRIMARY, colors.PROGRESS_FILL), 4.5)
