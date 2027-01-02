"""Public branding must not change deployed compatibility identifiers."""
from pathlib import Path
import unittest
from unittest.mock import patch

from xenon import metadata
from xenon.application.paths import legacy_user_data_directory, user_data_directory


class TestApplicationIdentity(unittest.TestCase):
    def test_identity(self):
        self.assertEqual(metadata.APPLICATION_NAME, "Xenon")
        self.assertEqual(metadata.APPLICATION_ID, "me.oxygen.xenon-122")
        self.assertEqual(metadata.EXECUTABLE_NAME, "xenon")
        self.assertEqual(metadata.CLI_EXECUTABLE_NAME, "xenon-cli")
        self.assertEqual(metadata.DATA_DIRECTORY_NAME, "Xenon")
        self.assertEqual(metadata.LEGACY_DATA_DIRECTORY_NAME, "xenon-122")
        self.assertEqual(metadata.RELEASE_ASSET_PREFIX, "xenon")
        self.assertEqual(metadata.LAUNCH_SERVER_NAMESPACE, "xenon-launch")
        self.assertEqual(metadata.REPOSITORY_SLUG, "oxygen-me/xenon")
        self.assertEqual(metadata.REPOSITORY_URL, "https://github.com/oxygen-me/xenon")

    def test_python_package_and_entry_point(self):
        import tomllib
        from tests._paths import REPOSITORY_ROOT

        project = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        self.assertEqual(project["name"], "xenon")
        self.assertEqual(project["gui-scripts"], {"xenon": "xenon.__main__:main"})
        self.assertEqual(project["scripts"], {metadata.CLI_EXECUTABLE_NAME: "xenon.cli.entrypoint:main"})
        self.assertEqual(project["urls"]["Repository"], metadata.REPOSITORY_URL)
        self.assertEqual(project["urls"]["Releases"], metadata.RELEASE_URL)

    def test_user_data_directory_ignores_brand(self):
        expected = Path("existing-user-data")
        with patch("xenon.application.paths.user_data_dir", return_value=str(expected)) as resolve, \
                patch.object(metadata, "APPLICATION_NAME", "Different display name"):
            self.assertEqual(user_data_directory(), expected)
            resolve.assert_called_once_with("Xenon", "oxygen-me")
            resolve.reset_mock()
            self.assertEqual(legacy_user_data_directory(), expected)
            resolve.assert_called_once_with("xenon-122", "oxygen-me")
