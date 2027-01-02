"""Restart-bound retirement and offline rollback of recorded managed copies."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch

from xenon.infrastructure.dependencies import installer
from xenon.shared.dependencies import ArchivedDependency, ManagedOperation, dependency_spec
from xenon.shared.errors import OperationCancelledError, OperationError
from xenon.shared.tasks.context import TaskContext


class TestManagedLifecycle(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / "tools"
        self.root.mkdir()
        self.cancel = Event()
        self.context = TaskContext(self.cancel, Mock())

    def create(self, directory, tool, version=None, payload=b"example"):
        for name in dependency_spec(tool).executables:
            file = directory / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(payload)
        if version is not None:
            installer._record(directory, tool, version, self.context)
        return directory

    def archive(self, tool, version, archive_id="1" * 32, payload=b"old"):
        path = self.create(self.root / f".previous-{tool}-{archive_id}", tool, version, payload)
        return path, ArchivedDependency(archive_id, version)

    def test_remove_then_restore_both_tools(self):
        for tool in installer.TOOLS:
            with self.subTest(tool=tool):
                target = self.create(self.root / tool, tool, "v1")
                external = self.create(self.root.parent / tool, tool, "external", b"external")
                marker = installer.stage_remove(self.context, self.root, tool)
                self.assertTrue(target.exists())
                self.assertTrue(marker.exists())
                state = installer.managed_snapshot(self.root, tool)
                self.assertTrue(state.removal_pending)
                self.assertTrue(state.restart_required)
                for operation in ManagedOperation:
                    self.assertFalse(state.allows(dependency_spec(tool), operation))
                with patch.object(installer, "_validate") as validate:
                    self.assertIn("removed", " ".join(installer.recover_updates(self.root)))
                    validate.assert_not_called()
                self.assertFalse(target.exists())
                self.assertFalse(marker.exists())
                self.assertTrue(external.exists())
                self.assertEqual(installer.recover_updates(self.root), ())
                state = installer.managed_snapshot(self.root, tool)
                self.assertFalse(state.installed)
                copy, = state.archives
                self.assertEqual(copy.recorded_version, "v1")
                self.assertTrue(state.allows(dependency_spec(tool), ManagedOperation.ROLLBACK))
                archive = self.root / f".previous-{tool}-{copy.archive_id}"
                with patch.object(installer, "_validate", return_value=object()) as validate:
                    staged = installer.stage_rollback(self.context, self.root, tool, copy)
                    self.assertFalse(target.exists())
                    self.assertTrue(staged.exists())
                    self.assertEqual(validate.call_count, 1)
                    self.assertIn("activated", " ".join(installer.recover_updates(self.root)))
                self.assertTrue(target.exists())
                self.assertTrue(archive.exists())
                self.assertFalse(staged.exists())
                self.assertTrue(external.exists())
                for name in dependency_spec(tool).executables:
                    self.assertEqual((target / name).read_bytes(), b"example")
                    self.assertEqual((external / name).read_bytes(), b"external")

    def test_rollback_preserves_current_until_restart_and_retains_both(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v2", b"current")
        archive, selection = self.archive(tool, "v1")
        with patch.object(installer, "_validate", return_value=object()):
            installer.stage_rollback(self.context, self.root, tool, selection)
            self.assertEqual((target / "yt-dlp.exe").read_bytes(), b"current")
            self.assertIn("activated", " ".join(installer.recover_updates(self.root)))
        self.assertEqual((target / "yt-dlp.exe").read_bytes(), b"old")
        self.assertEqual((archive / "yt-dlp.exe").read_bytes(), b"old")
        self.assertEqual({copy.recorded_version for copy in installer.managed_snapshot(self.root, tool).archives}, {"v1", "v2"})

    def test_rollback_rejects_hash_mismatch_before_execution(self):
        tool = "ffmpeg"
        target = self.create(self.root / tool, tool, "v2")
        archive, selection = self.archive(tool, "v1")
        (archive / "bin/ffprobe.exe").write_bytes(b"corrupt")
        with patch.object(installer, "_validate") as validate:
            with self.assertRaisesRegex(OperationError, "checksum mismatch"):
                installer.stage_rollback(self.context, self.root, tool, selection)
            validate.assert_not_called()
        self.assertTrue(target.exists())
        self.assertFalse((self.root / ".pending-ffmpeg").exists())
        self.assertTrue(archive.exists())
        self.assertFalse(list(self.root.glob(".install-*")))

    def test_tampered_pending_rollback_is_rejected_before_activation(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v2")
        _, selection = self.archive(tool, "v1")
        with patch.object(installer, "_validate", return_value=object()):
            staged = installer.stage_rollback(self.context, self.root, tool, selection)
        (staged / "yt-dlp.exe").write_bytes(b"corrupt")
        with patch.object(installer, "_validate") as validate:
            self.assertIn("rejected", " ".join(installer.recover_updates(self.root)))
            validate.assert_not_called()
        self.assertEqual((target / "yt-dlp.exe").read_bytes(), b"example")
        self.assertFalse(staged.exists())

    def test_interrupted_removal_recovers_completed_rename(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v1")
        marker = installer.stage_remove(self.context, self.root, tool)
        _, archive, _ = installer._read_removal(self.root, tool)
        target.rename(archive)
        self.assertTrue(marker.exists())
        self.assertIn("removed", " ".join(installer.recover_updates(self.root)))
        self.assertFalse(marker.exists())
        self.assertTrue(archive.exists())
        self.assertEqual(installer.recover_updates(self.root), ())

    def test_windows_sharing_violation_leaves_removal_pending(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v1")
        marker = installer.stage_remove(self.context, self.root, tool)
        original = Path.rename

        def rename(path, destination):
            if path == target:
                raise PermissionError("simulated sharing violation")
            return original(path, destination)

        with patch.object(Path, "rename", rename):
            self.assertIn("recovery incomplete", " ".join(installer.recover_updates(self.root)))
        self.assertTrue(target.exists())
        self.assertTrue(marker.exists())
        self.assertIn("removed", " ".join(installer.recover_updates(self.root)))
        self.assertFalse(target.exists())
        self.assertFalse(marker.exists())

    def test_stale_or_malformed_removal_never_retires_replacement(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v1")
        marker = installer.stage_remove(self.context, self.root, tool)
        target.rename(self.root / "unrelated")
        self.create(target, tool, "v2", b"new")
        self.assertIn("changed", " ".join(installer.recover_updates(self.root)))
        self.assertFalse(marker.exists())
        self.assertEqual((target / "yt-dlp.exe").read_bytes(), b"new")
        marker.write_text(json.dumps({"tool": tool, "identity": [1, 1], "archive_id": "../outside"}), encoding="utf-8")
        self.assertIn("rejected", " ".join(installer.recover_updates(self.root)))
        self.assertFalse(marker.exists())
        self.assertEqual((target / "yt-dlp.exe").read_bytes(), b"new")

    def test_pending_conflicts_are_never_modified(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v2")
        _, selection = self.archive(tool, "v1")
        marker = installer.stage_remove(self.context, self.root, tool)
        with self.assertRaisesRegex(OperationError, "pending"):
            installer.stage_update(self.context, self.root, tool)
        with self.assertRaisesRegex(OperationError, "pending"):
            installer.stage_rollback(self.context, self.root, tool, selection)
        self.create(self.root / ".pending-yt-dlp", tool, "v3")
        self.assertIn("Conflicting", " ".join(installer.recover_updates(self.root)))
        self.assertTrue(marker.exists())
        self.assertTrue(target.exists())
        self.assertTrue((self.root / ".pending-yt-dlp").exists())

    def test_cancellation_never_publishes_intent_or_pending_copy(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool, "v2")
        archive, selection = self.archive(tool, "v1")
        self.cancel.set()
        with self.assertRaises(OperationCancelledError):
            installer.stage_remove(self.context, self.root, tool)
        with self.assertRaises(OperationCancelledError):
            installer.stage_rollback(self.context, self.root, tool, selection)
        self.assertTrue(target.exists())
        self.assertTrue(archive.exists())
        self.assertFalse(installer.managed_snapshot(self.root, tool).restart_required)
        self.assertFalse(list(self.root.glob(".install-*")))

    def test_unrecorded_legacy_copies_are_preserved_but_not_selectable(self):
        tool = "yt-dlp"
        target = self.create(self.root / tool, tool)
        installer.stage_remove(self.context, self.root, tool)
        installer.recover_updates(self.root)
        self.assertFalse(target.exists())
        legacy, = self.root.glob(".previous-yt-dlp-*")
        self.assertTrue((legacy / "yt-dlp.exe").exists())
        state = installer.managed_snapshot(self.root, tool)
        self.assertEqual(state.archives, ())
        self.assertFalse(state.allows(dependency_spec(tool), ManagedOperation.ROLLBACK))
        with self.assertRaises(OSError):
            installer.stage_rollback(self.context, self.root, tool, ArchivedDependency(legacy.name[-32:], None))

    def test_archive_metadata_is_observed_without_hashing_or_execution(self):
        tool = "ffmpeg"
        _, selection = self.archive(tool, "v1")
        self.create(self.root / (".previous-ffmpeg-" + "2" * 32), tool)
        rejected = self.create(self.root / (".rejected-ffmpeg-" + "3" * 32), tool, "rejected")
        with patch.object(installer, "_digest") as digest, patch.object(installer, "_validate") as validate:
            self.assertEqual(installer.managed_snapshot(self.root, tool).archives, (selection,))
            digest.assert_not_called()
            validate.assert_not_called()
        self.assertTrue(rejected.exists())

    def test_invalid_archive_identity_and_changed_version_are_rejected(self):
        tool = "yt-dlp"
        _, selection = self.archive(tool, "v1")
        for invalid in (ArchivedDependency("../elsewhere", "v1"), ArchivedDependency(selection.archive_id, "v2")):
            with self.assertRaises(OperationError):
                installer.stage_rollback(self.context, self.root, tool, invalid)
        self.assertFalse(installer.managed_snapshot(self.root, tool).restart_required)

    def test_symlinked_targets_and_archives_are_not_followed(self):
        tool = "yt-dlp"
        external = self.create(self.root.parent / "external", tool, "external")
        target = self.root / tool
        archive_id = "4" * 32
        retained = self.root / f".previous-{tool}-{archive_id}"
        try:
            target.symlink_to(external, target_is_directory=True)
            retained.symlink_to(external, target_is_directory=True)
        except OSError:
            self.skipTest("Directory symlinks unavailable")
        with self.assertRaises(OperationError):
            installer.stage_remove(self.context, self.root, tool)
        self.assertEqual(installer.managed_snapshot(self.root, tool).archives, ())
        target.rename(self.root / "unrelated-link")
        with self.assertRaises(OperationError):
            installer.stage_rollback(self.context, self.root, tool, ArchivedDependency(archive_id, "external"))
        self.assertTrue((external / "yt-dlp.exe").exists())
