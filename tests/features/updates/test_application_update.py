"""Updater regression tests; no network, administrator rights or signing key."""
from dataclasses import replace
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from packaging.version import Version

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from xenon.shared.errors import OperationCancelledError, OperationError
from xenon.features.updates.application import service as update

from tests._paths import REPOSITORY_ROOT


CONTENT = b"test installer contents"
DIGEST = hashlib.sha256(CONTENT).hexdigest()
TAG = "v99.1.2"
NAME = "xenon-122-99.1.2-win-x64-setup.exe"
URL = f"https://github.com/oxygen-me/xenon-122/releases/download/{TAG}/{NAME}"


def payload(repository="xenon-122", prefix="xenon-122", tag=TAG):
    name = f"{prefix}-{tag.removeprefix('v')}-win-x64-setup.exe"
    url = f"https://github.com/oxygen-me/{repository}/releases/download/{tag}/{name}"
    return {
        "tag_name": tag, "draft": False, "prerelease": False,
        "assets": [{"name": name, "state": "uploaded", "size": len(CONTENT),
                    "digest": "sha256:" + DIGEST, "browser_download_url": url}],
    }


class TestApplicationUpdate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "updates"
        self.release = update.parse_release(payload(), installed="0.1.0")
        self.context = Mock()
        for name in ("UPDATE_SIGNER_SHA256", "UPDATE_RELEASE_PUBLIC_KEY"):
            patcher = patch.object(update, name, "")
            patcher.start()
            self.addCleanup(patcher.stop)
        self.key = Ed25519PrivateKey.generate()
        self.public_key = self.key.public_key().public_bytes_raw().hex()

    def signed_release(self, release=None, **changes):
        release = self.release if release is None else release
        manifest = {
            "schema": 1, "app_id": update.APPLICATION_ID,
            "architecture": "win-x64", "version": release.version,
            "tag": "v" + release.version, "distribution": "authenticated",
            "release_public_key": self.public_key,
            "asset": {"name": release.name, "size": release.size, "sha256": release.digest},
        }
        manifest.update(changes)
        raw = json.dumps(manifest).encode()
        return replace(release, manifest=raw, signature=self.key.sign(raw))

    def test_bridge_release_keeps_legacy_installer_name(self):
        data = payload(tag="v1.1.1")
        self.assertEqual(update.parse_release(data, installed="1.1.0").name,
                         "xenon-122-1.1.1-win-x64-setup.exe")
        with self.assertRaises(OperationError):
            update.parse_release(payload(prefix="xenon", tag="v1.1.1"), installed="1.1.0")

    def test_both_installer_names_are_ambiguous(self):
        data = payload()
        data["assets"] += payload(prefix="xenon")["assets"]
        with self.assertRaisesRegex(OperationError, "exactly one"):
            update.parse_release(data, installed="1.1.1")

    def test_only_canonical_repository_asset_urls_accepted(self):
        for url in (
            URL.replace("oxygen-me/", "someone-else/"),
            URL.replace("xenon-122/releases", "xenon-next/releases"),
            URL.replace("/releases/download/", "/releases/download/extra/"),
            URL.replace("/v99.1.2/", "/v99.1.3/"),
            URL.replace("https://github.com", "https://github.com:443"),
            URL + "#extra", URL + "?extra=1",
        ):
            with self.subTest(url=url), self.assertRaises(OperationError):
                data = payload()
                data["assets"][0]["browser_download_url"] = url
                update.parse_release(data)

    def test_renamed_release_authentication_uses_asset_repository(self):
        for repository in ("xenon-122", "xenon"):
            for prefix in ("xenon-122", "xenon"):
                with self.subTest(repository=repository, prefix=prefix):
                    data = payload(repository, prefix)
                    release = self.signed_release(update.parse_release(data))
                    root = f"https://github.com/oxygen-me/{repository}/releases/download/{TAG}/"
                    with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                            patch.object(update, "_open", side_effect=[
                                io.BytesIO(json.dumps(data).encode()),
                                io.BytesIO(release.manifest), io.BytesIO(release.signature),
                            ]) as opened:
                        self.assertEqual(update.check_for_update(self.context), release)
                        self.assertEqual([call.args[0] for call in opened.call_args_list], [
                            "https://api.github.com/repos/oxygen-me/xenon/releases/latest",
                            root + update.MANIFEST_NAME, root + update.SIGNATURE_NAME,
                        ])

    def test_pre_rename_api_fallback(self):
        data = payload()
        release = self.signed_release()
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update, "_open", side_effect=[
                    HTTPError(update.API_URL, 404, "Not Found", {}, None),
                    io.BytesIO(json.dumps(data).encode()),
                    io.BytesIO(release.manifest), io.BytesIO(release.signature),
                ]) as opened:
            self.assertEqual(update.check_for_update(self.context), release)
            root = URL.rsplit("/", 1)[0] + "/"
            self.assertEqual([call.args[0] for call in opened.call_args_list], [
                "https://api.github.com/repos/oxygen-me/xenon/releases/latest",
                "https://api.github.com/repos/oxygen-me/xenon-122/releases/latest",
                root + update.MANIFEST_NAME, root + update.SIGNATURE_NAME,
            ])

    def test_non_404_or_invalid_metadata_does_not_fall_back(self):
        for response in (
            HTTPError(update.API_URL, 403, "Forbidden", {}, None),
            HTTPError(update.API_URL, 503, "Unavailable", {}, None),
            OSError("TLS error"), io.BytesIO(b"invalid JSON"),
            io.BytesIO(json.dumps({"draft": True}).encode()),
        ):
            with self.subTest(response=response), \
                    patch.object(update, "_open", side_effect=[response]) as opened:
                with self.assertRaises(OperationError):
                    update.check_for_update(self.context)
                opened.assert_called_once()

    def test_both_repositories_missing(self):
        with patch.object(update, "_open", side_effect=[
            HTTPError(url, 404, "Not Found", {}, None)
            for url in (update.API_URL, update.LEGACY_API_URL)
        ]) as opened:
            with self.assertRaisesRegex(OperationError, "No published release"):
                update.check_for_update(self.context)
            self.assertEqual(opened.call_count, 2)

    def test_cancelled_before_fallback(self):
        self.context.raise_if_cancelled.side_effect = [
            None, OperationCancelledError("Cancelled"),
        ]
        with patch.object(update, "_open", side_effect=[
            HTTPError(update.API_URL, 404, "Not Found", {}, None),
        ]) as opened:
            with self.assertRaises(OperationCancelledError):
                update.check_for_update(self.context)
            opened.assert_called_once()

    def test_manifest_failure_does_not_fall_back(self):
        data = payload(repository="xenon", prefix="xenon")
        # A valid signature over the legacy filename cannot authorize the new filename.
        legacy = self.signed_release()
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update, "_open", side_effect=[
                    io.BytesIO(json.dumps(data).encode()),
                    io.BytesIO(legacy.manifest), io.BytesIO(legacy.signature),
                ]) as opened:
            with self.assertRaisesRegex(OperationError, "does not match"):
                update.check_for_update(self.context)
            self.assertEqual(opened.call_count, 3)

    def test_renamed_installer_download_and_launch(self):
        release = self.signed_release(update.parse_release(payload("xenon", "xenon")))
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update.sys, "platform", "win32"), \
                patch.object(update.sys, "frozen", True, create=True), \
                patch.object(update, "_open", return_value=io.BytesIO(CONTENT)) as opened, \
                patch.object(update.os, "startfile", create=True) as start:
            staged = update.download_update(self.context, self.root, release)
            self.assertEqual(staged.path.name, "xenon-99.1.2-win-x64-setup.exe")
            self.assertEqual(staged.path.read_bytes(), CONTENT)
            self.assertEqual(opened.call_args.args[0], release.url)
            update.launch_update(self.root, staged)
            start.assert_called_once_with(str(staged.path))

    def test_signed_manifest_api_check(self):
        release = self.signed_release()
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update, "_open", side_effect=[
                    io.BytesIO(json.dumps(payload()).encode()),
                    io.BytesIO(release.manifest), io.BytesIO(release.signature),
                ]) as opened:
            self.assertEqual(update.check_for_update(self.context), release)
            self.assertEqual(opened.call_count, 3)

    def test_unprefixed_signed_release_rejected(self):
        release = replace(self.signed_release(), url=URL.replace("/v99.1.2/", "/99.1.2/"))
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update, "_open") as opened:
            with self.assertRaises(OperationError):
                update._authenticated_release(self.context, release)
            opened.assert_not_called()

    def test_invalid_release_proof_rejected_before_download(self):
        release = self.signed_release()
        cases = [
            self.release, replace(release, manifest=release.manifest + b" "),
            replace(release, signature=b"x" * 64),
            self.signed_release(app_id="wrong"),
            self.signed_release(version="99.1.3"),
            self.signed_release(distribution="manual"),
            self.signed_release(schema=True),
            self.signed_release(asset={"name": NAME, "size": len(CONTENT), "sha256": "0" * 64}),
        ]
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update, "install_supported", return_value=True), \
                patch.object(update, "_open") as opened:
            for case in cases:
                with self.subTest(case=case), self.assertRaises(OperationError):
                    update.download_update(self.context, self.root, case)
            opened.assert_not_called()
            self.assertFalse(self.root.exists())

    def test_key_mode_download_and_explicit_launch(self):
        release = self.signed_release()
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update.sys, "platform", "win32"), \
                patch.object(update.sys, "frozen", True, create=True), \
                patch.object(update, "_open", return_value=io.BytesIO(CONTENT)), \
                patch.object(update.os, "startfile", create=True) as start, \
                patch.object(update.subprocess, "run") as authenticode:
            self.assertTrue(update.install_supported())
            staged = update.download_update(self.context, self.root, release)
            self.assertEqual(staged.path.read_bytes(), CONTENT)
            update.launch_update(self.root, staged)
            start.assert_called_once_with(str(staged.path))
            authenticode.assert_not_called()
            start.reset_mock()
            staged.path.write_bytes(b"!" * len(CONTENT))
            with self.assertRaises(OperationError):
                update.launch_update(self.root, staged)
            start.assert_not_called()
            staged.path.write_bytes(CONTENT)
            with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", "a" * 64):
                with self.assertRaises(OperationError):
                    update.launch_update(self.root, staged)
            start.assert_not_called()

    def test_ambiguous_trust_configuration_disabled(self):
        with patch.object(update, "UPDATE_RELEASE_PUBLIC_KEY", self.public_key), \
                patch.object(update, "UPDATE_SIGNER_SHA256", "a" * 64):
            self.assertFalse(update.signing_configured())
            with self.assertRaises(OperationError):
                update.download_update(self.context, self.root, self.signed_release())


    def test_public_brand_does_not_change_legacy_release_name(self):
        self.assertEqual(update.APPLICATION_NAME, "Xenon")
        self.assertEqual(update.installer_names(Version("1.0.0")), ("xenon-122-1.0.0-win-x64-setup.exe",))
        self.assertEqual(update.APPLICATION_ID, "me.oxygen.xenon-122")
        with patch.object(update, "APPLICATION_NAME", "Different display name"):
            self.assertEqual(update.installer_names(Version("1.0.0")), ("xenon-122-1.0.0-win-x64-setup.exe",))

    def test_newer_version(self):
        self.assertEqual(self.release, update.Release("99.1.2", NAME, URL, len(CONTENT), DIGEST))

    def test_numeric_version_order(self):
        self.assertIsNone(update.parse_release(payload(), installed="100.0.0"))

    def test_current_release(self):
        self.assertIsNone(update.parse_release(payload(), installed="99.1.2"))

    def test_current_release_without_installer(self):
        data = payload()
        data["assets"] = []
        self.assertIsNone(update.parse_release(data, installed="99.1.2"))

    def test_unprefixed_tag(self):
        data = payload()
        data["tag_name"] = TAG[1:]
        data["assets"][0]["browser_download_url"] = URL.replace("/v99.1.2/", "/99.1.2/")
        self.assertEqual(update.parse_release(data, installed="0.1.0").version, "99.1.2")

    def test_prerelease_rejected(self):
        data = payload()
        data["prerelease"] = True
        with self.assertRaises(OperationError):
            update.parse_release(data, installed="0.1.0")

    def test_draft_rejected(self):
        data = payload()
        data["draft"] = True
        with self.assertRaises(OperationError):
            update.parse_release(data, installed="0.1.0")

    def test_non_stable_tags_rejected(self):
        for tag in ("v99.1.2rc1", "v99.1.2+local", "v99..2", "v99.1.2/other", "v99999.1"):
            with self.subTest(tag=tag):
                data = payload()
                data["tag_name"] = tag
                with self.assertRaises(OperationError):
                    update.parse_release(data, installed="0.1.0")

    def test_missing_asset(self):
        data = payload()
        data["assets"] = []
        with self.assertRaises(OperationError):
            update.parse_release(data, installed="0.1.0")

    def test_ambiguous_asset(self):
        data = payload()
        data["assets"] *= 2
        with self.assertRaises(OperationError):
            update.parse_release(data, installed="0.1.0")

    def test_invalid_asset_metadata(self):
        for key, value in (
            ("digest", None), ("digest", "sha1:" + DIGEST),
            ("digest", "sha256:bad"), ("size", True), ("size", 0),
            ("size", update.MAX_INSTALLER + 1), ("state", "new"),
            ("browser_download_url", "https://example.com/file.exe"),
            ("browser_download_url", URL + "?untrusted=1"),
        ):
            with self.subTest(key=key, value=value):
                data = payload()
                data["assets"][0][key] = value
                with self.assertRaises(OperationError):
                    update.parse_release(data, installed="0.1.0")

    def test_redirect_policy(self):
        handler = update._Redirects(update.ASSET_HOSTS)
        for url in (
            "http://github.com/file", "https://example.com/file",
            "https://github.com@evil.example/file", "https://github.com:81/file",
        ):
            with self.subTest(url=url), self.assertRaises(OperationError):
                handler.redirect_request(Mock(), None, 302, "", {}, url)

    def test_release_cdn_allowed(self):
        self.assertTrue(update._allowed_url("https://release-assets.githubusercontent.com/a?key=1", update.ASSET_HOSTS))

    def test_api_check(self):
        import json
        with patch.object(update, "_open", return_value=io.BytesIO(json.dumps(payload()).encode())):
            self.assertEqual(update.check_for_update(self.context), self.release)

    def test_api_limit(self):
        with patch.object(update, "MAX_METADATA", 10), patch.object(update, "_open", return_value=io.BytesIO(b"x" * 11)):
            with self.assertRaises(OperationError):
                update.check_for_update(self.context)

    def test_signing_disabled(self):
        with patch.object(update, "UPDATE_SIGNER_SHA256", ""):
            self.assertFalse(update.signing_configured())
            self.assertFalse(update.install_supported())
            with self.assertRaises(OperationError):
                update.download_update(self.context, self.root, self.release)
        self.assertFalse(self.root.exists())

    def test_no_downgrade_even_when_download_called_directly(self):
        older = replace(self.release, version="0.0.1")
        with patch.object(update, "install_supported", return_value=True):
            with self.assertRaises(OperationError):
                update.download_update(self.context, self.root, older)

    def stage(self, content=CONTENT, publisher_error=None):
        with patch.object(update, "install_supported", return_value=True), \
                patch.object(update, "_open", return_value=io.BytesIO(content)), \
                patch.object(update, "verify_publisher", side_effect=publisher_error):
            return update.download_update(self.context, self.root, self.release)

    def test_verified_download(self):
        staged = self.stage()
        self.assertEqual(staged.path.read_bytes(), CONTENT)
        self.assertEqual(staged.path.parent.parent, self.root)
        self.context.report_progress.assert_called_with(100)

    def test_same_size_corruption_cleans_up(self):
        with self.assertRaises(OperationError):
            self.stage(b"!" * len(CONTENT))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_truncated_download_cleans_up(self):
        with self.assertRaises(OperationError):
            self.stage(CONTENT[:-1])
        self.assertEqual(list(self.root.iterdir()), [])

    def test_oversized_download_cleans_up(self):
        with self.assertRaises(OperationError):
            self.stage(CONTENT + b"x")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_invalid_signature_cleans_up(self):
        with self.assertRaises(OperationError):
            self.stage(publisher_error=OperationError("Untrusted publisher"))
        self.assertEqual(list(self.root.iterdir()), [])

    def test_cancel_cleans_up(self):
        self.context.raise_if_cancelled.side_effect = OperationCancelledError("Cancelled")
        with self.assertRaises(OperationCancelledError):
            self.stage()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_modified_stage_is_never_launched(self):
        staged = self.stage()
        staged.path.write_bytes(b"!" * len(CONTENT))
        with patch.object(update, "install_supported", return_value=True), \
                patch.object(update.os, "startfile", create=True) as start:
            with self.assertRaises(OperationError):
                update.launch_update(self.root, staged)
            start.assert_not_called()

    def test_reject_outside_path(self):
        outside = Path(self.temp.name) / NAME
        outside.write_bytes(CONTENT)
        with patch.object(update, "install_supported", return_value=True), \
                self.assertRaises(OperationError):
            update.validate_staged(self.root, update.StagedUpdate(self.release, outside))

    def test_rechecks_publisher_at_launch(self):
        staged = self.stage()
        with patch.object(update, "install_supported", return_value=True), \
                patch.object(update, "verify_publisher", side_effect=OperationError("Invalid")) as verify, \
                patch.object(update.os, "startfile", create=True) as start:
            with self.assertRaises(OperationError):
                update.launch_update(self.root, staged)
            verify.assert_called_once_with(staged.path, self.release)
            start.assert_not_called()

    def test_explicit_verified_launch(self):
        staged = self.stage()
        with patch.object(update, "install_supported", return_value=True), \
                patch.object(update, "verify_publisher") as verify, \
                patch.object(update.os, "startfile", create=True) as start:
            update.launch_update(self.root, staged)
            verify.assert_called_once_with(staged.path, self.release)
            start.assert_called_once_with(str(staged.path))

    def test_changed_signer_pin_rejected(self):
        staged = self.stage()
        result = Mock(returncode=0, stdout=b"b" * 64 + b"\n99.1.2.0\n")
        with patch.object(update.sys, "platform", "win32"), \
                patch.object(update, "UPDATE_SIGNER_SHA256", "a" * 64), \
                patch.object(update, "_powershell_path", return_value=Path("powershell.exe")), \
                patch.object(update.subprocess, "CREATE_NO_WINDOW", 0, create=True), \
                patch.object(update.subprocess, "run", return_value=result):
            with self.assertRaises(OperationError):
                update.verify_publisher(staged.path, self.release)

    def test_signed_version_must_match(self):
        staged = self.stage()
        result = Mock(returncode=0, stdout=b"a" * 64 + b"\n1.0.0.0\n")
        with patch.object(update.sys, "platform", "win32"), \
                patch.object(update, "UPDATE_SIGNER_SHA256", "a" * 64), \
                patch.object(update, "_powershell_path", return_value=Path("powershell.exe")), \
                patch.object(update.subprocess, "CREATE_NO_WINDOW", 0, create=True), \
                patch.object(update.subprocess, "run", return_value=result):
            with self.assertRaises(OperationError):
                update.verify_publisher(staged.path, self.release)

    def test_valid_signature_result(self):
        staged = self.stage()
        result = Mock(returncode=0, stdout=b"a" * 64 + b"\r\n99.1.2.0\r\n")
        with patch.object(update.sys, "platform", "win32"), \
                patch.object(update, "UPDATE_SIGNER_SHA256", "a" * 64), \
                patch.object(update, "_powershell_path", return_value=Path("powershell.exe")), \
                patch.object(update.subprocess, "CREATE_NO_WINDOW", 0, create=True), \
                patch.object(update.subprocess, "run", return_value=result):
            update.verify_publisher(staged.path, self.release)

    def test_machine_wide_installer(self):
        source = REPOSITORY_ROOT / "packaging" / "windows" / "xenon.iss"
        text = source.read_text(encoding="utf-8")
        self.assertIn("PrivilegesRequired=admin", text)
        self.assertIn(r"DefaultDirName={autopf}\xenon-122", text)
        self.assertIn("AppId=me.oxygen.xenon-122", text)
        self.assertIn("AppName={#AppDisplayName}", text)
        self.assertIn("runasoriginaluser", text)
