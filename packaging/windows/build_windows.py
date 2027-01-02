"""Build and validate a Windows bundle, then compile its installer.

Run the bundle outside the repository before compiling the installer.
The build does not install external media tools. The compiled installer
advertises optional Windows file and protocol handlers.
"""
import argparse
from getpass import getpass
import hashlib
import json
import os
import platform
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
from importlib.metadata import PackageNotFoundError, version as distribution_version
from pathlib import Path

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from packaging.version import InvalidVersion, Version


ROOT = Path(__file__).resolve().parents[2]
WINDOWS = Path(__file__).resolve().parent
# Fixed deployment identities matching the metadata and installer.
EXECUTABLE_NAME = "xenon"
CLI_EXECUTABLE_NAME = "xenon-cli"
LEGACY_EXECUTABLE_NAME = "xenon-122"
RELEASE_ASSET_PREFIX = "xenon"
APP_ID = "me.oxygen.xenon-122"
DISPLAY_NAME = runpy.run_path(str(ROOT / "xenon" / "metadata.py"))["APPLICATION_NAME"]


class BuildError(RuntimeError):
    pass


def release_info(root=ROOT):
    metadata = runpy.run_path(str(root / "xenon" / "metadata.py"))
    if (not isinstance(DISPLAY_NAME, str) or not DISPLAY_NAME.strip()
            or metadata.get("APPLICATION_NAME") != DISPLAY_NAME
            or metadata.get("EXECUTABLE_NAME") != EXECUTABLE_NAME
            or metadata.get("CLI_EXECUTABLE_NAME") != CLI_EXECUTABLE_NAME
            or metadata.get("RELEASE_ASSET_PREFIX") != RELEASE_ASSET_PREFIX
            or metadata.get("APPLICATION_ID") != APP_ID):
        raise BuildError("Application identity differs from the installer definition.")
    try:
        version = Version(metadata["VERSION"])
    except (InvalidVersion, KeyError, TypeError) as error:
        raise BuildError("Invalid application version.") from error
    if len(version.release) > 4 or any(part > 65535 for part in version.release):
        raise BuildError("Application version cannot be represented in Windows file metadata.")
    file_version = ".".join(str(part) for part in version.release + (0,) * (4 - len(version.release)))
    return str(version), file_version


def update_signer_pin(root=ROOT):
    metadata = runpy.run_path(str(root / "xenon" / "metadata.py"))
    pin = metadata.get("UPDATE_SIGNER_SHA256", "")
    if not isinstance(pin, str) or (pin and not re.fullmatch(r"[0-9a-f]{64}", pin)):
        raise BuildError("UPDATE_SIGNER_SHA256 must be empty or a lowercase SHA-256 certificate fingerprint.")
    return pin


def update_release_key(root=ROOT):
    metadata = runpy.run_path(str(root / "xenon" / "metadata.py"))
    key = metadata.get("UPDATE_RELEASE_PUBLIC_KEY", "")
    if not isinstance(key, str) or (key and not re.fullmatch(r"[0-9a-f]{64}", key)):
        raise BuildError("UPDATE_RELEASE_PUBLIC_KEY must be empty or a lowercase 32-byte Ed25519 public key in hex.")
    return key


def _private_key_path(path):
    if path is None:
        raise BuildError("Specify --key-file with a path outside the repository.")
    path = path.expanduser().resolve()
    if path.is_relative_to(ROOT.resolve()):
        raise BuildError("Keep the private update key outside the repository.")
    return path


def _public_key_hex(key):
    return key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    ).hex()


def generate_update_key(path):
    path = _private_key_path(path)
    if path.exists():
        raise BuildError("Private key already exists; it will not be overwritten.")
    password = getpass("Encrypt private key with passphrase: ")
    if not password or password != getpass("Confirm passphrase: "):
        raise BuildError("Passphrases must be nonempty and match.")
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                           serialization.BestAvailableEncryption(password.encode("utf-8")))
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(pem)
    print(f"Encrypted private key: {path}")
    print(f'UPDATE_RELEASE_PUBLIC_KEY = "{_public_key_hex(key)}"')
    print("Put only the public key in xenon/metadata.py. Back up the encrypted key privately.")


def load_update_key(path, expected):
    path = _private_key_path(path)
    try:
        with path.open("rb") as stream:
            raw = stream.read(65537)
        if len(raw) > 65536:
            raise ValueError("Key file too large.")
        password = getpass("Private update key passphrase: ").encode("utf-8")
        key = serialization.load_pem_private_key(raw, password=password)
    except (OSError, ValueError, TypeError, UnsupportedAlgorithm) as error:
        raise BuildError("Unable to load encrypted update private key.") from error
    if not isinstance(key, Ed25519PrivateKey) or _public_key_hex(key) != expected:
        raise BuildError("Private update key does not match the embedded public key.")
    return key


def require_windows_x64():
    if (sys.platform != "win32" or struct.calcsize("P") != 8
            or platform.machine().lower() not in ("amd64", "x86_64")):
        raise BuildError("Build on x64 Windows using 64-bit Python 3.13.")
    if sys.version_info[:2] != (3, 13):
        raise BuildError("The package targets Python 3.13.")


def verify_bundle(bundle):
    internal = bundle / "_internal"
    assets = internal / "xenon" / "assets"
    icons = assets / "icons" / "lucide"
    if not (bundle / (EXECUTABLE_NAME + ".exe")).is_file():
        raise BuildError("Missing canonical Xenon executable in the bundle.")
    if not (bundle / (CLI_EXECUTABLE_NAME + ".exe")).is_file():
        raise BuildError("Missing canonical Xenon CLI executable in the bundle.")
    if any(path.name.casefold() == LEGACY_EXECUTABLE_NAME + ".exe"
           for path in bundle.iterdir()):
        raise BuildError("Legacy executable present in the canonical bundle. Rebuild from a clean output.")
    if not icons.is_dir() or not any(icons.glob("*.svg")):
        raise BuildError("Missing packaged SVG icons in the bundle.")
    if not (assets / "splash.png").is_file():
        raise BuildError("Missing packaged startup artwork in the bundle.")
    for name in ("qwindows.dll", "Qt6Core.dll", "Qt6Widgets.dll", "Qt6Svg.dll"):
        if not any(path.is_file() for path in internal.rglob(name)):
            raise BuildError(f"Missing Qt dependency: {name}")
    # libtorrent wheels can expose either a top-level extension or a
    # package implemented directly by a compiled __init__ module.
    top_level = (
        path for path in internal.glob("*.pyd")
        if path.name.split(".", 1)[0].lower() == "libtorrent"
    )
    package_extensions = (
        path for path in (internal / "libtorrent").glob("*.pyd")
        if path.name.split(".", 1)[0].lower() in ("__init__", "_libtorrent", "libtorrent")
    )
    if not any(path.is_file() for path in (*top_level, *package_extensions)):
        raise BuildError("Missing the native libtorrent extension.")


def bundle_hashes(bundle):
    """Record the exact file set to prevent accidental packaging of a stale bundle."""
    if bundle.is_symlink() or bundle.is_junction():
        raise BuildError("Bundle root must not be a link.")
    hashes = {}
    for path in sorted(bundle.rglob("*")):
        if path.is_symlink() or path.is_junction():
            raise BuildError(f"Unexpected link in bundle: {path}")
        if path.is_file():
            with path.open("rb") as stream:
                hashes[path.relative_to(bundle).as_posix()] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    return hashes


def smoke_test_cli(bundle, version):
    """Check the actual console bootloader without opening a user profile."""
    executable = bundle / (CLI_EXECUTABLE_NAME + ".exe")
    # A build's help/version/error paths must be usable from an ordinary
    # terminal, with no GUI, dependency discovery or profile acquisition.
    # Also exercise lazy imports with requests that fail preflight before
    # taking ownership or starting a network/process operation.
    for arguments, expected in (
        (("--version",), 0),
        (("--help",), 0),
        (("__invalid_command__",), 2),
        (("inspect", ".", "--json"), 2),
        (("download-media", "not-a-url", "-o", "smoke.mp4", "--json"), 2),
    ):
        try:
            result = subprocess.run(
                [str(executable), *arguments], cwd=bundle,
                stdin=subprocess.DEVNULL, capture_output=True,
                encoding="utf-8", errors="replace", timeout=60,
            )
        except subprocess.TimeoutExpired as error:
            raise BuildError(f"Frozen CLI did not exit after {arguments[0]}.") from error
        if result.returncode != expected:
            raise BuildError(f"Frozen CLI {arguments[0]} returned {result.returncode}; expected {expected}.")
        if arguments == ("--version",):
            valid = result.stdout.strip() == f"{DISPLAY_NAME} {version}" and not result.stderr.strip()
        elif arguments == ("--help",):
            valid = (not result.stderr.strip() and CLI_EXECUTABLE_NAME in result.stdout
                     and all(command in result.stdout for command in
                             ("inspect", "convert", "download", "inspect-url", "download-media")))
        else:
            valid = not result.stdout.strip() and "error:" in result.stderr.casefold()
        if not valid:
            raise BuildError(f"Unexpected output from frozen CLI {arguments[0]}.")


def pyinstaller_version():
    try:
        return distribution_version("PyInstaller")
    except PackageNotFoundError as error:
        raise BuildError("Install PyInstaller into the active release environment first.") from error


def build_bundle(output, version):
    dist = output / "bundle"
    manifest = output / "bundle-manifest.json"
    if dist.exists() or manifest.exists():
        raise BuildError("Bundle output already exists. Use --output for a new build.")
    tool_version = pyinstaller_version()
    signer_pin = update_signer_pin()
    release_key = update_release_key()
    if signer_pin and release_key:
        raise BuildError("Configure exactly one update trust mode.")
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm",
            "--distpath", str(dist),
            "--workpath", str(output / "work"),
            str(WINDOWS / "xenon.spec"),
        ],
        cwd=ROOT,
        check=True,
    )
    if runpy.run_path(str(ROOT / "xenon" / "metadata.py")).get("APPLICATION_NAME") != DISPLAY_NAME:
        raise BuildError("Application display name changed during the build.")
    if update_signer_pin() != signer_pin or update_release_key() != release_key:
        raise BuildError("Publisher pin or release key changed during the build.")
    finalize_bundle(output, version, tool_version=tool_version)


def finalize_bundle(output, version, *, tool_version=None):
    """Recheck a completed bundle and create its missing manifest.

    Recovery is only appropriate after a successful PyInstaller build of
    this version in the active environment. It does not replace runtime testing.
    """
    bundle = output / "bundle" / EXECUTABLE_NAME
    manifest = output / "bundle-manifest.json"
    if manifest.exists():
        raise BuildError("Bundle manifest already exists; it will not be overwritten.")
    verify_bundle(bundle)
    hashes = bundle_hashes(bundle)
    smoke_test_cli(bundle, version)
    if hashes != bundle_hashes(bundle):
        raise BuildError("Bundle files changed during the console smoke test. Create a new bundle.")
    record = {
        "version": version,
        "app_id": APP_ID,
        "display_name": DISPLAY_NAME,
        "executable_name": EXECUTABLE_NAME,
        "cli_executable_name": CLI_EXECUTABLE_NAME,
        "architecture": "win-x64",
        "update_signer_sha256": update_signer_pin(),
        "update_release_public_key": update_release_key(),
        "python": platform.python_version(),
        "pyinstaller": tool_version if tool_version is not None else pyinstaller_version(),
        "sha256": hashes,
    }
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    print(f"Bundle: {bundle / (EXECUTABLE_NAME + '.exe')}")
    print(f"Console: {bundle / (CLI_EXECUTABLE_NAME + '.exe')}")
    print("Test both executables before building the installer.")


def verified_bundle(output, version):
    bundle = output / "bundle" / EXECUTABLE_NAME
    manifest = output / "bundle-manifest.json"
    if not manifest.is_file():
        raise BuildError("No bundle manifest. Run the bundle stage first.")
    try:
        record = json.loads(manifest.read_text(encoding="utf-8"))
    except (ValueError, UnicodeError) as error:
        raise BuildError("Invalid bundle manifest.") from error
    if (not isinstance(record, dict) or record.get("version") != version
            or record.get("app_id") != APP_ID or record.get("architecture") != "win-x64"):
        raise BuildError("Bundle identity/version does not match the current application.")
    if record.get("update_signer_sha256", "") != update_signer_pin():
        raise BuildError("Publisher pin changed after the bundle was built. Create a new bundle.")
    if record.get("update_release_public_key", "") != update_release_key():
        raise BuildError("Release public key changed after the bundle was built. Create a new bundle.")
    if record.get("display_name") != DISPLAY_NAME:
        raise BuildError("Bundle display name changed or is missing. Create a new bundle.")
    if record.get("executable_name") != EXECUTABLE_NAME:
        raise BuildError("Bundle executable identity changed or is missing. Create a new bundle.")
    if record.get("cli_executable_name") != CLI_EXECUTABLE_NAME:
        raise BuildError("Bundle CLI executable identity changed or is missing. Create a new bundle.")
    verify_bundle(bundle)
    if record.get("sha256") != bundle_hashes(bundle):
        raise BuildError("Bundle files changed since the build. Create a new bundle.")
    return bundle


def find_iscc(explicit=None):
    if explicit is not None:
        path = explicit.expanduser().resolve()
        if path.is_file():
            return path
        raise BuildError(f"Inno Setup compiler was not found: {path}")

    roots = [Path(os.environ[key]) for key in ("ProgramFiles", "ProgramFiles(x86)")
             if os.environ.get(key)]
    if os.environ.get("LOCALAPPDATA"):
        roots.append(Path(os.environ["LOCALAPPDATA"]) / "Programs")
    for generation in ("7", "6"):
        for root in roots:
            path = root / ("Inno Setup " + generation) / "ISCC.exe"
            if path.is_file():
                return path
    found = shutil.which("ISCC.exe")
    if found:
        return Path(found).resolve()
    raise BuildError("Install Inno Setup 7 (or 6.6+), or pass --iscc with its ISCC.exe path.")


def build_installer(output, version, file_version, iscc=None):
    bundle = verified_bundle(output, version)
    installer_dir = output / "installer"
    installer = installer_dir / f"{RELEASE_ASSET_PREFIX}-{version}-win-x64-setup.exe"
    if installer.exists():
        raise BuildError("Installer already exists. Use a new output directory.")
    compiler = find_iscc(iscc)
    installer_dir.mkdir(parents=True, exist_ok=True)
    arguments = [
        str(compiler),
        "--define=AppDisplayName=" + DISPLAY_NAME,
        "--define=AppExecutableName=" + EXECUTABLE_NAME,
        "--define=AppVersion=" + version,
        "--define=ReleaseAssetPrefix=" + RELEASE_ASSET_PREFIX,
        "--define=FileVersion=" + file_version,
        "--define=BundleDir=" + str(bundle),
        "--define=InstallerDir=" + str(installer_dir),
    ]
    icon = ROOT / "xenon" / "assets" / "xenon.ico"
    if icon.is_file():
        arguments.append("--define=AppIcon=" + str(icon))
    # Include the verified bundle's exact file inventory as a temporary
    # installer resource. Migration checks every installed file before
    # retiring the old executable (including when a copy error was ignored).
    hashes = json.loads((output / "bundle-manifest.json").read_text(encoding="utf-8"))["sha256"]
    with tempfile.TemporaryDirectory(dir=output) as temporary:
        verification = Path(temporary) / "bundle-verification.txt"
        with verification.open("w", encoding="utf-8", newline="\n") as stream:
            for name, digest in sorted(hashes.items()):
                if any(character in name for character in "\r\n|"):
                    raise BuildError("Unsupported filename in bundle verification inventory.")
                stream.write(f"{digest}|{name}\n")
        arguments.append("--define=BundleVerificationFile=" + str(verification.resolve()))
        arguments.append(str(WINDOWS / "xenon.iss"))
        subprocess.run(arguments, cwd=ROOT, check=True)
    if not installer.is_file():
        raise BuildError("Compiler completed but the expected installer was not produced.")
    print(f"Installer: {installer}")


def verify_release_publisher(installer, version):
    # Reuse exactly the verifier used by the packaged application. A script
    # executed by path needs the project root on sys.path.
    sys.path.insert(0, str(ROOT))
    try:
        from xenon.shared.errors import OperationError
        from xenon.features.updates.application.service import Release, verify_publisher
        try:
            verify_publisher(installer, Release(version, installer.name, "", 0, ""))
        except OperationError as error:
            raise BuildError(str(error)) from error
    finally:
        sys.path.pop(0)


def finalize_release(output, version, *, manual=False, key_file=None):
    """Finalize a release using Authenticode, a signed manifest, or manual distribution."""
    if not re.fullmatch(r"(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*)){1,3}", version):
        raise BuildError("Only stable numeric releases can be finalized for the updater.")
    pin = update_signer_pin()
    release_key = update_release_key()
    key = None
    if key_file is not None:
        if manual or pin or not release_key:
            raise BuildError("Manifest signing requires an embedded release public key and an empty certificate pin.")
        key = load_update_key(key_file, release_key)
    elif release_key:
        raise BuildError("This build has a release public key. Use finalize-keyed-release with --key-file.")
    if manual and pin:
        raise BuildError("Manual release requires an empty publisher certificate pin. Use finalize-release for a signed build.")
    if not manual and not pin and key is None:
        raise BuildError("No trusted publisher certificate is configured. Use finalize-manual-release for manual distribution.")
    verified_bundle(output, version)
    installer = output / "installer" / f"{RELEASE_ASSET_PREFIX}-{version}-win-x64-setup.exe"
    manifest = output / "release-manifest.json"
    signature_path = output / "release-manifest.sig"
    if manifest.exists() or signature_path.exists():
        raise BuildError("Release manifest or signature already exists. It will not be overwritten.")
    if installer.is_symlink() or installer.is_junction() or not installer.is_file():
        raise BuildError("Missing regular installer file.")
    size = installer.stat().st_size
    if not 0 < size <= 1024 * 1024 * 1024:
        raise BuildError("Installer size is outside the updater limit.")
    with installer.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if not manual and key is None:
        verify_release_publisher(installer, version)
    with installer.open("rb") as stream:
        checked_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if installer.stat().st_size != size or digest != checked_digest:
        raise BuildError("Installer changed during verification.")
    record = {
        "schema": 1,
        "app_id": APP_ID,
        "version": version,
        "tag": "v" + version,
        "architecture": "win-x64",
        "update_signer_sha256": pin,
        "asset": {"name": installer.name, "size": size, "sha256": digest},
    }
    if manual:
        record["distribution"] = "manual"
        record["publisher_signature_verified"] = False
    if key is not None:
        record["distribution"] = "authenticated"
        record["publisher_signature_verified"] = False
        record["release_public_key"] = release_key
        raw = (json.dumps(record, indent=2) + "\n").encode("utf-8")
        signature = key.sign(raw)
        key.public_key().verify(signature, raw)
        created = []
        try:
            with manifest.open("xb") as stream:
                created.append(manifest)
                stream.write(raw)
            with signature_path.open("xb") as stream:
                created.append(signature_path)
                stream.write(signature)
        except OSError:
            for path in reversed(created):
                path.unlink(missing_ok=True)
            raise
        print(f"Authenticated unsigned installer: {installer}")
        print(f"Detached release signature: {signature_path}")
    else:
        with manifest.open("x", encoding="utf-8") as stream:
            json.dump(record, stream, indent=2)
            stream.write("\n")
    if manual:
        print(f"Manual release asset (checksum only): {installer}")
        print("Publisher signature was not verified. In-app installation remains disabled.")
    elif key is None:
        print(f"Verified release asset: {installer}")
    print(f"Release manifest: {manifest}")
    print("Publish only after completing the Windows release checklist.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("bundle", "finalize-bundle", "installer", "finalize-release", "finalize-manual-release", "generate-update-key", "finalize-keyed-release"))
    parser.add_argument("--output", type=Path, help="Override dist/windows/<version>")
    parser.add_argument("--iscc", type=Path, help="Path to ISCC.exe for the installer stage")
    parser.add_argument("--key-file", type=Path, help="Encrypted private update key outside the repository")
    args = parser.parse_args(argv)
    try:
        if args.stage == "generate-update-key":
            generate_update_key(args.key_file)
            return 0
        if args.stage == "finalize-keyed-release" and args.key_file is None:
            raise BuildError("finalize-keyed-release requires --key-file.")
        if args.key_file is not None and args.stage != "finalize-keyed-release":
            raise BuildError("--key-file is only for update key generation and authenticated release finalization.")
        require_windows_x64()
        version, file_version = release_info()
        output = (args.output or ROOT / "dist" / "windows" / version).resolve()
        if args.stage == "bundle":
            build_bundle(output, version)
        elif args.stage == "finalize-bundle":
            finalize_bundle(output, version)
        elif args.stage == "installer":
            build_installer(output, version, file_version, args.iscc)
        elif args.stage == "finalize-manual-release":
            finalize_release(output, version, manual=True)
        elif args.stage == "finalize-keyed-release":
            finalize_release(output, version, key_file=args.key_file)
        else:
            finalize_release(output, version)
    except (BuildError, OSError, subprocess.CalledProcessError) as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
