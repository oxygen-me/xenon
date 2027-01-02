"""Presentation helpers for external tool availability."""

from xenon.application.dependencies.availability import (
    FFmpegAvailability, YtDlpAvailability,
    ToolAvailabilityStatus,
)
from xenon.application.dependencies.capability_availability import FFmpegCapabilityAvailability
from xenon.shared.dependencies import ManagedDependencyState, ManagedRecordState
from xenon.gui.presentation.feedback import FeedbackTone


_STATUS_PRESENTATION = {
    ToolAvailabilityStatus.UNCHECKED: ("Not checked", FeedbackTone.NEUTRAL),
    ToolAvailabilityStatus.CHECKING: ("Checking", FeedbackTone.INFO),
    ToolAvailabilityStatus.AVAILABLE: ("Ready", FeedbackTone.SUCCESS),
    ToolAvailabilityStatus.UNAVAILABLE: ("Setup required", FeedbackTone.WARNING),
    ToolAvailabilityStatus.ERROR: ("Check failed", FeedbackTone.ERROR),
}


def format_availability_status(
    availability: FFmpegAvailability | YtDlpAvailability,
) -> str:
    return _STATUS_PRESENTATION[availability.status][0]


def availability_tone(availability: FFmpegAvailability | YtDlpAvailability) -> FeedbackTone:
    return _STATUS_PRESENTATION[availability.status][1]


def format_availability_source(source: str) -> str:
    return {
        "configured": "Configured path",
        "managed": "Managed installation",
        "path": "System PATH",
    }.get(source, source)


def format_availability_description(
    availability: FFmpegAvailability,
) -> str:
    match availability.status:
        case ToolAvailabilityStatus.UNCHECKED:
            return "FFmpeg availability has not been checked."

        case ToolAvailabilityStatus.CHECKING:
            return "Locating and validating FFmpeg and FFprobe..."

        case ToolAvailabilityStatus.AVAILABLE:
            return "FFmpeg and FFprobe are available."

        case ToolAvailabilityStatus.UNAVAILABLE:
            return "No valid FFmpeg installation was found."

        case ToolAvailabilityStatus.ERROR:
            return (
                availability.error
                or "FFmpeg discovery failed."
            )

    raise ValueError(
        f"Unknown availability status: {availability.status}"
    )


def format_managed_state(state: ManagedDependencyState) -> tuple[str, FeedbackTone]:
    """Render observations without conflating recorded and selected versions."""
    tone = FeedbackTone.NEUTRAL
    status = "not installed"
    if state.installed:
        if state.record is ManagedRecordState.INVALID:
            status = "invalid version record; repair available"
            tone = FeedbackTone.WARNING
        elif state.recorded_version:
            status = "recorded version " + state.recorded_version
        else:
            status = "installed (version not recorded)"
        if not state.files_complete:
            status += "; missing or unsafe executable files"
            tone = FeedbackTone.WARNING
    if state.replacement_pending:
        status += "; replacement pending"
        if state.staged_version:
            status += ": " + state.staged_version
        tone = FeedbackTone.WARNING
    if state.removal_pending:
        status += "; removal pending"
        tone = FeedbackTone.WARNING
    if state.recovery_pending:
        status += "; recovery pending"
        tone = FeedbackTone.WARNING
    if state.error:
        status += "; managed state unavailable: " + state.error
        tone = FeedbackTone.ERROR
    return "Managed files: " + status, tone


def format_capability_state(active: FFmpegAvailability, snapshot: FFmpegCapabilityAvailability) -> str:
    """Only describe capabilities of the currently selected installation."""
    if not isinstance(snapshot, FFmpegCapabilityAvailability):
        return "Codec capabilities: not checked"
    if snapshot.is_checking:
        return "Codec capabilities: checking…"
    if snapshot.error:
        return "Codec capability discovery: " + snapshot.error
    if not snapshot.is_available:
        return "Codec capabilities: " + (
            "not checked" if snapshot.status is ToolAvailabilityStatus.UNCHECKED else "unavailable"
        )
    if not active.is_available or active.installation != snapshot.installation:
        return "Codec capabilities: selected installation not confirmed. Check current tools."
    caps = snapshot.capabilities
    return (f"Discovered capabilities: {len(caps.encoders)} encoders · {len(caps.decoders)} decoders · "
            f"{len(caps.muxers)} muxers · {len(caps.demuxers)} demuxers")
