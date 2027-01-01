"""Models for direct HTTP(S) file transfers."""

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class DirectDownloadRequest:
    """A transfer to a user-selected, absolute local file path."""

    url: str = field(repr=False)
    output_path: Path
    overwrite: bool = False
    resume: bool = False
    allow_insecure_http: bool = False


@dataclass(frozen=True)
class DirectTransferProgress:
    """Measured transfer state; unknown length and rate remain unknown."""

    bytes_received: int
    total_bytes: int | None
    bytes_per_second: float | None


@dataclass(frozen=True)
class DirectDownloadResult:
    """A successfully published local file, not a partial transfer."""

    output_path: Path
    output_size: int
    elapsed_time: float
