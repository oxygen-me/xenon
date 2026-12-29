# Xenon

Xenon is a Windows desktop utility for working with media, downloads, torrents,
and a local media library from one interface.

## Features

- Inspect media files and stream metadata.
- Convert local media with FFmpeg.
- Manage authorized downloads and torrents, including selected files.
- Browse and organize a local media library.
- Configure tool locations and install, update or repair managed media tools.
- Check for new Xenon releases from Settings.

## Download

Visit [GitHub Releases](https://github.com/oxygen-me/xenon-122/releases) and
download the Windows x64 installer for the version you want. The installer
packages the Python runtime and required application libraries. FFmpeg,
FFprobe and yt-dlp are separate tools that can be discovered or managed
from Xenon's Settings workspace.

The initial release is an unsigned alpha. Verify the downloaded installer
against its published checksum. A checksum does not authenticate its publisher.
Automatic application installation is intentionally disabled; updates are
installed manually using a new installer from the official releases page.

The installer requests administrator approval for the machine-wide install.
Xenon normally runs without elevation. Its application data is per-user;
uninstalling the program does not delete that data.

## Development

Use 64-bit Python 3.13 on Windows. From the repository root, create and
activate a virtual environment, then install the project and development extras:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev,release]"
python -m pytest
python -m xenon
```

See [Windows installer build](https://github.com/oxygen-me/xenon-122/blob/v0.1.0/packaging/windows/README.md) for the Windows distribution process.
The release source, build scripts, license and required third-party notices
and source materials should accompany the corresponding release.

## Issues and license

Report bugs in [GitHub Issues](https://github.com/oxygen-me/xenon-122/issues)
with the Xenon version, Windows version and reproducible steps. Avoid including
credentials or private information.

Xenon is licensed under GNU GPL v3; see the repository's LICENSE file for the
actual terms. Third-party components have their own applicable licenses.
