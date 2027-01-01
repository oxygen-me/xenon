"""Headless classification, version-1 storage and literal path-search regressions."""

from dataclasses import replace
from pathlib import Path
import sqlite3
import stat
import tempfile
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from xenon.features.library.application import service as library_service
from xenon.features.library.domain.categories import LibraryMediaType, file_category
from xenon.features.library.domain import models as library_models
from xenon.features.library.domain.models import LibraryEntry, LibraryQuery, entry_from_media
from xenon.features.library.persistence.store import LibraryStore, SCHEMA_VERSION
from xenon.features.library.presentation.formatting import media_type_text
from xenon.infrastructure.media.ffprobe.parser import parse_media_info
from xenon.shared.errors import MediaProbeError, ValidationError
from xenon.shared.tasks.context import TaskContext


class LibraryCategoryTests(unittest.TestCase):
    def test_category_resolution(self):
        for name, expected in (
            ("movie.MKV", LibraryMediaType.VIDEO),
            ("track.FLAC", LibraryMediaType.AUDIO),
            ("cover.PNG", LibraryMediaType.IMAGE),
            ("captions.srt", LibraryMediaType.SUBTITLE),
            ("notes.pdf", LibraryMediaType.DOCUMENT),
            ("program.py", LibraryMediaType.CODE),
            ("source.cpp", LibraryMediaType.CODE),
            ("archive.zip", LibraryMediaType.ARCHIVE),
            ("library.dll", LibraryMediaType.BINARY),
            ("opaque", LibraryMediaType.UNKNOWN),
        ):
            with self.subTest(name=name):
                self.assertIs(file_category(name), expected)

    def test_media_metadata_and_extension_precedence(self):
        self.assertIs(file_category("movie.ogg", "theora", "vorbis"), LibraryMediaType.VIDEO)
        self.assertIs(file_category("cover.png", "png", width=100), LibraryMediaType.IMAGE)
        self.assertIs(file_category("audio.custom", audio_codec="aac"), LibraryMediaType.AUDIO)
        self.assertIs(file_category("cover.flac", "mjpeg", "flac", 300, 300), LibraryMediaType.AUDIO)
        self.assertIs(file_category("movie.ogg", "av1", "opus"), LibraryMediaType.VIDEO)
        self.assertIs(file_category("library.dll", "h264"), LibraryMediaType.BINARY)
        self.assertIs(file_category("source.ts"), LibraryMediaType.UNKNOWN)
        self.assertIs(file_category("movie.ts", "h264"), LibraryMediaType.VIDEO)

    def test_attached_picture_is_not_indexed_as_video(self):
        path = Path(r"C:\Music\cover.custom")
        info = parse_media_info({
            "format": {"filename": str(path), "format_name": "mp3", "duration": "12"},
            "streams": [
                {"index": 0, "codec_type": "video", "codec_name": "mjpeg",
                 "width": 256, "height": 256, "disposition": {"attached_pic": 1}},
                {"index": 1, "codec_type": "audio", "codec_name": "mp3"},
            ],
        })
        self.assertTrue(info.video_streams[0].attached_pic)
        entry = entry_from_media(path, info, size=1024, modified_ns=123)
        self.assertIs(entry.category, LibraryMediaType.AUDIO)
        self.assertIsNone(entry.video_codec)
        self.assertIsNone(entry.width)
        self.assertTrue(entry.can_convert)

    def test_actual_media_metadata_required_for_actions(self):
        basic = LibraryEntry(Path(r"C:\Media\movie.mp4"), 1, 1)
        self.assertFalse(basic.can_inspect)
        self.assertFalse(basic.can_convert)
        image = LibraryEntry(Path(r"C:\Media\cover.png"), 1, 1, video_codec="png")
        self.assertTrue(image.can_inspect)
        self.assertFalse(image.can_convert)
        binary = LibraryEntry(Path(r"C:\Media\library.dll"), 1, 1, video_codec="h264")
        self.assertFalse(binary.can_inspect)
        self.assertFalse(binary.can_convert)

    def test_edit_action_requires_timed_media_metadata(self):
        basic = LibraryEntry(Path(r"C:\Media\movie.mp4"), 100, 1)
        self.assertFalse(basic.can_edit)
        self.assertFalse(replace(basic, video_codec="h264").can_edit)
        self.assertTrue(replace(basic, video_codec="h264", duration=1).can_edit)
        self.assertFalse(replace(basic, path=basic.path.with_suffix(".png"),
                                 video_codec="png", duration=1).can_edit)

    def test_immutable_entry_reuses_validated_identity_and_category(self):
        entry = LibraryEntry(Path(r"C:\Media\Track.MP3"), 100, 20)
        with patch.object(library_models, "library_path_key",
                          wraps=library_models.library_path_key) as key:
            library_models.validate_library_entry(entry)
            self.assertEqual(entry.path_key, r"c:\media\track.mp3")
            self.assertEqual(entry.path_key, r"c:\media\track.mp3")
            key.assert_called_once_with(entry.path)
        self.assertIs(entry.category, LibraryMediaType.AUDIO)
        changed = replace(entry, path=Path(r"C:\Media\Clip.MP4"))
        self.assertEqual(changed.path_key, r"c:\media\clip.mp4")
        self.assertIs(changed.category, LibraryMediaType.VIDEO)
        with self.assertRaises(ValidationError):
            library_models.validate_library_entry(replace(entry, path=Path("relative.mp3")))

    def test_persisted_path_key_still_requires_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.sqlite3"
            store = LibraryStore(path)
            store.save(LibraryEntry(Path(r"C:\Media\Track.MP3"), 100, 20))
            with sqlite3.connect(path) as connection:
                connection.execute("UPDATE entries SET path_key = ?", (r"c:\media\wrong.mp3",))
            connection.close()
            with self.assertRaisesRegex(ValidationError, "path key"):
                store.load()

    def test_original_schema_and_records_are_preserved(self):
        # Use the original 1.0.0 schema, not schema creation from the new store.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "library.sqlite3"
            source = r"C:\Users\Example\Downloads\Matroska\hello.mkv"
            legacy_artwork = r"C:\Music\song.mp3"
            with sqlite3.connect(path) as connection:
                connection.execute("""CREATE TABLE entries (
                    path_key TEXT PRIMARY KEY NOT NULL,
                    path TEXT NOT NULL, size INTEGER NOT NULL CHECK(size >= 0),
                    modified_ns INTEGER NOT NULL CHECK(modified_ns >= 0),
                    duration REAL, format_name TEXT, video_codec TEXT, audio_codec TEXT,
                    width INTEGER, height INTEGER, missing INTEGER NOT NULL CHECK(missing IN (0, 1))
                )""")
                connection.executemany(
                    "INSERT INTO entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (source.lower(), source, 1024, 123, 2.5, "matroska", "h264", "aac", 1920, 1080, 0),
                        (legacy_artwork.lower(), legacy_artwork, 2048, 234, 60.0, "mp3", "mjpeg", "mp3", 256, 256, 1),
                    ],
                )
                connection.execute("PRAGMA user_version = 1")
                original = connection.execute("SELECT * FROM entries ORDER BY path_key").fetchall()
            connection.close()
            store = LibraryStore(path)
            video = store.get(Path(source))
            audio = store.get(Path(legacy_artwork))
            self.assertEqual(video.duration, 2.5)
            self.assertEqual(audio.video_codec, "mjpeg")  # legacy data is untouched
            self.assertTrue(audio.missing)
            self.assertIs(audio.category, LibraryMediaType.AUDIO)
            self.assertEqual(store.query(LibraryQuery(search="DOWNLOADS/matroska")), (video,))
            self.assertEqual(store.query(LibraryQuery(search="downloads")), (video,))
            self.assertEqual(store.query(LibraryQuery(search=r"Downloads\Matroska")), (video,))
            self.assertEqual(store.query(LibraryQuery(media_type=LibraryMediaType.AUDIO)), (audio,))
            self.assertEqual(store.query(LibraryQuery(media_type=LibraryMediaType.VIDEO)), (video,))
            with sqlite3.connect(path) as connection:
                self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 1)
                self.assertEqual(connection.execute("SELECT * FROM entries ORDER BY path_key").fetchall(), original)
            connection.close()
            self.assertEqual(SCHEMA_VERSION, 1)
            basic = LibraryEntry(Path(r"C:\Users\Example\Downloads\library.dll"), 1, 2)
            store.save(basic)
            self.assertEqual(store.query(LibraryQuery(media_type=LibraryMediaType.BINARY)), (basic,))
            self.assertEqual(store.get(basic.path), basic)
            self.assertEqual(media_type_text(basic), "Binary / system")
            self.assertEqual(set(store.query(LibraryQuery(search="downloads"))), {video, basic})

    def test_service_basic_records_and_media_failure(self):
        # The production path inspector intentionally rejects POSIX paths.
        # Use simulated validated Windows files with a real SQLite catalog.
        with tempfile.TemporaryDirectory() as tmp:
            store = LibraryStore(Path(tmp) / "library.sqlite3")
            probe = Mock()
            probe.probe.side_effect = MediaProbeError("not media")
            service = library_service.LibraryService(store, probe, Mock())
            context = TaskContext(Event(), Mock())
            doc = Path(r"C:\Media\notes.txt")
            binary = Path(r"C:\Media\library.dll")
            unknown = Path(r"C:\Media\unknown.custom")
            ambiguous = Path(r"C:\Media\source.ts")
            video = Path(r"C:\Media\movie.mp4")
            paths = (doc, binary, unknown, ambiguous, video)
            attrs = SimpleNamespace(st_mode=stat.S_IFREG, st_size=12, st_mtime_ns=10)
            with (
                patch.object(library_service, "discover_files", return_value=iter(paths)),
                patch.object(library_service, "inspect_path", return_value=attrs),
            ):
                result = service._import(context, paths)
                self.assertEqual(result.indexed, 4)
                self.assertEqual([path for path, _ in result.failures], [video])
                self.assertEqual(
                    [call.args[0] for call in probe.probe.call_args_list],
                    [unknown, ambiguous, video],
                )
                for path in paths[:-1]:
                    entry = store.get(path)
                    self.assertFalse(entry.has_media_metadata)
                    self.assertFalse(entry.can_inspect)
                    self.assertFalse(entry.can_convert)
                self.assertIsNone(store.get(video))
                probe.reset_mock()
                attrs.st_size = 24
                result = service._refresh(context)
                self.assertEqual(result.indexed, 4)
                self.assertFalse(result.failures)
                self.assertEqual([call.args[0] for call in probe.probe.call_args_list], [ambiguous])


if __name__ == "__main__":
    unittest.main()
