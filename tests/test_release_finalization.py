"""Release gating tests with a mocked Windows publisher verifier."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "packaging" / "windows" / "build_windows.py"
SPEC = importlib.util.spec_from_file_location("xenon_release_build", SCRIPT)
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)

PIN = "a" * 64


class TestReleaseFinalization(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        self.version = "1.0.0"
        self.installer = self.output / "installer" / "xenon-122-1.0.0-win-x64-setup.exe"
        self.installer.parent.mkdir()
        self.installer.write_bytes(b"synthetic installer")

    def test_pin_required(self):
        with patch.object(build, "update_signer_pin", return_value=""):
            with self.assertRaisesRegex(build.BuildError, "publisher certificate"):
                build.finalize_release(self.output, self.version)

    def test_invalid_pin(self):
        root = self.output
        (root / "xenon").mkdir()
        path = root / "xenon" / "metadata.py"
        path.write_text('UPDATE_SIGNER_SHA256 = "not-a-pin"\n', encoding="utf-8")
        with self.assertRaises(build.BuildError):
            build.update_signer_pin(root)

    def test_prerelease_cannot_be_finalized_for_updater(self):
        with self.assertRaisesRegex(build.BuildError, "stable numeric"):
            build.finalize_release(self.output, "1.0.0rc1")

    def test_checked_manifest(self):
        with patch.object(build, "update_signer_pin", return_value=PIN), \
                patch.object(build, "verified_bundle") as bundle, \
                patch.object(build, "verify_release_publisher") as verifier:
            build.finalize_release(self.output, self.version)
            bundle.assert_called_once_with(self.output, self.version)
            verifier.assert_called_once_with(self.installer, self.version)
        record = json.loads((self.output / "release-manifest.json").read_text())
        self.assertEqual(record["tag"], "v1.0.0")
        self.assertEqual(record["update_signer_sha256"], PIN)
        self.assertEqual(record["asset"]["size"], self.installer.stat().st_size)
        self.assertEqual(record["asset"]["sha256"], hashlib.sha256(self.installer.read_bytes()).hexdigest())
        self.assertEqual(record["asset"]["name"], self.installer.name)

    def test_signature_failure_never_writes_release_manifest(self):
        with patch.object(build, "update_signer_pin", return_value=PIN), \
                patch.object(build, "verified_bundle"), \
                patch.object(build, "verify_release_publisher", side_effect=build.BuildError("bad signature")):
            with self.assertRaisesRegex(build.BuildError, "bad signature"):
                build.finalize_release(self.output, self.version)
        self.assertFalse((self.output / "release-manifest.json").exists())

    def test_changed_file_never_writes_release_manifest(self):
        def change(path, version):
            path.write_bytes(b"changed installer")
        with patch.object(build, "update_signer_pin", return_value=PIN), \
                patch.object(build, "verified_bundle"), \
                patch.object(build, "verify_release_publisher", side_effect=change):
            with self.assertRaisesRegex(build.BuildError, "changed"):
                build.finalize_release(self.output, self.version)
        self.assertFalse((self.output / "release-manifest.json").exists())

    def test_existing_manifest_not_overwritten(self):
        manifest = self.output / "release-manifest.json"
        manifest.write_text("existing", encoding="utf-8")
        with patch.object(build, "update_signer_pin", return_value=PIN), \
                patch.object(build, "verified_bundle"), \
                patch.object(build, "verify_release_publisher") as verify:
            with self.assertRaisesRegex(build.BuildError, "already exists"):
                build.finalize_release(self.output, self.version)
            verify.assert_not_called()
        self.assertEqual(manifest.read_text(), "existing")

    def test_bundle_pin_must_match_current_source(self):
        record = {"version": self.version, "app_id": build.APP_ID,
                  "architecture": "win-x64", "update_signer_sha256": PIN}
        (self.output / "bundle-manifest.json").write_text(json.dumps(record), encoding="utf-8")
        with patch.object(build, "update_signer_pin", return_value="b" * 64):
            with self.assertRaisesRegex(build.BuildError, "Publisher pin changed"):
                build.verified_bundle(self.output, self.version)

    def test_registry_only_advertises_handlers(self):
        source = SCRIPT.with_name("xenon.iss").read_text(encoding="utf-8")
        self.assertIn("ChangesAssociations=yes", source)
        self.assertIn(r"Software\Classes\.torrent\OpenWithProgids", source)
        self.assertIn(r"Capabilities\URLAssociations", source)
        self.assertIn(r"Software\RegisteredApplications", source)
        self.assertEqual(source.count('--open ""%1"""'), 2)
        self.assertNotIn('Subkey: "Software\\Classes\\.torrent";', source)
        self.assertNotIn('Subkey: "Software\\Classes\\magnet', source)
