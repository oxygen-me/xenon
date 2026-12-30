"""Headless coverage for torrent presentation summaries."""

from dataclasses import replace
from pathlib import Path
import unittest

from xenon.features.torrents.domain.models import (
    TorrentIdentity, TorrentMetadata, TorrentProgress, TorrentRequest,
    TorrentSource, TorrentSourceType, TorrentStatus, TorrentTransfer,
)
from xenon.features.torrents.presentation.formatting import (
    actions_for_status, requires_file_selection, selected_progress_text,
    selection_text, status_text,
)


class TorrentPresentationTests(unittest.TestCase):
    def setUp(self):
        self.transfer = TorrentTransfer(
            "example", TorrentRequest(TorrentSource(TorrentSourceType.FILE, Path("sample.torrent")), Path("downloads")),
            TorrentMetadata(TorrentIdentity(v1="a" * 40), "Example", ()),
            TorrentStatus.QUEUED, TorrentProgress(downloaded_bytes=1024, total_bytes=2048),
        )

    def test_known_progress(self):
        self.assertEqual(selected_progress_text(self.transfer), "1.0 KiB of 2.0 KiB")

    def test_missing_metadata(self):
        pending = replace(self.transfer, metadata=None, status=TorrentStatus.FETCHING_METADATA)
        self.assertEqual(selected_progress_text(pending), "File information not available yet.")
        self.assertEqual(status_text(pending), "Finding files")

    def test_magnet_selection_required(self):
        request = replace(self.transfer.request, source=TorrentSource(TorrentSourceType.MAGNET, "magnet:example"))
        transfer = replace(self.transfer, request=request)
        self.assertTrue(requires_file_selection(transfer))
        self.assertEqual(status_text(transfer), "Choose files")
        chosen = replace(transfer, request=replace(request, selected_file_indices=(0,)))
        self.assertFalse(requires_file_selection(chosen))
        self.assertEqual(status_text(chosen), "Ready to start")

    def test_actions_match_existing_status_rules(self):
        cases = {
            TorrentStatus.QUEUED: {"start", "cancel", "remove"},
            TorrentStatus.FETCHING_METADATA: {"cancel", "remove"},
            TorrentStatus.CHECKING_FILES: {"pause", "cancel", "remove"},
            TorrentStatus.DOWNLOADING: {"pause", "cancel", "remove"},
            TorrentStatus.PAUSED: {"resume", "cancel", "remove"},
            TorrentStatus.COMPLETED: {"pause", "cancel", "remove"},
            TorrentStatus.SEEDING: {"pause", "cancel", "remove"},
            TorrentStatus.CANCELLED: {"remove"},
            TorrentStatus.FAILED: {"remove"},
        }
        for status in TorrentStatus:
            with self.subTest(status=status):
                self.assertEqual(actions_for_status(status), cases[status])

    def test_selection_summary(self):
        self.assertEqual(selection_text(0, 2, 0), "0 of 2 files selected · 0 B")
        self.assertEqual(selection_text(1, 2, 2048), "1 of 2 files selected · 2.0 KiB")


if __name__ == "__main__":
    unittest.main()
