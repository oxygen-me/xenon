"""Combined Library filters with literal, bounded SQLite queries."""

from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenon.features.library.domain.models import (
    MAX_LIBRARY_VALUE, LibraryAvailability, LibraryEntry, LibraryFilters, LibraryMediaType,
    LibraryQuery, LibrarySort, validate_library_filters,
)
from xenon.features.library.persistence.store import LibraryStore
from xenon.features.library.presentation.filter_values import (
    duration_bound_text, modified_bound_text, parse_duration, parse_filter_fields,
    parse_modified, parse_size, size_bound_text,
)
from xenon.shared.errors import ValidationError


class TestLibraryFilters(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.store = LibraryStore(Path(directory.name) / "library.sqlite3")
        self.video = LibraryEntry(Path(r"C:\Media\Movies\A.MP4"), 100, 10, 30,
                                  video_codec="H264", audio_codec="aac")
        self.audio = LibraryEntry(Path(r"C:\Media\Tracks\B.MP3"), 200, 20, 60,
                                  audio_codec="MP3", missing=True)
        self.unknown = LibraryEntry(Path(r"C:\Media\notes.txt"), 0, 0)
        self.sibling = LibraryEntry(Path(r"C:\MediaBackup\C.mp4"), 100, 10, 30,
                                    video_codec="h264")
        self.other_drive = LibraryEntry(Path(r"D:\Media\D.mp4"), 100, 10, 30, video_codec="h264")
        self.same_name = LibraryEntry(Path(r"C:\Media\Another\A.MP4"), 100, 10, 30,
                                       video_codec="h264", missing=True)
        for entry in (self.video, self.audio, self.unknown, self.sibling, self.other_drive, self.same_name):
            self.store.save(entry)

    def query(self, **filters):
        return self.store.query(LibraryQuery(filters=LibraryFilters(**filters)))

    def test_extension_and_codec_any_match(self):
        self.assertEqual(set(self.query(extensions=("MP4", ".mp3"))),
                         {self.video, self.audio, self.sibling, self.other_drive, self.same_name})
        self.assertEqual(set(self.query(codecs=("AAC", "mp3"))), {self.video, self.audio})
        self.assertEqual(self.query(codecs=("avc",)), ())
        self.assertEqual(self.query(codecs=("h264') OR 1=1 --",)), ())

    def test_location_respects_folder_boundaries_and_drive(self):
        expected = {self.video, self.audio, self.unknown, self.same_name}
        for location in ("c:/media", "C:\\MEDIA\\", r"C:\Media\."):
            self.assertEqual(set(self.query(location=location)), expected)
        self.assertEqual(self.query(location=r"C:\Media\Movies"), (self.video,))
        self.assertEqual(set(self.query(location="C:/")), expected | {self.sibling})
        self.assertEqual(self.query(location=r"C:\Media\MoviesBackup"), ())

    def test_numeric_ranges_are_inclusive_and_exclude_unknown_duration(self):
        self.assertEqual(self.query(min_size=0, max_size=0), (self.unknown,))
        self.assertEqual(self.query(min_size=200, max_size=200), (self.audio,))
        self.assertEqual(self.query(min_duration=60, max_duration=60), (self.audio,))
        self.assertNotIn(self.unknown, self.query(min_duration=0))
        self.assertNotIn(self.unknown, self.query(max_duration=100))
        self.assertEqual(self.query(min_modified_ns=20, max_modified_ns=20), (self.audio,))

    def test_combine_every_filter_with_search_availability_category_and_sort(self):
        filters = LibraryFilters(extensions=("mp4", "mp3"), location="C:/Media",
                                 codecs=("h264", "aac"), min_size=100, max_size=200,
                                 min_duration=30, max_duration=60,
                                 min_modified_ns=10, max_modified_ns=20)
        query = LibraryQuery(search="Media/Movies", media_type=LibraryMediaType.VIDEO,
                             availability=LibraryAvailability.AVAILABLE, sort=LibrarySort.SIZE,
                             descending=True, filters=filters)
        self.assertEqual(self.store.query(query), (self.video,))
        # A canonical key tie-breaker remains stable for both sort directions.
        for descending in (False, True):
            query = LibraryQuery(sort=LibrarySort.SIZE, descending=descending, filters=filters)
            self.assertEqual(self.store.query(query), (self.same_name, self.video))

    def test_invalid_filters_are_rejected_before_storage_access(self):
        for filters in (
            LibraryFilters(extensions="mp4"), LibraryFilters(extensions=("",)),
            LibraryFilters(extensions=("file.mp4",)), LibraryFilters(extensions=(".mp4/mkv",)),
            LibraryFilters(codecs=(None,)), LibraryFilters(location="Media"),
            LibraryFilters(location=r"\\server\share"), LibraryFilters(location=r"C:\Media\.."),
            LibraryFilters(min_size=True), LibraryFilters(min_size=-1),
            LibraryFilters(min_size=MAX_LIBRARY_VALUE + 1),
            LibraryFilters(min_size=2, max_size=1), LibraryFilters(min_duration=float("nan")),
            LibraryFilters(max_duration=float("inf")), LibraryFilters(max_duration=-1),
            LibraryFilters(min_modified_ns=10, max_modified_ns=9),
        ):
            with self.subTest(filters=filters), self.assertRaises(ValidationError):
                validate_library_filters(filters)


class TestFilterValues(unittest.TestCase):
    def test_sizes_and_rounding(self):
        self.assertEqual(parse_size("2", upper=False), 2 * 1024**2)
        self.assertEqual(parse_size("2 GB", upper=True), 2_000_000_000)
        self.assertEqual(parse_size("0.1 MiB", upper=False), 104858)
        self.assertEqual(parse_size("0.1 MiB", upper=True), 104857)
        for value in (0, 123, 2 * 1024**2, MAX_LIBRARY_VALUE):
            self.assertEqual(parse_size(size_bound_text(value), upper=False), value)
        for value in ("-1", "1e6", "5 bananas", "nan"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_size(value, upper=False)

    def test_duration_formats(self):
        self.assertEqual(parse_duration("1:01:30.5"), 3690.5)
        self.assertEqual(parse_duration("90:00"), 5400)
        self.assertEqual(parse_duration("0.25"), 0.25)
        self.assertEqual(parse_duration(duration_bound_text(0.25)), 0.25)
        self.assertIsNone(parse_duration(""))
        for value in ("-3", "2:60", "1:60:00", "foo"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_duration(value)

    def test_local_calendar_day_inclusive(self):
        day = datetime(2025, 3, 9)
        lower = int(day.timestamp()) * 1_000_000_000
        upper = int((day + timedelta(days=1)).timestamp()) * 1_000_000_000 - 1
        self.assertEqual(parse_modified("2025-03-09", upper=False), lower)
        self.assertEqual(parse_modified("2025-03-09", upper=True), upper)
        self.assertEqual(modified_bound_text(upper), "2025-03-09")
        for value in ("2025-02-30", "20250309", "9999-12-31"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                parse_modified(value, upper=False)

    def test_parse_combined_values_and_reject_reversed_ranges(self):
        filters = parse_filter_fields(extensions="MP4, .mkv, mp4", codecs="AAC, H264",
                                      location="C:/Media", min_size="1 B", max_duration="1:00")
        self.assertEqual(filters.extensions, (".mp4", ".mkv"))
        self.assertEqual(filters.codecs, ("aac", "h264"))
        self.assertEqual(filters.min_size, 1)
        self.assertEqual(filters.max_duration, 60)
        self.assertEqual(filters.active_count, 5)
        self.assertEqual(parse_filter_fields(), LibraryFilters())
        with self.assertRaises(ValidationError):
            parse_filter_fields(min_modified="2025-03-10", max_modified="2025-03-09")
        with self.assertRaises(ValidationError):
            parse_filter_fields(min_size="2 GiB", max_size="1 MiB")
