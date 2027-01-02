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

## Dependency policy

1. Prefer the Python standard library, existing packages, Qt and established
   media backends when they are sufficient.
2. Do not add dependencies that duplicate sufficient existing functionality.
3. Use a specialized engine when implementing and maintaining an equivalent
   internally would be disproportionate. Demonstrate the capability gap and
   assess packaging, size, licenses/source availability and maintenance first.
4. Prefer upstream releases or established upstream-endorsed binary providers.
5. Verify managed downloads against published checksums and signatures where
   available. Preserve mandatory TLS verification and existing stricter
   application-update trust policies.
6. Preserve user control of dependency selection and installation paths;
   distinguish managed installations from user-provided tools.
7. Isolate backend-specific implementation behind internal interfaces.

Ordinary HTTP(S) file transfers do not inherently require requests or aria2;
FFprobe already handles technical media inspection. Conversely, Xenon should
not reimplement codecs or mature protocol engines just to reduce dependencies.
A new Qt module, plugin or native runtime also requires actual bundle testing
and distribution review even if its Python package is already installed.

The [curated dependency catalogue](../versions/2.0/dependency-catalogue.md)
is exposed in Settings → Dependencies in 2.0. Managed installation and
update/repair are user-authorized, use the existing verified release
workflow, and do not overwrite a user-provided installation. Removal and
restoring a recorded recovery copy take effect on restart. Removed files are
retained; removal is not a disk-space cleanup operation.

## Development and distribution

Install the `dev` extra for pytest and pytest-qt; the `release` extra adds
build and PyInstaller. Inno Setup is required separately for the Windows
installer. Follow [Windows packaging](../../packaging/windows/README.md) and
review the actual bundle's third-party notices and source obligations before
distribution.

The initial [design document](../versions/0.1/initial-design.md) listed possible dependencies for
future features. Pillow, Mutagen, Send2Trash, Rich, NumPy, PyAV, and the other
exploratory packages are not current runtime requirements.
