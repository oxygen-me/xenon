# Xenon

A local-first media utility toolbox for Windows.

Xenon brings media inspection, conversion, downloading, torrent management and a local media library into one desktop application.

## Features

- **Inspect:** examine local media and remote media metadata, streams and formats.
- **Convert:** configure audio, video and subtitle streams and convert supported formats using FFmpeg.
- **Download:** retrieve authorized media from supported sources using yt-dlp.
- **Torrents:** import user-provided torrent files and magnet links, choose files, and manage transfers.
- **Library:** index local files, search filenames and paths, combine filters, and choose List, Details or Grid with optional media thumbnails. Folder imports are media-first by default.
- **Tasks:** monitor activity, progress, errors and cancellation.
- **Settings:** switch between Light and Dark, configure paths, install or update managed FFmpeg/FFprobe and yt-dlp, and check for authenticated application updates. Restart-required changes have an explicit restart action.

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

## Project structure and tests

- `xenon/features/`: feature-owned domain, execution/application, persistence and presentation code.
- `xenon/shared/`: shared models, events, task contracts and validation.
- `xenon/infrastructure/`: native media, process, networking, dependency and task adapters.
- `xenon/application/`: composition, lifecycle, dependency orchestration and cross-feature services.
- `xenon/gui/`: shell, dashboard, reusable components, platform integration and theme.
- `tests/`: regression tests grouped by feature and shared responsibility, including architecture and release tests.

Run the whole suite from the repository root on Windows with `python -m pytest`. To focus on a feature or architectural boundaries:

```powershell
python -m pytest tests/features/conversion
python -m pytest tests/architecture
```

For pure-Python boundary checks without importing Qt or running native integrations:

```powershell
python -m unittest discover -s tests -t . -p "test_*boundaries.py"
```

See the [documentation index](docs/README.md), [1.0 architecture baseline](docs/versions/1.0/architecture.md), and [dependency overview](docs/reference/dependencies.md). The 1.0 update bridge retains the existing Windows installation/data identifiers and signed-manifest protocol; review the [release checklist](packaging/windows/RELEASE_CHECKLIST.md) before publishing.

## License

Xenon is distributed under the [GNU GPL v3](LICENSE.md).
Third-party dependencies retain their own licenses; see [third-party notices](licenses/THIRD_PARTY_NOTICES.md).
