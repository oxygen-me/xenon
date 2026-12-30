"""Library preference recovery and atomic persistence, independent of Qt."""

from dataclasses import replace
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.features.library.domain.models import LibrarySort
from xenon.features.library.domain.preferences import DEFAULT_COLUMNS, DetailColumn, LibraryPreferences, LibraryView
from xenon.features.library.persistence.preferences import LibraryPreferencesStore
from xenon.shared.errors import ConfigurationError, ValidationError


class TestLibraryPreferences(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "library-preferences.json"
        self.store = LibraryPreferencesStore(self.path)

    def write(self, document):
        self.path.write_text(json.dumps(document), encoding="utf-8")

    def test_absent_and_corrupt_documents(self):
        self.assertEqual(self.store.load(), LibraryPreferences())
        self.assertFalse(self.path.exists())
        for text in ('{"version":1,', '{"version":1,"view":"grid","view":"details"}', '[]'):
            self.path.write_text(text, encoding="utf-8")
            self.assertEqual(self.store.load(), LibraryPreferences())
        self.store.save(replace(LibraryPreferences(), view=LibraryView.GRID))
        self.assertEqual(self.store.load().view, LibraryView.GRID)

    def test_round_trip(self):
        columns = (replace(DEFAULT_COLUMNS[-1], width=520, visible=False), *DEFAULT_COLUMNS[:-1])
        prefs = LibraryPreferences(LibraryView.GRID, LibrarySort.SIZE, True, True, columns)
        self.store.save(prefs)
        self.assertEqual(self.store.load(), prefs)
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8"))["version"], 1)

    def test_independent_invalid_fields_and_missing_columns(self):
        self.write({
            "version": 1, "view": "tiles", "sort": "duration", "descending": True,
            "thumbnails": 1, "columns": [
                {"key": "size", "width": 220, "visible": False},
                {"key": "size", "width": 400, "visible": True},
                {"key": "name", "width": True, "visible": False},
                {"key": "modified", "width": 30000, "visible": None},
                {"key": "not_a_column", "width": 100, "visible": True},
            ],
        })
        prefs = self.store.load()
        self.assertEqual(prefs.view, LibraryView.LIST)
        self.assertEqual(prefs.sort, LibrarySort.DURATION)
        self.assertTrue(prefs.descending)
        self.assertFalse(prefs.thumbnails)
        self.assertEqual(prefs.columns[:3], (
            DetailColumn("size", 220, False), DEFAULT_COLUMNS[0],
            next(column for column in DEFAULT_COLUMNS if column.key == "modified"),
        ))
        self.assertEqual({column.key for column in prefs.columns}, {column.key for column in DEFAULT_COLUMNS})

    def test_unknown_version_is_not_overwritten(self):
        self.write({"version": 2, "unknown": "future data"})
        original = self.path.read_bytes()
        with self.assertRaises(ConfigurationError):
            self.store.load()
        with self.assertRaises(ConfigurationError):
            self.store.save(LibraryPreferences())
        self.assertEqual(self.path.read_bytes(), original)

    def test_atomic_replace_failure_retains_previous_file(self):
        self.store.save(LibraryPreferences())
        original = self.path.read_bytes()
        with patch("xenon.features.library.persistence.preferences.os.replace", side_effect=OSError("denied")):
            with self.assertRaises(ConfigurationError):
                self.store.save(replace(LibraryPreferences(), view=LibraryView.DETAILS))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_invalid_write_does_not_replace_existing_preferences(self):
        self.store.save(LibraryPreferences())
        original = self.path.read_bytes()
        with self.assertRaises(ValidationError):
            self.store.save(replace(LibraryPreferences(), columns=(DetailColumn("name", -1, False),)))
        self.assertEqual(self.path.read_bytes(), original)
