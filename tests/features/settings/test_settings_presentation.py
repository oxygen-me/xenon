"""Headless checks for settings configuration and restart summaries."""

from pathlib import Path
import unittest

from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.presentation.formatting import (
    active_saved_description, draft_has_changes, path_summary, restart_notice,
)


class SettingsPresentationTests(unittest.TestCase):
    def test_automatic_and_custom_path_summary(self):
        self.assertEqual(path_summary(ApplicationSettings()), "Automatic discovery for both tools.")
        self.assertEqual(
            path_summary(ApplicationSettings(ffmpeg_directory=Path("tools"))),
            "FFmpeg: Custom path · yt-dlp: Automatic",
        )

    def test_dirty_draft_does_not_require_restart_until_saved(self):
        saved = ApplicationSettings(ffmpeg_directory=Path("tools"))
        self.assertFalse(draft_has_changes("tools", "", saved))
        self.assertTrue(draft_has_changes("", "", saved))
        self.assertEqual(restart_notice(startup_error=None, restart_required=False,
                                        installed=False, pending_replacement=False), "")

    def test_active_saved_difference_is_explicit(self):
        active = ApplicationSettings()
        saved = ApplicationSettings(ytdlp_path=Path("yt-dlp.exe"))
        self.assertEqual(active_saved_description(active, active), "")
        description = active_saved_description(active, saved)
        self.assertIn("Running configuration:", description)
        self.assertIn("yt-dlp: Automatic discovery", description)
        self.assertIn("Saved for next restart:", description)
        self.assertIn("yt-dlp: yt-dlp.exe", description)

    def test_restart_notice_for_saved_and_managed_changes(self):
        for saved, installed, pending in ((True, False, False), (False, True, False), (False, False, True)):
            with self.subTest(saved=saved, installed=installed, pending=pending):
                self.assertEqual(restart_notice(startup_error=None, restart_required=saved,
                                                installed=installed, pending_replacement=pending),
                                 "Restart required.")

    def test_recovery_notice_respects_protected_file(self):
        notice = restart_notice(startup_error="Invalid settings", restart_required=True,
                                installed=False, pending_replacement=False)
        self.assertIn("existing file is protected", notice)
        self.assertNotIn("Restart required", notice)
        self.assertIn("Restart required", restart_notice(startup_error="Invalid settings",
                      restart_required=True, installed=True, pending_replacement=False))


if __name__ == "__main__":
    unittest.main()
