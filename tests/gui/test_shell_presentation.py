"""Pure shell and task label contracts."""

import unittest

from xenon.features.tasks.presentation.formatting import format_task_status
from xenon.gui.shell.navigation import PageId, page_label
from xenon.shared.tasks.models import TaskStatus


class TestShellPresentation(unittest.TestCase):
    def test_navigation_labels_preserve_internal_ids(self):
        expected = {
            "home": "Home",
            "download": "Downloads",
            "torrent": "Torrents",
            "convert": "Convert",
            "edit": "Edit",
            "inspect": "Inspect",
            "library": "Library",
            "tasks": "Tasks",
            "settings": "Settings",
        }
        self.assertEqual({page.value: page_label(page) for page in PageId}, expected)

    def test_all_task_states_have_explicit_display_labels(self):
        self.assertEqual(
            [format_task_status(status) for status in TaskStatus],
            ["Pending", "Queued", "Running", "Cancelling", "Completed", "Failed", "Cancelled"],
        )
