# Xenon dependencies

The authoritative Python dependency declarations and exact tested runtime and
development versions are in [pyproject.toml](../../pyproject.toml). Xenon targets
CPython 3.13 and Windows x64. Keep changes to native libraries and Python
versions separate from feature changes, and test actual Windows wheels and
bundles before releasing.

## Python runtime

| Package | Role |
|---|---|
| PySide6 | Qt Widgets desktop interface and Qt worker/IPC APIs |
| libtorrent | Native torrent session and transfer management |
| platformdirs | Stable per-user application-data location |
| packaging | Version comparison and release version handling |
| truststore | Native Windows certificate verification for HTTPS |
| cryptography | Ed25519 release signing/verification |

## External executables

| Tool | Role |
|---|---|
| FFmpeg | Media conversion and stream processing |
| FFprobe | Local media inspection |
| yt-dlp | Remote metadata extraction and authorized media downloads |

The Windows bundle does not copy these executables from the build machine.
Xenon discovers configured and available tools or installs managed versions
from the supported distributions. Active and saved paths are distinct until
restart. Managed replacements are staged and activated on the next launch.

## Development and distribution

Install the `dev` extra for pytest and pytest-qt; the `release` extra adds
build and PyInstaller. Inno Setup is required separately for the Windows
installer. Follow [Windows packaging](../../packaging/windows/README.md) and
review the actual bundle's third-party notices and source obligations before
distribution.

The initial [design document](../versions/0.1/initial-design.md) listed possible dependencies for
future features. Pillow, Mutagen, Send2Trash, Rich, NumPy, PyAV, and the other
exploratory packages are not current runtime requirements.
