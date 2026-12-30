"""Public branding must not change deployed compatibility identifiers."""
from pathlib import Path
import unittest
from unittest.mock import patch

from xenon import metadata
from xenon.application.paths import user_data_directory


class TestApplicationIdentity(unittest.TestCase):
    def test_stable_identity(self):
        self.assertEqual(metadata.APPLICATION_NAME, "Xenon")
        self.assertEqual(metadata.APPLICATION_ID, "me.oxygen.xenon-122")
        self.assertEqual(metadata.EXECUTABLE_NAME, "xenon-122")
        self.assertEqual(metadata.DATA_DIRECTORY_NAME, "xenon-122")
        self.assertEqual(metadata.RELEASE_ASSET_PREFIX, "xenon-122")
        self.assertEqual(metadata.LAUNCH_SERVER_NAMESPACE, "xenon-122-launch")
        self.assertEqual(metadata.REPOSITORY_URL, "https://github.com/oxygen-me/xenon-122")

    def test_user_data_directory_ignores_brand(self):
        expected = Path("existing-user-data")
        with patch("xenon.application.paths.user_data_dir", return_value=str(expected)) as resolve, \
                patch.object(metadata, "APPLICATION_NAME", "Different display name"):
            self.assertEqual(user_data_directory(), expected)
            resolve.assert_called_once_with("xenon-122", "oxygen-me")
