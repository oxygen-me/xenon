"""Presentation helpers for external tool availability."""

from xenon.application.dependencies.availability import (
    FFmpegAvailability, YtDlpAvailability,
    ToolAvailabilityStatus,
)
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
