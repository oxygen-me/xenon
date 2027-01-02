"""The catalogue observes managed files and authorizes only curated operations."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from xenon.application.dependencies.catalogue import ManagedDependencyCatalogue
from xenon.infrastructure.dependencies import installer
from xenon.shared.dependencies import ArchivedDependency, DEPENDENCIES, ManagedOperation, ManagedRecordState, dependency_spec
from xenon.shared.errors import OperationError


class TestDependencyCatalogue(TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "tools"
        self.manager = Mock()
        self.catalogue = ManagedDependencyCatalogue(self.root, self.manager)

    def record(self, directory, tool, version):
        spec = dependency_spec(tool)
        for name in spec.executables:
            executable = directory / name
            executable.parent.mkdir(parents=True, exist_ok=True)
            executable.write_bytes(b"example")
        (directory / installer.MANIFEST).write_text(json.dumps({
            "tool": tool, "version": version,
            "sha256": {name: "a" * 64 for name in spec.executables},
        }), encoding="utf-8")

    def test_only_curated_entries(self):
        self.assertEqual(set(DEPENDENCIES), set(installer.TOOLS))
        with self.assertRaises(TypeError):
            DEPENDENCIES["arbitrary"] = DEPENDENCIES["ffmpeg"]
        for name in ("unknown", "../ffmpeg", "", None):
            with self.assertRaises(OperationError):
                self.catalogue.submit(name, ManagedOperation.INSTALL)
        self.manager.submit.assert_not_called()

    def test_install_and_repair_contract(self):
        self.catalogue.submit("ffmpeg", ManagedOperation.INSTALL)
        self.manager.submit.assert_called_once_with("Install ffmpeg", installer.install, self.root, "ffmpeg")
        self.manager.reset_mock()
        self.record(self.root / "ffmpeg", "ffmpeg", "9.1")
        with self.assertRaises(OperationError):
            self.catalogue.submit("ffmpeg", ManagedOperation.INSTALL)
        self.catalogue.submit("ffmpeg", ManagedOperation.UPDATE_REPAIR)
        self.manager.submit.assert_called_once_with("Update / repair ffmpeg", installer.stage_update, self.root, "ffmpeg")

    def test_pending_and_recorded_versions_are_separate(self):
        self.record(self.root / "yt-dlp", "yt-dlp", "old")
        self.record(self.root / ".pending-yt-dlp", "yt-dlp", "new")
        with patch.object(installer, "_digest") as digest, patch.object(installer, "run_managed") as run:
            state = self.catalogue.snapshot("yt-dlp")
            digest.assert_not_called()
            run.assert_not_called()
        self.assertTrue(state.files_complete)
        self.assertEqual(state.recorded_version, "old")
        self.assertEqual(state.staged_version, "new")
        self.assertTrue(state.restart_required)
        for operation in ManagedOperation:
            with self.assertRaises(OperationError):
                self.catalogue.submit("yt-dlp", operation)
        self.manager.submit.assert_not_called()

    def test_invalid_manifest_and_missing_file_allow_repair(self):
        target = self.root / "ffmpeg"
        target.mkdir(parents=True)
        (target / installer.MANIFEST).write_text("broken", encoding="utf-8")
        state = self.catalogue.snapshot("ffmpeg")
        self.assertTrue(state.installed)
        self.assertEqual(state.record, ManagedRecordState.INVALID)
        self.assertFalse(state.files_complete)
        self.assertTrue(state.allows(dependency_spec("ffmpeg"), ManagedOperation.UPDATE_REPAIR))
        self.assertFalse(state.allows(dependency_spec("ffmpeg"), ManagedOperation.INSTALL))

    def test_unsafe_root_and_invalid_pending_block_operations(self):
        self.root.write_bytes(b"not a directory")
        state = self.catalogue.snapshot("ffmpeg")
        self.assertTrue(state.blocked)
        self.assertFalse(state.restart_required)
        self.root.unlink()
        (self.root / ".pending-ffmpeg").mkdir(parents=True)
        state = self.catalogue.snapshot("ffmpeg")
        self.assertTrue(state.blocked)
        self.assertTrue(state.restart_required)
        self.assertIsNotNone(state.error)

    def test_unrecorded_legacy_installation_is_repairable(self):
        target = self.root / "yt-dlp"
        target.mkdir(parents=True)
        (target / "yt-dlp.exe").touch()
        state = self.catalogue.snapshot("yt-dlp")
        self.assertEqual(state.record, ManagedRecordState.UNRECORDED)
        self.assertTrue(state.files_complete)
        self.assertTrue(state.allows(dependency_spec("yt-dlp"), ManagedOperation.UPDATE_REPAIR))

    def test_remove_and_rollback_are_curated_tasks(self):
        target = self.root / "yt-dlp"
        self.record(target, "yt-dlp", "new")
        self.catalogue.submit("yt-dlp", ManagedOperation.REMOVE)
        self.manager.submit.assert_called_once_with("Remove yt-dlp", installer.stage_remove, self.root, "yt-dlp")
        self.manager.reset_mock()
        archive_id = "a" * 32
        archive = self.root / f".previous-yt-dlp-{archive_id}"
        self.record(archive, "yt-dlp", "old")
        choice, = self.catalogue.snapshot("yt-dlp").archives
        self.catalogue.submit("yt-dlp", ManagedOperation.ROLLBACK, archive=choice)
        self.manager.submit.assert_called_once_with("Restore yt-dlp", installer.stage_rollback, self.root, "yt-dlp", choice)
        self.manager.reset_mock()
        with self.assertRaises(OperationError):
            self.catalogue.submit("yt-dlp", ManagedOperation.ROLLBACK, archive=ArchivedDependency(archive_id, "changed"))
        with self.assertRaises(OperationError):
            self.catalogue.submit("yt-dlp", ManagedOperation.REMOVE, archive=choice)
        self.manager.submit.assert_not_called()
