# Xenon 0.1.0 — initial public alpha

Xenon is a Windows desktop utility for inspecting and converting local media,
managing authorized downloads and torrents, and organizing a local media library.

## What's included

- Media inspection and conversion using FFmpeg and FFprobe.
- Download and torrent workflows, including file selection and transfer management.
- Local library and persistent settings.
- Managed FFmpeg and yt-dlp installation, update and repair.
- Windows installer with optional .torrent and magnet associations.
- Application update checks and a link to the official release page.

## Installation

Download `xenon-122-0.1.0-win-x64-setup.exe` from the release assets. The
installer targets x64 Windows and requires at least Windows 10 build 17763.
Python is bundled and does not need to be installed separately. The installer
requires administrator approval and installs for all users; Xenon itself
runs with normal user privileges. In Settings, install the managed media tools
if you need them and they are not already available.

The installer is unsigned. Windows may show an unknown-publisher or
reputation warning. Download only from the project's official GitHub releases,
verify its checksum against the supplied release manifest, and respect any
Windows or organizational security restrictions. A matching checksum is not
a digital signature.

## Updates and limitations

- This is an early alpha; bugs and incompatibilities may remain.
- Updates are installed manually. The application checks the official release
  page but will not download or execute unsigned application updates.
- Managed tools are separate downloads. Internet access is needed for those
  installs and update checks.
- The Windows installer is the supported distribution for this release.

## Source and feedback

Xenon is licensed under GNU GPL v3. The source for this release is available
at the [v0.1.0 tag](https://github.com/oxygen-me/xenon-122/tree/v0.1.0).
See the release's reviewed notices and corresponding-source materials for
the bundled third-party components.

Report issues at <https://github.com/oxygen-me/xenon-122/issues>. Include the
application version, Windows version and steps to reproduce the problem.
Do not include private data, download URLs containing credentials or secrets.
