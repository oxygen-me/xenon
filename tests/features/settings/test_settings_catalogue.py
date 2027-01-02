"""Search metadata and scheduler bound coverage."""

from dataclasses import fields
from unittest import TestCase

from xenon.features.settings.presentation.catalogue import ENTRIES, SCHEDULING_ENTRIES, SettingsCategory
from xenon.shared.tasks.preferences import SCHEDULING_MAXIMUMS, SchedulingPreferences


class TestSettingsCatalogue(TestCase):
    def matches(self, query):
        return {entry.key for entry in ENTRIES.values() if entry.matches(query)}

    def test_scheduling_metadata_covers_schema(self):
        keys = {field.name for field in fields(SchedulingPreferences)}
        self.assertEqual(keys, set(SCHEDULING_MAXIMUMS))
        self.assertEqual(keys, {entry.key for entry in SCHEDULING_ENTRIES})
        self.assertEqual(len(SCHEDULING_ENTRIES), len(keys))
        self.assertTrue(all(entry.category is SettingsCategory.TASKS for entry in SCHEDULING_ENTRIES))

    def test_searches_actual_metadata(self):
        self.assertEqual(self.matches("  Dark THEME "), {"theme"})
        self.assertEqual(self.matches("accent palette"), {"accent"})
        self.assertEqual(self.matches("YT-DLP executable"), {"ytdlp_path"})
        self.assertEqual(self.matches("gyan essentials"), {"ffmpeg_tool"})
        self.assertEqual(self.matches("upstream releases"), {"ytdlp_tool"})
        self.assertEqual(self.matches("custom tool paths"), {"ffmpeg_path", "ytdlp_path"})
        self.assertEqual(self.matches("release page"), {"application_updates"})
        self.assertEqual(self.matches("concurrency"), {entry.key for entry in SCHEDULING_ENTRIES})
        self.assertEqual(self.matches("simultaneous direct"), {"max_concurrent_downloads"})
        self.assertEqual(self.matches("default download folder"), {"download_directory"})
        self.assertEqual(self.matches("default export folder"), {"export_directory"})

    def test_unknown_query_and_empty_query(self):
        self.assertEqual(self.matches("concurrency unicorn"), set())
        self.assertEqual(self.matches(""), set(ENTRIES))
