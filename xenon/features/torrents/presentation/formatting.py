"""Human-readable summaries of existing torrent snapshots."""

from xenon.features.torrents.domain.models import (
    TorrentSourceType, TorrentStatus, TorrentTransfer,
)


def format_bytes(value: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{value} B"
        value /= 1024
    raise AssertionError("Unreachable size unit.")


def requires_file_selection(transfer: TorrentTransfer) -> bool:
    return (
        transfer.status is TorrentStatus.QUEUED
        and transfer.request.source.source_type is TorrentSourceType.MAGNET
        and transfer.request.selected_file_indices is None
    )


def status_text(transfer: TorrentTransfer) -> str:
    if requires_file_selection(transfer):
        return "Choose files"
    return {
        TorrentStatus.QUEUED: "Ready to start",
        TorrentStatus.FETCHING_METADATA: "Finding files",
        TorrentStatus.CHECKING_FILES: "Checking files",
        TorrentStatus.DOWNLOADING: "Downloading",
        TorrentStatus.PAUSED: "Paused",
        TorrentStatus.COMPLETED: "Completed",
        TorrentStatus.SEEDING: "Seeding",
        TorrentStatus.CANCELLED: "Cancelled",
        TorrentStatus.FAILED: "Failed",
    }[transfer.status]


def actions_for_status(status: TorrentStatus) -> frozenset[str]:
    """Actions that apply to this status, before pending/selection guards."""
    actions = {"remove"}
    if status not in (TorrentStatus.CANCELLED, TorrentStatus.FAILED):
        actions.add("cancel")
    if status is TorrentStatus.QUEUED:
        actions.add("start")
    elif status is TorrentStatus.PAUSED:
        actions.add("resume")
    elif status in (TorrentStatus.CHECKING_FILES, TorrentStatus.DOWNLOADING,
                    TorrentStatus.COMPLETED, TorrentStatus.SEEDING):
        actions.add("pause")
    return frozenset(actions)


def selected_progress_text(transfer: TorrentTransfer) -> str:
    if transfer.metadata is None:
        return "File information not available yet."
    progress = transfer.progress
    return f"{format_bytes(progress.downloaded_bytes)} of {format_bytes(progress.total_bytes)}"


def selection_text(count: int, total: int, size: int) -> str:
    return f"{count} of {total} files selected · {format_bytes(size)}"
