"""Build and validate a Windows bundle, then compile its installer.

Run the bundle outside the repository before compiling the installer.
The build does not install external media tools. The compiled installer
advertises optional Windows file and protocol handlers.
"""
import argparse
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
from importlib.metadata import PackageNotFoundError, version as distribution_version
from pathlib import Path

from packaging.version import InvalidVersion, Version


ROOT = Path(__file__).resolve().parents[2]
WINDOWS = Path(__file__).resolve().parent
NAME = "xenon-122"
APP_ID = "me.oxygen.xenon-122"


class BuildError(RuntimeError):
    pass


def release_info(root=ROOT):
    metadata = runpy.run_path(str(root / "xenon" / "metadata.py"))
    if metadata.get("APPLICATION_NAME") != NAME or metadata.get("APPLICATION_ID") != APP_ID:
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


def require_windows_x64():
    if (sys.platform != "win32" or struct.calcsize("P") != 8
            or platform.machine().lower() not in ("amd64", "x86_64")):
        raise BuildError("Build on x64 Windows using 64-bit Python 3.13.")
    if sys.version_info[:2] != (3, 13):
        raise BuildError("The package targets Python 3.13.")


def verify_bundle(bundle):
    internal = bundle / "_internal"
    icons = internal / "xenon" / "assets" / "icons" / "lucide"
    if not (bundle / (NAME + ".exe")).is_file():
        raise BuildError("Missing Xenon executable in the bundle.")
    if not icons.is_dir() or not any(icons.glob("*.svg")):
        raise BuildError("Missing packaged SVG icons in the bundle.")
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
    if update_signer_pin() != signer_pin:
        raise BuildError("Publisher pin changed during the build.")
    finalize_bundle(output, version, tool_version=tool_version)


def finalize_bundle(output, version, *, tool_version=None):
    """Recheck a completed bundle and create its missing manifest.

    Recovery is only appropriate after a successful PyInstaller build of
    this version in the active environment. It does not replace runtime testing.
    """
    bundle = output / "bundle" / NAME
    manifest = output / "bundle-manifest.json"
    if manifest.exists():
        raise BuildError("Bundle manifest already exists; it will not be overwritten.")
    verify_bundle(bundle)
    record = {
        "version": version,
        "app_id": APP_ID,
        "architecture": "win-x64",
        "update_signer_sha256": update_signer_pin(),
        "python": platform.python_version(),
        "pyinstaller": tool_version if tool_version is not None else pyinstaller_version(),
        "sha256": bundle_hashes(bundle),
    }
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    print(f"Bundle: {bundle / (NAME + '.exe')}")
    print("Launch and test this executable before building the installer.")


def verified_bundle(output, version):
    bundle = output / "bundle" / NAME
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
    raise BuildError("Install Inno Setup 7 (or 6), or pass --iscc with its ISCC.exe path.")


def build_installer(output, version, file_version, iscc=None):
    bundle = verified_bundle(output, version)
    installer_dir = output / "installer"
    installer = installer_dir / f"{NAME}-{version}-win-x64-setup.exe"
    if installer.exists():
        raise BuildError("Installer already exists. Use a new output directory.")
    compiler = find_iscc(iscc)
    installer_dir.mkdir(parents=True, exist_ok=True)
    arguments = [
        str(compiler),
        "--define=AppVersion=" + version,
        "--define=FileVersion=" + file_version,
        "--define=BundleDir=" + str(bundle),
        "--define=InstallerDir=" + str(installer_dir),
    ]
    icon = ROOT / "xenon" / "assets" / "xenon.ico"
    if icon.is_file():
        arguments.append("--define=AppIcon=" + str(icon))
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
        from xenon.core.errors import OperationError
        from xenon.services.application_update import Release, verify_publisher
        try:
            verify_publisher(installer, Release(version, installer.name, "", 0, ""))
        except OperationError as error:
            raise BuildError(str(error)) from error
    finally:
        sys.path.pop(0)


def finalize_release(output, version, *, manual=False):
    """Finalize a signed update or an explicitly manual-distribution installer.

    Manual mode records integrity only; it does not authenticate a publisher
    and cannot enable in-app installation. The signed path is unchanged.
    """
    if not re.fullmatch(r"(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*)){1,3}", version):
        raise BuildError("Only stable numeric releases can be finalized for the updater.")
    pin = update_signer_pin()
    if manual and pin:
        raise BuildError("Manual release requires an empty publisher certificate pin. Use finalize-release for a signed build.")
    if not manual and not pin:
        raise BuildError("No trusted publisher certificate is configured. Use finalize-manual-release for manual distribution.")
    verified_bundle(output, version)
    installer = output / "installer" / f"{NAME}-{version}-win-x64-setup.exe"
    manifest = output / "release-manifest.json"
    if manifest.exists():
        raise BuildError("Release manifest already exists. It will not be overwritten.")
    if installer.is_symlink() or installer.is_junction() or not installer.is_file():
        raise BuildError("Missing regular installer file.")
    size = installer.stat().st_size
    if not 0 < size <= 1024 * 1024 * 1024:
        raise BuildError("Installer size is outside the updater limit.")
    with installer.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if not manual:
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
    with manifest.open("x", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
    if manual:
        print(f"Manual release asset (checksum only): {installer}")
        print("Publisher signature was not verified. In-app installation remains disabled.")
    else:
        print(f"Verified release asset: {installer}")
    print(f"Release manifest: {manifest}")
    print("Publish only after completing the Windows release checklist.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("bundle", "finalize-bundle", "installer", "finalize-release", "finalize-manual-release"))
    parser.add_argument("--output", type=Path, help="Override dist/windows/<version>")
    parser.add_argument("--iscc", type=Path, help="Path to ISCC.exe for the installer stage")
    args = parser.parse_args(argv)
    try:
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
        else:
            finalize_release(output, version)
    except (BuildError, OSError, subprocess.CalledProcessError) as error:
        print(f"Build failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
