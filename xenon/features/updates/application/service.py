"""Stable Windows updates authenticated by a pinned release key or certificate."""
from dataclasses import dataclass, replace
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from packaging.version import InvalidVersion, Version

from xenon.shared.errors import OperationError
from xenon.infrastructure.network.https import open_https
from xenon.metadata import (
    APPLICATION_ID, APPLICATION_NAME,
    UPDATE_RELEASE_PUBLIC_KEY, UPDATE_SIGNER_SHA256, VERSION,
)

from xenon.features.updates.application.release_identity import (
    RELEASE_API_URLS, asset_repository, asset_url, installer_names,
)


API_URL, LEGACY_API_URL = RELEASE_API_URLS
MAX_METADATA = 2 * 1024 * 1024
MAX_INSTALLER = 1024 * 1024 * 1024
MAX_RELEASE_MANIFEST = 64 * 1024
MANIFEST_NAME = "release-manifest.json"
SIGNATURE_NAME = "release-manifest.sig"
SIGNATURE_SIZE = 64
ASSET_HOSTS = frozenset({
    "github.com", "release-assets.githubusercontent.com",
    "objects.githubusercontent.com", "github-releases.githubusercontent.com",
})
SHA256 = re.compile(r"[0-9a-f]{64}")
STABLE_TAG = re.compile(r"v?(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*)){1,3}")
STAGING_NAME = re.compile(r"release-[a-z0-9_]{8}")


@dataclass(frozen=True)
class Release:
    version: str
    name: str
    url: str
    size: int
    digest: str
    manifest: bytes = b""
    signature: bytes = b""


@dataclass(frozen=True)
class StagedUpdate:
    release: Release
    path: Path


def _stable_version(tag):
    if not isinstance(tag, str) or not STABLE_TAG.fullmatch(tag):
        raise OperationError("The release tag is not a supported stable version.")
    try:
        version = Version(tag.removeprefix("v"))
    except InvalidVersion as error:
        raise OperationError("Invalid release version.") from error
    if any(part > 65535 for part in version.release):
        raise OperationError("Release version exceeds Windows file-version limits.")
    return version


def _allowed_url(url, hosts):
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme == "https" and parsed.hostname in hosts
            and parsed.username is None and parsed.password is None
            and parsed.port in (None, 443) and not parsed.fragment
        )
    except (ValueError, TypeError):
        return False


class _Redirects(HTTPRedirectHandler):
    def __init__(self, hosts):
        self.hosts = hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed_url(newurl, self.hosts):
            raise OperationError("Update server redirected to an untrusted URL.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url, hosts, *, accept):
    if not _allowed_url(url, hosts):
        raise OperationError("Untrusted update URL.")
    request = Request(url, headers={
        "User-Agent": f"{APPLICATION_NAME}/{VERSION}",
        "Accept": accept,
    })
    return open_https(request, timeout=20, redirect_handler=_Redirects(hosts))


def parse_release(payload, installed=VERSION):
    """Return the matching newer stable release, or None when current."""
    if not isinstance(payload, dict):
        raise OperationError("Invalid release response.")
    if payload.get("draft") is not False or payload.get("prerelease") is not False:
        raise OperationError("No published stable release is available.")
    tag = payload.get("tag_name")
    version = _stable_version(tag)
    try:
        current = Version(installed)
    except InvalidVersion as error:
        raise OperationError("Invalid installed application version.") from error
    if version <= current:
        return None
    names = installer_names(version)
    assets = payload.get("assets")
    if not isinstance(assets, list):
        raise OperationError("Release asset list is missing.")
    matches = [
        asset for asset in assets
        if isinstance(asset, dict) and asset.get("name") in names
    ]
    if len(matches) != 1:
        raise OperationError("The release must contain exactly one matching Windows installer.")
    asset = matches[0]
    name = asset["name"]
    digest = asset.get("digest")
    size = asset.get("size")
    url = asset.get("browser_download_url")
    if (not isinstance(digest, str) or not digest.startswith("sha256:")
            or not SHA256.fullmatch(digest[7:])
            or type(size) is not int or not 0 < size <= MAX_INSTALLER
            or asset_repository(tag, name, url) is None
            or asset.get("state") != "uploaded"):
        raise OperationError("Release installer metadata is incomplete or invalid.")
    return Release(str(version), name, url, size, digest[7:])


def _key_configured():
    return isinstance(UPDATE_RELEASE_PUBLIC_KEY, str) and bool(SHA256.fullmatch(UPDATE_RELEASE_PUBLIC_KEY))


def _verify_release_manifest(release):
    """Authenticate the exact manifest bytes using only the embedded public key."""
    if not _key_configured():
        raise OperationError("No trusted release key is configured.")
    if (type(release.manifest) is not bytes or not 0 < len(release.manifest) <= MAX_RELEASE_MANIFEST
            or type(release.signature) is not bytes or len(release.signature) != SIGNATURE_SIZE):
        raise OperationError("Missing or invalid signed release manifest.")
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(UPDATE_RELEASE_PUBLIC_KEY))
        key.verify(release.signature, release.manifest)
    except (InvalidSignature, ValueError) as error:
        raise OperationError("The release manifest signature is not trusted.") from error
    try:
        record = json.loads(release.manifest)
    except (ValueError, UnicodeError, RecursionError) as error:
        raise OperationError("Invalid signed release manifest.") from error
    tag = "v" + release.version
    expected_asset = {"name": release.name, "size": release.size, "sha256": release.digest}
    if (not isinstance(record, dict) or type(record.get("schema")) is not int
            or record["schema"] != 1 or record.get("app_id") != APPLICATION_ID
            or record.get("architecture") != "win-x64" or record.get("version") != release.version
            or record.get("tag") != tag or record.get("distribution") != "authenticated"
            or record.get("release_public_key") != UPDATE_RELEASE_PUBLIC_KEY
            or release.name not in installer_names(_stable_version(release.version))
            or asset_repository(tag, release.name, release.url) is None
            or not isinstance(record.get("asset"), dict)
            or type(record["asset"].get("size")) is not int
            or record["asset"] != expected_asset):
        raise OperationError("Signed release manifest does not match the installer metadata.")


def _read_release_asset(context, repository, tag, name, limit):
    context.raise_if_cancelled()
    try:
        with _open(asset_url(repository, tag, name), ASSET_HOSTS, accept="application/octet-stream") as response:
            data = response.read(limit + 1)
    except HTTPError as error:
        raise OperationError(f"Unable to obtain signed release asset {name} (HTTP {error.code}).") from error
    if not data or len(data) > limit:
        raise OperationError(f"Invalid signed release asset: {name}.")
    context.raise_if_cancelled()
    return data


def _authenticated_release(context, release):
    tag = "v" + release.version
    repository = asset_repository(tag, release.name, release.url)
    if repository is None:
        raise OperationError("Authenticated releases require a trusted repository and v-prefixed stable tag.")
    _validate_release(release)
    release = replace(
        release,
        manifest=_read_release_asset(context, repository, tag, MANIFEST_NAME, MAX_RELEASE_MANIFEST),
        signature=_read_release_asset(context, repository, tag, SIGNATURE_NAME, SIGNATURE_SIZE),
    )
    _verify_release_manifest(release)
    return release


def _read_latest_release(context):
    # Before the rename the preferred repository does not exist. Fall back
    # only for a 404, never for bad metadata, a failed signature or TLS errors.
    context.raise_if_cancelled()
    try:
        with _open(API_URL, {"api.github.com"}, accept="application/vnd.github+json") as response:
            return response.read(MAX_METADATA + 1)
    except HTTPError as error:
        if error.code != 404:
            raise
        error.close()
    context.raise_if_cancelled()
    with _open(LEGACY_API_URL, {"api.github.com"}, accept="application/vnd.github+json") as response:
        return response.read(MAX_METADATA + 1)


def check_for_update(context):
    try:
        raw = _read_latest_release(context)
        if len(raw) > MAX_METADATA:
            raise OperationError("Release metadata exceeds the size limit.")
        context.raise_if_cancelled()
        result = parse_release(json.loads(raw))
        if result is not None and _key_configured():
            result = _authenticated_release(context, result)
    except HTTPError as error:
        if error.code == 404:
            raise OperationError("No published release found, or the repository is inaccessible.") from error
        raise OperationError(f"Update check failed (HTTP {error.code}).") from error
    except (OSError, ValueError) as error:
        raise OperationError("Unable to read release information.") from error
    context.report_progress(100)
    return result


def signing_configured():
    certificate = isinstance(UPDATE_SIGNER_SHA256, str) and bool(SHA256.fullmatch(UPDATE_SIGNER_SHA256))
    # A malformed or ambiguous configuration is never a fallback to weaker trust.
    return ((_key_configured() and UPDATE_SIGNER_SHA256 == "")
            or (certificate and UPDATE_RELEASE_PUBLIC_KEY == ""))


def install_supported():
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False)) and signing_configured()


def _safe_path(path, *, directory):
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, "st_file_attributes", 0) & 0x400
            or not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))):
        raise OperationError("Unsafe update staging path.")


def _validate_release(release):
    if not isinstance(release, Release):
        raise OperationError("Invalid release.")
    version = _stable_version(release.version)
    if (str(version) != release.version or version <= Version(VERSION)
            or release.name not in installer_names(version)
            or all(asset_repository(tag, release.name, release.url) is None
                   for tag in (release.version, "v" + release.version))
            or type(release.size) is not int or not 0 < release.size <= MAX_INSTALLER
            or not isinstance(release.digest, str) or not SHA256.fullmatch(release.digest)):
        raise OperationError("Invalid or outdated release installer.")


def _verify_bytes(path, release, context=None):
    _safe_path(path, directory=False)
    if path.stat().st_size != release.size:
        raise OperationError("Installer size does not match the release.")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            if context is not None:
                context.raise_if_cancelled()
            digest.update(chunk)
    if digest.hexdigest() != release.digest:
        raise OperationError("Installer SHA-256 does not match the release.")


def _powershell_path():
    # Resolve the OS-owned executable, rather than trusting PATH or cwd.
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetSystemDirectoryW(buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise OperationError("Unable to locate Windows PowerShell.")
    return Path(buffer.value) / "WindowsPowerShell" / "v1.0" / "powershell.exe"


_SIGNATURE_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$p = $env:XENON_VERIFY_INSTALLER
$s = Get-AuthenticodeSignature -LiteralPath $p
if ($s.Status -ne 'Valid' -or $null -eq $s.SignerCertificate) { exit 1 }
$sha = [System.Security.Cryptography.SHA256]::Create()
try {
    $hash = [System.BitConverter]::ToString($sha.ComputeHash($s.SignerCertificate.RawData)).Replace('-', '').ToLowerInvariant()
} finally { $sha.Dispose() }
$v = (Get-Item -LiteralPath $p).VersionInfo
[Console]::WriteLine($hash)
[Console]::WriteLine(('{0}.{1}.{2}.{3}' -f $v.FileMajorPart, $v.FileMinorPart, $v.FileBuildPart, $v.FilePrivatePart))
"""


def verify_publisher(path, release):
    """Require the selected independent release authentication method."""
    if sys.platform != "win32" or not signing_configured():
        raise OperationError("No trusted application update publisher is configured.")
    if _key_configured():
        _verify_release_manifest(release)
        return
    version = _stable_version(release.version)
    expected = ".".join(map(str, version.release + (0,) * (4 - len(version.release))))
    try:
        result = subprocess.run(
            [str(_powershell_path()), "-NoLogo", "-NoProfile", "-NonInteractive",
             "-Command", _SIGNATURE_SCRIPT],
            env={**os.environ, "XENON_VERIFY_INSTALLER": str(path)},
            stdin=subprocess.DEVNULL, capture_output=True, timeout=45,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise OperationError("Windows publisher verification could not complete.") from error
    if result.returncode or result.stdout.splitlines() != [
        UPDATE_SIGNER_SHA256.encode("ascii"), expected.encode("ascii")
    ]:
        raise OperationError("The installer signature, publisher or signed version is not trusted.")


def download_update(context, root, release):
    """Download into a unique local staging directory; delete failed downloads."""
    _validate_release(release)
    if not install_supported():
        raise OperationError("In-app installation requires a trusted packaged Windows build.")
    if _key_configured():
        _verify_release_manifest(release)
    root = Path(root).absolute()
    directory = None
    path = None
    succeeded = False
    try:
        root.mkdir(parents=True, exist_ok=True)
        _safe_path(root, directory=True)
        directory = Path(tempfile.mkdtemp(prefix="release-", dir=root))
        path = directory / release.name
        digest = hashlib.sha256()
        total = 0
        last_progress = -1
        deadline = monotonic() + 1800
        context.raise_if_cancelled()
        with _open(release.url, ASSET_HOSTS, accept="application/octet-stream") as response, path.open("xb") as output:
            while True:
                context.raise_if_cancelled()
                if monotonic() > deadline:
                    raise OperationError("Installer download timed out.")
                chunk = response.read(128 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > release.size:
                    raise OperationError("Installer exceeds its declared size.")
                digest.update(chunk)
                output.write(chunk)
                progress = min(90, int(90 * total / release.size))
                if progress != last_progress:
                    context.report_progress(progress)
                    last_progress = progress
        if total != release.size or digest.hexdigest() != release.digest:
            raise OperationError("Installer download failed integrity verification.")
        context.raise_if_cancelled()
        verify_publisher(path, release)
        context.raise_if_cancelled()
        context.report_progress(100)
        succeeded = True
        return StagedUpdate(release, path)
    except OSError as error:
        raise OperationError("Unable to download or stage the installer.") from error
    finally:
        if not succeeded and directory is not None:
            # Remove only the file and directory created by this operation.
            if path is not None:
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
            try:
                directory.rmdir()
            except OSError:
                pass


def validate_staged(root, staged):
    if not install_supported():
        raise OperationError("In-app installation is unavailable for this build.")
    if not isinstance(staged, StagedUpdate):
        raise OperationError("Invalid staged update.")
    _validate_release(staged.release)
    root = Path(root).absolute()
    path = staged.path
    if (not isinstance(path, Path) or not path.is_absolute()
            or path.parent.parent != root or path.name != staged.release.name
            or not STAGING_NAME.fullmatch(path.parent.name)):
        raise OperationError("Installer is not in its expected staging directory.")
    try:
        _safe_path(root, directory=True)
        _safe_path(path.parent, directory=True)
        _verify_bytes(path, staged.release)
        verify_publisher(path, staged.release)
    except OSError as error:
        raise OperationError("Staged installer is missing or unreadable.") from error


def launch_update(root, staged):
    """Called only after the existing application shutdown has completed."""
    validate_staged(root, staged)
    try:
        # Normal Windows shell launch; Inno Setup requests UAC itself.
        os.startfile(str(staged.path))
    except OSError as error:
        raise OperationError("Windows could not start the verified installer.") from error
