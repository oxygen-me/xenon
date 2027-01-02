"""Headless command input and result records, independent of the Qt runtime."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ConversionCommand:
    paths: tuple[str, ...]
    output: str | None = None
    output_directory: str | None = None
    extension: str | None = None
    video: str = "auto"
    audio: str = "auto"
    subtitles: str = "auto"
    preserve_metadata: bool = True
    overwrite: bool = False
    yes: bool = False


@dataclass(frozen=True)
class ConversionOutcome:
    input_path: str
    output_path: str
    status: str
    output_size: int | None = None
    elapsed_time: float | None = None
    error: str | None = None


@dataclass(frozen=True)
class ConversionReport:
    results: tuple[ConversionOutcome, ...]
    interrupted: bool = False

    @property
    def cancelled(self) -> bool:
        return self.interrupted or any(item.status == "cancelled" for item in self.results)

    @property
    def failed(self) -> bool:
        return any(item.status != "completed" for item in self.results)


@dataclass(frozen=True)
class DownloadCommand:
    urls: tuple[str, ...] = field(default=(), repr=False)
    urls_file: str | None = None
    output: str | None = None
    output_directory: str | None = None
    allow_http: bool = False
    resume: bool = False
    overwrite: bool = False
    yes: bool = False


@dataclass(frozen=True)
class DownloadOutcome:
    index: int
    output_path: str
    status: str
    output_size: int | None = None
    elapsed_time: float | None = None
    error: str | None = None
    retained: bool | None = False


@dataclass(frozen=True)
class DownloadReport:
    results: tuple[DownloadOutcome, ...]
    interrupted: bool = False

    @property
    def cancelled(self) -> bool:
        return self.interrupted or any(item.status == "cancelled" for item in self.results)

    @property
    def failed(self) -> bool:
        return any(item.status != "completed" for item in self.results)
