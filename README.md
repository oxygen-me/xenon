<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="xenon/assets/xenon-wordmark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/branding/xenon-wordmark-on-light.svg">
    <img alt="Xenon" src="docs/branding/xenon-wordmark-on-light.svg" width="224">
  </picture>
</h1>

A local-first media toolbox for Windows.

Inspect, convert, edit, download and organize media in one desktop application.

**[Download Xenon for Windows](https://github.com/oxygen-me/xenon/releases/latest)**

## Features

- **Inspect:** examine local media and remote media metadata, streams and formats.
- **Convert:** configure audio, video and subtitle streams and convert supported formats using FFmpeg.
- **Edit:** preview local audio/video, trim, split and rearrange clips on a single-source timeline, and export a new file without modifying the original.
- **Download:** retrieve authorized media from supported sources using yt-dlp or download direct HTTP(S) files with progress, cancellation and safe conditional resume.
- **Cross-feature actions:** send compatible local files and completed results between Library, Inspect, Convert, Downloads and Edit.
- **Torrents:** import user-provided torrent files and magnet links, choose files, and manage transfers.
- **Library:** index local files, search filenames and paths, combine filters, and choose List, Details or Grid with optional media thumbnails. Folder imports are media-first by default.
- **Tasks:** monitor activity, progress, errors and cancellation.
- **Settings:** switch between Light and Dark, configure paths, install or update managed FFmpeg/FFprobe and yt-dlp, and manually check for authenticated application updates. Xenon also checks for new stable releases on startup and asks before downloading an update. Restart-required changes have an explicit restart action.

## Installation

The Windows x64 installer is available on [GitHub Releases](https://github.com/oxygen-me/xenon/releases/latest). Windows requests administrator approval for machine-wide installation; Xenon itself runs without elevation.

Choose whether to create Start menu and desktop shortcuts during a fresh installation. Updates preserve existing shortcut choices and custom installation locations. Starting with 1.1.2, new installations use `%ProgramFiles%\Xenon` and `xenon.exe`.

Upgrading an older default-path installation moves the active application to the canonical directory. On first launch, Xenon offers to migrate your existing per-user profile, retaining the original as a recovery copy. Your media files and download destinations are not moved. The old program directory may retain uninstall records and owned runtime files; leave it intact until normal uninstallation.

Supported release baseline: Windows 10 or newer (x64). Python is required for development, not for the packaged application.

The repository has moved to `oxygen-me/xenon`. If an older version cannot check for updates after the rename, download the latest installer manually. An intermediate release is not required for the supported legacy machine-wide installer and user profile.

## Development

Xenon uses Python 3.13, PySide6, FFmpeg, FFprobe, yt-dlp and libtorrent. Install dev and release dependencies in a virtual environment:

```powershell
python -m pip install -e ".[dev,release]"
python -m pytest
python -m xenon
```

The local Python distribution and GUI entry point are now `xenon`. When switching an existing development checkout from the old distribution name, use a fresh virtual environment and install from this checkout with the command above to avoid a stale editable installation and launcher.

The 2.0 CLI supports local and remote inspection, conversion, direct file
downloads and media downloads, including batches and JSON output. In a
development environment, use `python -m xenon.cli --help` or the installed
Python console script `xenon-cli --help`. Windows 2.0 bundles and installers
include `xenon-cli.exe` alongside the GUI. From PowerShell, use its actual
installation path (no automatic PATH modification):

```powershell
& "$env:ProgramFiles\Xenon\xenon-cli.exe" --help
```

Close the GUI before running an operational CLI command. See the [CLI
reference](docs/versions/2.0/cli.md) for the supported commands and
[Windows packaging](packaging/windows/README.md) for build and release instructions.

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

Use `python -m pytest -q --durations=15` to identify slow individual
tests and fixture teardown. Qt tests share an application and explicitly
drain scheduled object deletions at test boundaries; this prevents global
theme tests from restyling widget trees that earlier tests have retired.

For pure-Python boundary checks without importing Qt or running native integrations:

```powershell
python -m unittest discover -s tests -t . -p "test_*boundaries.py"
```

See the [1.2.0 release notes](docs/versions/1.2/release-notes-1.2.0.md), [documentation index](docs/README.md), [1.0 architecture baseline](docs/versions/1.0/architecture.md), and [dependency overview](docs/reference/dependencies.md). See the [1.1.2 migration design](docs/versions/1.1/migration-1.1.2.md), [permanent legacy compatibility policy](docs/reference/legacy-compatibility.md), and [release checklist](packaging/windows/RELEASE_CHECKLIST.md) before publishing.

## License

Xenon is distributed under the [GNU GPL v3](LICENSE.md).
Third-party dependencies retain their own licenses; see [third-party notices](licenses/THIRD_PARTY_NOTICES.md).
