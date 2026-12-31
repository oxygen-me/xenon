"""Release gating tests with a mocked Windows publisher verifier."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests._paths import REPOSITORY_ROOT

SCRIPT = REPOSITORY_ROOT / "packaging" / "windows" / "build_windows.py"
SPEC = importlib.util.spec_from_file_location("xenon_release_build", SCRIPT)
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)

PIN = "a" * 64


class TestReleaseFinalization(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.output = Path(temporary.name)
        # The test runner may put its temp directory inside the checkout.
        # Model a separate repository to exercise the private-key path guard.
        root_patch = patch.object(build, "ROOT", self.output / "repository")
        root_patch.start()
        self.addCleanup(root_patch.stop)
        self.version = "1.0.0"
        self.installer = self.output / "installer" / "xenon-1.0.0-win-x64-setup.exe"
        self.installer.parent.mkdir()
        self.installer.write_bytes(b"synthetic installer")
        self.original_signer_pin = build.update_signer_pin
        for name in ("update_signer_pin", "update_release_key"):
            patcher = patch.object(build, name, return_value="")
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_keyed_release_signs_exact_manifest_bytes(self):
        key = Ed25519PrivateKey.generate()
        public_key = build._public_key_hex(key)
        key_path = self.output / "key.pem"
        key_path.write_bytes(key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(b"test passphrase"),
        ))
        with patch.object(build, "update_release_key", return_value=public_key), \
                patch.object(build, "getpass", return_value="test passphrase"), \
                patch.object(build, "verified_bundle") as bundle, \
                patch.object(build, "verify_release_publisher") as verifier:
            build.finalize_release(self.output, self.version, key_file=key_path)
            bundle.assert_called_once_with(self.output, self.version)
            verifier.assert_not_called()
        raw = (self.output / "release-manifest.json").read_bytes()
        signature = (self.output / "release-manifest.sig").read_bytes()
        key.public_key().verify(signature, raw)
        self.assertEqual(len(signature), 64)
        record = json.loads(raw)
        self.assertEqual(record["distribution"], "authenticated")
        self.assertEqual(record["app_id"], "me.oxygen.xenon-122")
        self.assertEqual(record["asset"]["name"], "xenon-1.0.0-win-x64-setup.exe")
        self.assertEqual(record["release_public_key"], public_key)
        self.assertEqual(record["asset"]["sha256"], hashlib.sha256(self.installer.read_bytes()).hexdigest())
        with patch.object(build, "getpass", return_value="test passphrase"):
            with self.assertRaisesRegex(build.BuildError, "does not match"):
                build.load_update_key(key_path, "a" * 64)

    def test_keyed_release_cannot_be_finalized_as_manual(self):
        with patch.object(build, "update_release_key", return_value="a" * 64):
            with self.assertRaisesRegex(build.BuildError, "finalize-keyed-release"):
                build.finalize_release(self.output, self.version, manual=True)

    def test_key_change_requires_new_bundle(self):
        record = {"version": self.version, "app_id": build.APP_ID,
                  "architecture": "win-x64", "update_release_public_key": "a" * 64}
        (self.output / "bundle-manifest.json").write_text(json.dumps(record))
        with patch.object(build, "update_release_key", return_value="b" * 64):
            with self.assertRaisesRegex(build.BuildError, "Release public key changed"):
                build.verified_bundle(self.output, self.version)

    def test_key_generation_and_no_overwrite(self):
        key_path = self.output / "generated.pem"
        with patch.object(build, "getpass", return_value="test passphrase"), \
                patch("builtins.print"):
            build.generate_update_key(key_path)
            raw = key_path.read_bytes()
            self.assertIn(b"ENCRYPTED PRIVATE KEY", raw)
            with self.assertRaisesRegex(build.BuildError, "already exists"):
                build.generate_update_key(key_path)
            self.assertEqual(key_path.read_bytes(), raw)


    def test_pin_required(self):
        with patch.object(build, "update_signer_pin", return_value=""):
            with self.assertRaisesRegex(build.BuildError, "publisher certificate"):
                build.finalize_release(self.output, self.version)

    def test_manual_manifest_records_integrity_not_authenticity(self):
        with patch.object(build, "update_signer_pin", return_value=""), \
                patch.object(build, "verified_bundle") as bundle, \
                patch.object(build, "verify_release_publisher") as verifier:
            build.finalize_release(self.output, self.version, manual=True)
            bundle.assert_called_once_with(self.output, self.version)
            verifier.assert_not_called()
        record = json.loads((self.output / "release-manifest.json").read_text())
        self.assertEqual(record["tag"], "v1.0.0")
        self.assertEqual(record["distribution"], "manual")
        self.assertIs(record["publisher_signature_verified"], False)
        self.assertEqual(record["update_signer_sha256"], "")
        self.assertEqual(record["asset"]["name"], self.installer.name)
        self.assertEqual(record["asset"]["size"], self.installer.stat().st_size)
        self.assertEqual(record["asset"]["sha256"],
                         hashlib.sha256(self.installer.read_bytes()).hexdigest())

    def test_manual_cannot_bypass_configured_signer(self):
        with patch.object(build, "update_signer_pin", return_value=PIN), \
                patch.object(build, "verify_release_publisher") as verify:
            with self.assertRaisesRegex(build.BuildError, "empty publisher"):
                build.finalize_release(self.output, self.version, manual=True)
            verify.assert_not_called()
        self.assertFalse((self.output / "release-manifest.json").exists())

    def test_manual_requires_verified_bundle(self):
        with patch.object(build, "update_signer_pin", return_value=""), \
                patch.object(build, "verified_bundle", side_effect=build.BuildError("changed bundle")):
            with self.assertRaisesRegex(build.BuildError, "changed bundle"):
                build.finalize_release(self.output, self.version, manual=True)
        self.assertFalse((self.output / "release-manifest.json").exists())

    def test_manual_missing_or_empty_installer_rejected(self):
        with patch.object(build, "update_signer_pin", return_value=""), \
                patch.object(build, "verified_bundle"):
            self.installer.unlink()
            with self.assertRaisesRegex(build.BuildError, "Missing regular"):
                build.finalize_release(self.output, self.version, manual=True)
            self.installer.touch()
            with self.assertRaisesRegex(build.BuildError, "size"):
                build.finalize_release(self.output, self.version, manual=True)
        self.assertFalse((self.output / "release-manifest.json").exists())

    def test_manual_refuses_existing_release_manifest(self):
        manifest = self.output / "release-manifest.json"
        manifest.write_text("existing", encoding="utf-8")
        with patch.object(build, "update_signer_pin", return_value=""), \
                patch.object(build, "verified_bundle"):
            with self.assertRaisesRegex(build.BuildError, "already exists"):
                build.finalize_release(self.output, self.version, manual=True)
        self.assertEqual(manifest.read_text(encoding="utf-8"), "existing")

    def test_manual_rejects_installer_changed_while_hashing(self):
        original_digest = hashlib.file_digest
        calls = 0

        def change(stream, algorithm):
            nonlocal calls
            digest = original_digest(stream, algorithm)
            calls += 1
            if calls == 1:
                self.installer.write_bytes(b"changed installer")
            return digest

        with patch.object(build, "update_signer_pin", return_value=""), \
                patch.object(build, "verified_bundle"), \
                patch.object(build.hashlib, "file_digest", side_effect=change):
            with self.assertRaisesRegex(build.BuildError, "changed during"):
                build.finalize_release(self.output, self.version, manual=True)
        self.assertFalse((self.output / "release-manifest.json").exists())

    def test_manual_cli_dispatch(self):
        with patch.object(build, "require_windows_x64"), \
                patch.object(build, "release_info", return_value=(self.version, "1.0.0.0")), \
                patch.object(build, "finalize_release") as finalize:
            self.assertEqual(build.main(["finalize-manual-release", "--output", str(self.output)]), 0)
            finalize.assert_called_once_with(self.output.resolve(), self.version, manual=True)

    def test_invalid_pin(self):
        root = self.output
        (root / "xenon").mkdir()
        path = root / "xenon" / "metadata.py"
        path.write_text('UPDATE_SIGNER_SHA256 = "not-a-pin"\n', encoding="utf-8")
        with self.assertRaises(build.BuildError):
            self.original_signer_pin(root)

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
