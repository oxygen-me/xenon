# Xenon

A local-first media utility toolbox for Windows.

Xenon brings media inspection, conversion, downloading, torrent management and a local media library into one desktop application.

## Features

- **Inspect:** examine local media and remote media metadata, streams and formats.
- **Convert:** configure audio, video and subtitle streams and convert supported formats using FFmpeg.
- **Download:** retrieve authorized media from supported sources using yt-dlp.
- **Torrents:** import user-provided torrent files and magnet links, choose files, and manage transfers.
- **Library:** scan, index, search and filter local media.
- **Tasks:** monitor activity, progress, errors and cancellation.
- **Settings:** configure paths, install or update managed FFmpeg/FFprobe and yt-dlp, and check for authenticated application updates.

## Installation

Download the latest Windows x64 installer from [GitHub Releases](https://github.com/oxygen-me/xenon-122/releases/latest).
The installer is machine-wide and Windows requests administrator approval; the application normally runs without elevation.

Supported release baseline: Windows 10 or newer (x64). Python is required for development, not for the packaged application.

The product name is Xenon; the repository, executable, release filenames and legacy data/installer identifiers still use `xenon-122` for compatibility with published releases.

## Development

Xenon uses Python 3.13, PySide6, FFmpeg, FFprobe, yt-dlp and libtorrent. Install dev and release dependencies in a virtual environment:

```powershell
python -m pip install -e ".[dev,release]"
python -m pytest
python -m xenon
```

The application is GUI-first; a complete CLI has not been implemented. See [Windows packaging](packaging/windows/README.md) for build and release instructions.

The 1.0 restructuring is tracked on the development branch. See [architecture](docs/architecture-1.0.md) and [module migration inventory](docs/module-migration-1.0.md) on that branch. The published 0.1.x line remains alpha software.

## License

Xenon is distributed under the [GNU GPL v3](LICENSE.md).
Third-party dependencies retain their own licenses; see [third-party notices](licenses/THIRD_PARTY_NOTICES.md).
