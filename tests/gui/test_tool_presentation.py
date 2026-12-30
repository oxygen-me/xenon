"""Tests for external tool presentation helpers."""

import pytest

from xenon.application.dependencies.availability import (
    FFmpegAvailability,
    YtDlpAvailability,
    ToolAvailabilityStatus,
)
from xenon.gui.presentation.dependency_status import (
    availability_tone,
    format_availability_description,
    format_availability_source,
    format_availability_status,
)
from xenon.gui.presentation.feedback import FeedbackTone


@pytest.mark.parametrize(
    ("status", "label", "tone"),
    [
        (ToolAvailabilityStatus.UNCHECKED, "Not checked", FeedbackTone.NEUTRAL),
        (ToolAvailabilityStatus.CHECKING, "Checking", FeedbackTone.INFO),
        (ToolAvailabilityStatus.AVAILABLE, "Ready", FeedbackTone.SUCCESS),
        (ToolAvailabilityStatus.UNAVAILABLE, "Setup required", FeedbackTone.WARNING),
        (ToolAvailabilityStatus.ERROR, "Check failed", FeedbackTone.ERROR),
    ],
)
@pytest.mark.parametrize("snapshot_type", [FFmpegAvailability, YtDlpAvailability])
def test_format_availability_status(status, label, tone, snapshot_type):
    availability = snapshot_type(
        status=status
    )

    assert format_availability_status(availability) == label
    assert availability_tone(availability) == tone


@pytest.mark.parametrize(
    ("source", "expected"),
    [("configured", "Configured path"), ("managed", "Managed installation"),
     ("path", "System PATH"), ("other", "other")],
)
def test_format_availability_source(source, expected):
    assert format_availability_source(source) == expected


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (
            ToolAvailabilityStatus.UNCHECKED,
            "FFmpeg availability has not been checked.",
        ),
        (
            ToolAvailabilityStatus.CHECKING,
            "Locating and validating FFmpeg and FFprobe...",
        ),
        (
            ToolAvailabilityStatus.AVAILABLE,
            "FFmpeg and FFprobe are available.",
        ),
        (
            ToolAvailabilityStatus.UNAVAILABLE,
            "No valid FFmpeg installation was found.",
        ),
        (
            ToolAvailabilityStatus.ERROR,
            "FFmpeg discovery failed.",
        ),
    ],
)
def test_format_availability_description(
    status,
    expected,
):
    availability = FFmpegAvailability(
        status=status
    )

    assert (
        format_availability_description(availability)
        == expected
    )


def test_custom_discovery_error():
    availability = FFmpegAvailability(
        status=ToolAvailabilityStatus.ERROR,
        error="unexpected discovery error",
    )

    assert (
        format_availability_description(availability)
        == "unexpected discovery error"
    )
