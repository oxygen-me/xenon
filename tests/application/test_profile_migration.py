"""Layout migration is permanent and must never overwrite an existing profile."""

import json
import shutil
import sqlite3
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from xenon.application import profile_migration as migration
from xenon.application.profile_migration import (
    COMPLETION_MARKER, MIGRATION_ID, STAGING_PREFIX,
    ProfileMigrationError, ProfileState, inspect_profile, migrate_profile,
)


class TestProfileMigration(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.parent = Path(temporary.name)
        self.old = self.parent / "xenon-122"
        self.new = self.parent / "xenon"

    def write(self, root, name, data=b"data"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_fresh_discovery_does_not_create_paths(self):
        self.assertEqual(inspect_profile(self.old, self.new), ProfileState.FRESH)
        self.assertFalse(migrate_profile(self.old, self.new))
        self.assertEqual(list(self.parent.iterdir()), [])

    def test_canonical_profile_only_is_unchanged(self):
        state = self.write(self.new, "settings.json")
        self.assertEqual(inspect_profile(self.old, self.new), ProfileState.CANONICAL)
        self.assertFalse(migrate_profile(self.old, self.new))
        self.assertEqual(state.read_bytes(), b"data")
        self.assertFalse(self.old.exists())
        self.assertFalse((self.new / COMPLETION_MARKER).exists())

    def test_legacy_root_with_only_excluded_content_does_not_trigger_migration(self):
        self.write(self.old, "updates/running-setup.exe")
        self.write(self.old, "application.lock")
        self.write(self.old, "notes.txt")
        self.write(self.old, "library-thumbnails/cache.webp")
        self.assertEqual(inspect_profile(self.old, self.new), ProfileState.FRESH)
        self.assertFalse(migrate_profile(self.old, self.new))

    def test_copy_all_owned_entries_and_preserve_source(self):
        entries = (
            "settings.json", "appearance.json", "library.sqlite3",
            "library.sqlite3-wal", "library.sqlite3-journal",
            "library-preferences.json", "torrents.json", "torrents.json.resume/a.bin",
            "tools/ffmpeg/bin/ffmpeg.exe", "tools/.pending-ffmpeg/bin/ffprobe.exe",
            "tools/.backup-yt-dlp/.xenon-installation.json",
            "tools/yt-dlp/yt-dlp.exe",
        )
        excluded = ("application.lock", "updates/running-setup.exe", "library.sqlite3-shm",
                    "library-thumbnails/cache.webp", "user-files/video.mkv")
        for name in (*entries, *excluded):
            self.write(self.old, name, name.encode())
        (self.old / "tools" / "empty").mkdir()

        self.assertEqual(inspect_profile(self.old, self.new), ProfileState.LEGACY)
        self.assertTrue(migrate_profile(self.old, self.new))

        for name in entries:
            self.assertEqual((self.new / name).read_bytes(), name.encode())
        for name in excluded:
            self.assertFalse((self.new / name).exists())
        for name in (*entries, *excluded):
            self.assertEqual((self.old / name).read_bytes(), name.encode())
        self.assertTrue((self.new / "tools" / "empty").is_dir())
        marker = json.loads((self.new / COMPLETION_MARKER).read_bytes())
        self.assertEqual(marker["migration"], MIGRATION_ID)
        self.assertEqual(set(marker["entries"]), {name.split("/")[0] for name in entries})

    def test_actual_sqlite_wal_snapshot_retains_committed_records(self):
        # Snapshot a database with a committed, uncheckpointed WAL to model
        # recovery after a previous process stopped without a normal close.
        fixture = self.parent / "fixture.sqlite3"
        source = sqlite3.connect(fixture)
        try:
            self.assertEqual(source.execute("PRAGMA journal_mode=WAL").fetchone()[0], "wal")
            source.execute("PRAGMA wal_autocheckpoint=0")
            source.execute("CREATE TABLE entries (path TEXT)")
            source.execute("INSERT INTO entries VALUES (?)", (r"C:\Media\xenon-122\sample.mkv",))
            source.commit()
            self.old.mkdir()
            shutil.copyfile(fixture, self.old / "library.sqlite3")
            shutil.copyfile(fixture.with_name(fixture.name + "-wal"),
                            self.old / "library.sqlite3-wal")
        finally:
            source.close()
        self.assertTrue(migrate_profile(self.old, self.new))
        target = sqlite3.connect(self.new / "library.sqlite3")
        try:
            self.assertEqual(target.execute("SELECT path FROM entries").fetchall(),
                             [(r"C:\Media\xenon-122\sample.mkv",)])
            self.assertEqual(target.execute("PRAGMA quick_check").fetchone(), ("ok",))
        finally:
            target.close()

    def test_orphan_recovery_data_blocks_migration(self):
        for name in ("library.sqlite3-wal", "library.sqlite3-journal", "torrents.json.resume/a.bin"):
            with self.subTest(name=name):
                path = self.write(self.old, name)
                with self.assertRaises(ProfileMigrationError):
                    migrate_profile(self.old, self.new)
                self.assertFalse(self.new.exists())
                path.unlink()

    def test_rebase_only_exact_copied_managed_paths(self):
        ffmpeg = self.write(self.old, "tools/ffmpeg/bin/ffmpeg.exe")
        ytdlp = self.write(self.old, "tools/yt-dlp/yt-dlp.exe")
        original = {"version": 1, "ffmpeg_directory": str(ffmpeg.parent), "ytdlp_path": str(ytdlp)}
        self.write(self.old, "settings.json", json.dumps(original).encode())
        self.assertTrue(migrate_profile(self.old, self.new))
        self.assertEqual(json.loads((self.old / "settings.json").read_bytes()), original)
        self.assertEqual(json.loads((self.new / "settings.json").read_bytes()), {
            "version": 1, "ffmpeg_directory": str(self.new / "tools/ffmpeg/bin"),
            "ytdlp_path": str(self.new / "tools/yt-dlp/yt-dlp.exe"),
        })

    def test_external_and_missing_managed_paths_unchanged(self):
        external = self.parent / "elsewhere" / "xenon-122" / "bin"
        absent = self.old / "tools/yt-dlp/yt-dlp.exe"
        raw = json.dumps({"version": 1, "ffmpeg_directory": str(external),
                          "ytdlp_path": str(absent)}).encode()
        self.write(self.old, "settings.json", raw)
        self.assertTrue(migrate_profile(self.old, self.new))
        self.assertEqual((self.new / "settings.json").read_bytes(), raw)

    def test_invalid_and_future_settings_are_preserved(self):
        for raw in (b"corrupt", b'{"version":2}',
                    b'{"version":1,"version":1,"ffmpeg_directory":null,"ytdlp_path":null}'):
            with self.subTest(raw=raw):
                self.write(self.old, "settings.json", raw)
                self.assertTrue(migrate_profile(self.old, self.new))
                self.assertEqual((self.new / "settings.json").read_bytes(), raw)
                shutil.rmtree(self.new)

    def test_repeat_launch_never_reimports_legacy(self):
        self.write(self.old, "settings.json", b"old")
        self.assertTrue(migrate_profile(self.old, self.new))
        self.write(self.new, "settings.json", b"newer")
        self.write(self.old, "settings.json", b"other")
        with patch.object(migration, "_inventory", side_effect=AssertionError("unexpected scan")):
            self.assertEqual(inspect_profile(self.old, self.new), ProfileState.CANONICAL)
            self.assertFalse(migrate_profile(self.old, self.new))
        self.assertEqual((self.new / "settings.json").read_bytes(), b"newer")

    def test_independent_profiles_or_preexisting_empty_target_conflict(self):
        self.write(self.old, "settings.json", b"old")
        self.new.mkdir()
        with self.assertRaisesRegex(ProfileMigrationError, "Conflicting profiles"):
            migrate_profile(self.old, self.new)
        self.assertEqual(list(self.new.iterdir()), [])
        self.write(self.new, "settings.json", b"new")
        with self.assertRaisesRegex(ProfileMigrationError, "Conflicting profiles"):
            migrate_profile(self.old, self.new)
        self.assertEqual((self.new / "settings.json").read_bytes(), b"new")
        self.assertEqual((self.old / "settings.json").read_bytes(), b"old")

    def test_invalid_or_inconsistent_marker_blocks_open(self):
        self.write(self.old, "settings.json")
        self.write(self.new, COMPLETION_MARKER, b"broken")
        with self.assertRaisesRegex(ProfileMigrationError, "Invalid migration"):
            inspect_profile(self.old, self.new)
        self.write(self.new, COMPLETION_MARKER, json.dumps({
            "migration": MIGRATION_ID, "entries": ["settings.json"],
        }).encode())
        with self.assertRaisesRegex(ProfileMigrationError, "no recognized state"):
            inspect_profile(self.old, self.new)

    def assert_source_only(self):
        self.assertEqual((self.old / "settings.json").read_bytes(), b"original")
        self.assertFalse(self.new.exists())
        self.assertEqual(list(self.parent.glob(STAGING_PREFIX + "*")), [])

    def test_insufficient_disk_space(self):
        self.write(self.old, "settings.json", b"original")
        with patch.object(migration.shutil, "disk_usage", return_value=SimpleNamespace(free=0)):
            with self.assertRaisesRegex(ProfileMigrationError, "Insufficient disk space"):
                migrate_profile(self.old, self.new)
        self.assert_source_only()

    def test_failed_copy_and_retry(self):
        self.write(self.old, "settings.json", b"original")
        self.write(self.old, "tools/ffmpeg/bin/ffmpeg.exe")
        with patch.object(migration.shutil, "copyfileobj", side_effect=OSError("disk failure")):
            with self.assertRaisesRegex(ProfileMigrationError, "legacy profile was left intact"):
                migrate_profile(self.old, self.new)
        self.assert_source_only()
        self.assertTrue(migrate_profile(self.old, self.new))

    def test_corrupt_copy_does_not_publish(self):
        self.write(self.old, "settings.json", b"original")
        def corrupt(reader, writer):
            writer.write(b"corrupt")
        with patch.object(migration.shutil, "copyfileobj", side_effect=corrupt):
            with self.assertRaisesRegex(ProfileMigrationError, "verification failed"):
                migrate_profile(self.old, self.new)
        self.assert_source_only()

    def test_reports_verified_progress_and_only_completes_after_publication(self):
        self.write(self.old, "settings.json", b"original")
        self.write(self.old, "tools/ffmpeg/bin/ffmpeg.exe", b"binary")
        events = []

        def report(percent, message):
            events.append((percent, message))
            if percent == 100:
                self.assertTrue((self.new / COMPLETION_MARKER).exists())

        self.assertTrue(migrate_profile(self.old, self.new, progress=report))
        values = [percent for percent, _ in events if percent is not None]
        self.assertIsNone(events[0][0])
        self.assertEqual(values[0], 0)
        self.assertEqual(values[-1], 100)
        self.assertEqual(values, sorted(values))
        self.assertTrue(any(0 < percent < 97 for percent in values))

    def test_failed_migration_never_reports_completion(self):
        self.write(self.old, "settings.json", b"original")
        events = []
        with patch.object(migration.shutil, "copyfileobj", side_effect=OSError("copy failed")):
            with self.assertRaises(ProfileMigrationError):
                migrate_profile(self.old, self.new, progress=lambda *event: events.append(event))
        self.assertNotIn(100, [percent for percent, _ in events])
        self.assertFalse(self.new.exists())

    def test_source_changes_during_copy(self):
        self.write(self.old, "settings.json", b"original")
        original_copy = migration._copy_verified
        def changed(*args):
            original_copy(*args)
            self.write(self.old, "appearance.json", b"new state")
        with patch.object(migration, "_copy_verified", side_effect=changed):
            with self.assertRaisesRegex(ProfileMigrationError, "changed during migration"):
                migrate_profile(self.old, self.new)
        self.assert_source_only()
        self.assertEqual((self.old / "appearance.json").read_bytes(), b"new state")

    def test_failed_publication_cleans_only_own_stage(self):
        self.write(self.old, "settings.json", b"original")
        unrelated = self.write(self.parent / (STAGING_PREFIX + "interrupted"), "data")
        with patch.object(Path, "rename", side_effect=OSError("locked")):
            with self.assertRaises(ProfileMigrationError):
                migrate_profile(self.old, self.new)
        self.assertFalse(self.new.exists())
        self.assertEqual(unrelated.read_bytes(), b"data")
        self.assertEqual(list(self.parent.glob(STAGING_PREFIX + "*")), [unrelated.parent])
        self.assertTrue(migrate_profile(self.old, self.new))

    def test_abandoned_stage_without_source_or_target_blocks_fresh_start(self):
        self.write(self.parent / (STAGING_PREFIX + "interrupted"), "data")
        with self.assertRaisesRegex(ProfileMigrationError, "Unpublished profile migration"):
            inspect_profile(self.old, self.new)
        self.assertFalse(self.new.exists())

    def test_destination_appearing_mid_migration_is_not_overwritten(self):
        self.write(self.old, "settings.json", b"original")
        original_write = migration._write_json
        def collide(*args, **kwargs):
            original_write(*args, **kwargs)
            self.write(self.new, "settings.json", b"independent")
        with patch.object(migration, "_write_json", side_effect=collide):
            with self.assertRaisesRegex(ProfileMigrationError, "Destination appeared"):
                migrate_profile(self.old, self.new)
        self.assertEqual((self.new / "settings.json").read_bytes(), b"independent")
        self.assertEqual((self.old / "settings.json").read_bytes(), b"original")

    def test_symlinked_managed_entry_refused(self):
        self.write(self.old, "settings.json", b"original")
        external = self.write(self.parent, "external.exe")
        linked = self.old / "tools/ffmpeg.exe"
        linked.parent.mkdir()
        try:
            linked.symlink_to(external)
        except OSError:
            self.skipTest("Symlink creation unavailable.")
        with self.assertRaisesRegex(ProfileMigrationError, "Unsafe profile entry"):
            migrate_profile(self.old, self.new)
        self.assert_source_only()
        self.assertEqual(external.read_bytes(), b"data")

    def test_wrong_root_type_refused(self):
        self.write(self.parent, "xenon-122")
        with self.assertRaisesRegex(ProfileMigrationError, "Unsafe profile entry"):
            inspect_profile(self.old, self.new)

    def test_non_sibling_roots_refused(self):
        with self.assertRaisesRegex(ProfileMigrationError, "absolute siblings"):
            inspect_profile(self.old, self.new / "nested")


if __name__ == "__main__":
    unittest.main()
