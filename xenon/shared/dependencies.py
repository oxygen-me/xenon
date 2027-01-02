"""Curated Windows media-tool registry and managed-installation contracts.

Only these trusted, compiled-in entries are supported. The registry is
metadata, not executable package instructions or a user-editable manifest.
"""

from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType

from xenon.shared.errors import OperationError


class ManagedOperation(StrEnum):
    INSTALL = "install"
    UPDATE_REPAIR = "update_repair"
    REMOVE = "remove"
    ROLLBACK = "rollback"


@dataclass(frozen=True)
class DependencySpec:
    key: str
    title: str
    purpose: str
    features: tuple[str, ...]
    provider: str
    release_url: str
    release_endpoint: str
    source_url: str
    notice_url: str
    verification: str
    executables: tuple[str, ...]
    search_key: str
    settings_field: str
    installation_path_attribute: str
    platform: str = "Windows x64"
    release_policy: str = "Current stable release"
    operations: tuple[ManagedOperation, ...] = (
        ManagedOperation.INSTALL, ManagedOperation.UPDATE_REPAIR,
        ManagedOperation.REMOVE, ManagedOperation.ROLLBACK,
    )


DEPENDENCIES = MappingProxyType({
    "ffmpeg": DependencySpec(
        key="ffmpeg",
        title="FFmpeg / FFprobe",
        purpose="Inspect, convert and process media files.",
        features=("Inspect", "Convert", "Edit", "Library previews", "Media download processing"),
        provider="Gyan FFmpeg essentials build",
        release_url="https://github.com/GyanD/codexffmpeg/releases",
        release_endpoint="https://api.github.com/repos/GyanD/codexffmpeg/releases/latest",
        source_url="https://github.com/FFmpeg/FFmpeg",
        notice_url="https://github.com/GyanD/codexffmpeg",
        verification="Published archive SHA-256 and size; validate both executables.",
        executables=("bin/ffmpeg.exe", "bin/ffprobe.exe"),
        search_key="ffmpeg_tool",
        settings_field="ffmpeg_directory",
        installation_path_attribute="directory",
    ),
    "yt-dlp": DependencySpec(
        key="yt-dlp",
        title="yt-dlp",
        purpose="Find and download media from supported links.",
        features=("Remote media metadata", "Media downloads"),
        provider="yt-dlp upstream releases",
        release_url="https://github.com/yt-dlp/yt-dlp/releases",
        release_endpoint="https://github.com/yt-dlp/yt-dlp/releases/latest/download/",
        source_url="https://github.com/yt-dlp/yt-dlp",
        notice_url="https://github.com/yt-dlp/yt-dlp#license",
        verification="Published SHA2-256SUMS; validate reported version.",
        executables=("yt-dlp.exe",),
        search_key="ytdlp_tool",
        settings_field="ytdlp_path",
        installation_path_attribute="executable_path",
    ),
})


def dependency_spec(key: str) -> DependencySpec:
    if not isinstance(key, str) or key not in DEPENDENCIES:
        raise OperationError("Unknown dependency.")
    return DEPENDENCIES[key]


class ManagedRecordState(StrEnum):
    ABSENT = "absent"
    UNRECORDED = "unrecorded"
    RECORDED = "recorded"
    INVALID = "invalid"


@dataclass(frozen=True)
class ArchivedDependency:
    """A retained managed copy with a readable record; not yet reverified."""

    archive_id: str
    recorded_version: str | None


@dataclass(frozen=True)
class ManagedDependencyState:
    """Local observation only; recorded metadata is not a live validation."""

    installed: bool = False
    record: ManagedRecordState = ManagedRecordState.ABSENT
    recorded_version: str | None = None
    files_complete: bool = False
    replacement_pending: bool = False
    staged_version: str | None = None
    recovery_pending: bool = False
    error: str | None = None
    removal_pending: bool = False
    archives: tuple[ArchivedDependency, ...] = ()

    @property
    def restart_required(self) -> bool:
        return self.replacement_pending or self.recovery_pending or self.removal_pending

    @property
    def blocked(self) -> bool:
        return self.restart_required or self.error is not None

    def allows(self, spec: DependencySpec, operation: ManagedOperation) -> bool:
        if self.blocked or operation not in spec.operations:
            return False
        if operation is ManagedOperation.INSTALL:
            return not self.installed
        if operation in (ManagedOperation.UPDATE_REPAIR, ManagedOperation.REMOVE):
            return self.installed
        if operation is ManagedOperation.ROLLBACK:
            return bool(self.archives)
        return False
