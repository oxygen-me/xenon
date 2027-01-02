"""Immutable application configuration."""

from dataclasses import dataclass, field
from pathlib import Path, PureWindowsPath

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_local_path
from xenon.shared.files.staging import is_incomplete_media_path
from xenon.shared.tasks.preferences import SchedulingPreferences, validate_scheduling


@dataclass(frozen=True)
class DirectoryPreferences:
    """Optional local output presets; None preserves the workflow default."""

    download_directory: Path | None = None
    export_directory: Path | None = None


@dataclass(frozen=True)
class ApplicationSettings:
    ffmpeg_directory: Path | None = None
    ytdlp_path: Path | None = None
    scheduling: SchedulingPreferences = field(default_factory=SchedulingPreferences)
    directories: DirectoryPreferences = field(default_factory=DirectoryPreferences)


def validate_settings(settings: ApplicationSettings) -> None:
    if not isinstance(settings, ApplicationSettings):
        raise ValidationError("Invalid application settings.")
    validate_scheduling(settings.scheduling)
    validate_directories(settings.directories)
    for path in (settings.ffmpeg_directory, settings.ytdlp_path):
        if path is None:
            continue
        if not isinstance(path, Path):
            raise ValidationError("Expected a dependency path.")
        validate_local_path(path)
        windows = PureWindowsPath(path)
        if not windows.is_absolute() or ".." in windows.parts:
            raise ValidationError("Expected an absolute local dependency path.")
    if settings.ytdlp_path is not None and PureWindowsPath(settings.ytdlp_path).suffix.lower() != ".exe":
        raise ValidationError("Expected a yt-dlp executable path.")



def validate_directories(preferences: DirectoryPreferences) -> None:
    if not isinstance(preferences, DirectoryPreferences):
        raise ValidationError("Invalid directory preferences.")
    for path in (preferences.download_directory, preferences.export_directory):
        if path is None:
            continue
        if not isinstance(path, Path):
            raise ValidationError("Expected an output directory path.")
        validate_local_path(path)
        windows = PureWindowsPath(path)
        if not windows.is_absolute() or ".." in windows.parts:
            raise ValidationError("Expected an absolute local output directory.")
        if is_incomplete_media_path(windows):
            raise ValidationError("Incomplete media storage cannot be an output directory.")
