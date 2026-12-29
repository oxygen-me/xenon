# PyInstaller one-folder build for Xenon (Windows x64).
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(SPECPATH).resolve().parents[1]
ASSETS = ROOT / "xenon" / "assets"
ICONS = ASSETS / "icons" / "lucide"
if not ICONS.is_dir() or not any(ICONS.glob("*.svg")):
    raise SystemExit("Missing packaged assets: xenon/assets/icons/lucide/*.svg")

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

a = Analysis(
    [str(ROOT / "xenon" / "__main__.py")],
    pathex=[str(ROOT)],
    binaries=torrent_binaries,
    datas=[(str(ASSETS), "xenon/assets")],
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
    name="xenon-122",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    contents_directory="_internal",
    icon=str(icon) if icon.is_file() else None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="xenon-122",
)
