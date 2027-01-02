# PyInstaller one-folder build for Xenon (Windows x64).
from importlib.metadata import distribution
from pathlib import Path
import runpy

ROOT = Path(SPECPATH).resolve().parents[1]
metadata = runpy.run_path(str(ROOT / "xenon" / "metadata.py"))
executable_name = metadata["EXECUTABLE_NAME"]
cli_executable_name = metadata["CLI_EXECUTABLE_NAME"]
ASSETS = ROOT / "xenon" / "assets"
ICONS = ASSETS / "icons" / "lucide"
SPLASH = ROOT / "packaging" / "windows" / "artwork" / "splash.png"
if not ICONS.is_dir() or not any(ICONS.glob("*.svg")):
    raise SystemExit("Missing packaged assets: xenon/assets/icons/lucide/*.svg")
if not SPLASH.is_file():
    raise SystemExit("Missing startup artwork: packaging/windows/artwork/splash.png")

# Include any DLLs shipped in the installed libtorrent wheel, retaining their
# wheel-relative paths. PyInstaller's analysis handles the extension itself.
torrent_dist = distribution("libtorrent")
torrent_binaries = [
    (str(torrent_dist.locate_file(record)), str(record.parent))
    for record in (torrent_dist.files or ())
    if record.suffix.lower() == ".dll"
    and ".." not in record.parts
    and not record.is_absolute()
]

# Preserve the original license files from the exact installed wheels.
crypto_license_datas = []
for package in ("cryptography", "cffi", "pycparser"):
    dist = distribution(package)
    records = []
    for record in dist.files or ():
        if record.is_absolute() or ".." in record.parts or len(record.parts) < 2:
            continue
        if not record.parts[0].endswith(".dist-info"):
            continue
        relative = Path(*record.parts[1:])
        if relative.parts[0] == "licenses" or relative.name.upper().startswith(("LICENSE", "COPYING", "NOTICE")):
            source = dist.locate_file(record)
            if source.is_file():
                records.append((str(source), str(Path("xenon/assets/licenses") / package / relative.parent)))
    if not records:
        raise SystemExit(f"Missing installed license files for {package}")
    crypto_license_datas.extend(records)

a = Analysis(
    [str(ROOT / "xenon" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=torrent_binaries,
    datas=[(str(ASSETS), "xenon/assets"), (str(SPLASH), "xenon/assets")] + crypto_license_datas,
    hiddenimports=["libtorrent", "truststore._windows"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)

icon = ASSETS / "xenon.ico"
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=executable_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    contents_directory="_internal",
    icon=str(icon) if icon.is_file() else None,
)
# Analyze the console entry point separately. Each executable carries its
# own startup script and Python archive; COLLECT shares external resources.
# Do not run CLI commands through the windowed bootloader or GUI bootstrap.
cli = Analysis(
    [str(ROOT / "xenon" / "cli" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=[],
    hiddenimports=["truststore._windows"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
cli_pyz = PYZ(cli.pure)
cli_exe = EXE(
    cli_pyz,
    cli.scripts,
    [],
    exclude_binaries=True,
    name=cli_executable_name,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    contents_directory="_internal",
    icon=str(icon) if icon.is_file() else None,
)
coll = COLLECT(
    exe,
    cli_exe,
    a.binaries,
    a.datas,
    cli.binaries,
    cli.datas,
    strip=False,
    upx=False,
    name=executable_name,
)
