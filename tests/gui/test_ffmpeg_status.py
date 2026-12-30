"""Tests for dashboard dependency readiness and explicit tool checks."""

from unittest.mock import Mock

import pytest

from xenon.application.dependencies.availability import (
    FFmpegAvailability, ToolAvailabilityStatus, YtDlpAvailability,
)
from xenon.application.dependencies.ffmpeg_availability import FFmpegAvailabilityService
from xenon.application.dependencies.ytdlp_availability import YtDlpAvailabilityService
from xenon.gui.components.dependency_status import DependencyReadinessPanel
from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegInstallation
from xenon.infrastructure.dependencies.ytdlp.locator import YtDlpInstallation
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import FFmpegAvailabilityChanged, YtDlpAvailabilityChanged


@pytest.fixture
def status_panel(qt_app):
    event_bus = EventBus()
    ffmpeg = Mock(spec=FFmpegAvailabilityService)
    ffmpeg.availability = FFmpegAvailability()
    ytdlp = Mock(spec=YtDlpAvailabilityService)
    ytdlp.availability = YtDlpAvailability()
    panel = DependencyReadinessPanel(event_bus, ffmpeg, ytdlp, settings_available=True)

    yield panel, ffmpeg, ytdlp, event_bus

    panel.dispose()
    panel.close()
    panel.deleteLater()


def update_availability(service, event_bus, snapshot):
    service.availability = snapshot
    event = (FFmpegAvailabilityChanged() if isinstance(snapshot, FFmpegAvailability)
             else YtDlpAvailabilityChanged())
    event_bus.publish(event)


def ffmpeg_installation(tmp_path):
    return FFmpegInstallation(
        directory=tmp_path,
        ffmpeg_path=tmp_path / "ffmpeg.exe",
        ffprobe_path=tmp_path / "ffprobe.exe",
        source="path",
    )


def test_initial_status(status_panel):
    panel, ffmpeg, ytdlp, _ = status_panel

    assert panel._ffmpeg_row.status.text() == "Not checked"
    assert panel._ytdlp_row.status.text() == "Not checked"
    assert panel._check_button.isEnabled()
    assert panel._notice.isHidden()
    ffmpeg.refresh.assert_not_called()
    ytdlp.refresh.assert_not_called()


def test_checking_status(status_panel):
    panel, ffmpeg, ytdlp, event_bus = status_panel

    update_availability(ffmpeg, event_bus, FFmpegAvailability(status=ToolAvailabilityStatus.CHECKING))
    assert panel._ffmpeg_row.status.text() == "Checking"
    assert panel._check_button.isEnabled()

    update_availability(ytdlp, event_bus, YtDlpAvailability(status=ToolAvailabilityStatus.CHECKING))
    assert panel._ytdlp_row.status.text() == "Checking"
    assert not panel._check_button.isEnabled()


def test_available_status(status_panel, tmp_path):
    panel, ffmpeg, _, event_bus = status_panel
    update_availability(ffmpeg, event_bus, FFmpegAvailability(
        status=ToolAvailabilityStatus.AVAILABLE,
        installation=ffmpeg_installation(tmp_path),
    ))

    assert panel._ffmpeg_row.status.text() == "Ready"
    assert "Source: System PATH" in panel._ffmpeg_row.status.toolTip()
    assert str(tmp_path) in panel._ffmpeg_row.status.toolTip()
    assert panel._check_button.isEnabled()
    assert panel._notice.isHidden()


def test_ytdlp_available_status(status_panel, tmp_path):
    panel, _, ytdlp, event_bus = status_panel
    executable = tmp_path / "yt-dlp.exe"
    update_availability(ytdlp, event_bus, YtDlpAvailability(
        status=ToolAvailabilityStatus.AVAILABLE,
        installation=YtDlpInstallation(executable_path=executable, version="2026.01.01", source="managed"),
    ))

    assert panel._ytdlp_row.status.text() == "Ready"
    assert "Source: Managed installation" in panel._ytdlp_row.status.toolTip()
    assert str(executable) in panel._ytdlp_row.status.toolTip()
    assert panel._ffmpeg_row.status.text() == "Not checked"


def test_unavailable_status(status_panel):
    panel, ffmpeg, _, event_bus = status_panel
    update_availability(ffmpeg, event_bus, FFmpegAvailability(status=ToolAvailabilityStatus.UNAVAILABLE))

    assert panel._ffmpeg_row.status.text() == "Setup required"
    assert panel._ffmpeg_row.status.property("textRole") == "warning"
    assert not panel._notice.isHidden()
    assert "Tool settings" in panel._notice.text()
    assert panel._check_button.isEnabled()


def test_error_status(status_panel):
    panel, _, ytdlp, event_bus = status_panel
    update_availability(ytdlp, event_bus, YtDlpAvailability(
        status=ToolAvailabilityStatus.ERROR, error="discovery <failed>",
    ))

    assert panel._ytdlp_row.status.text() == "Check failed"
    assert "discovery &lt;failed&gt;" in panel._ytdlp_row.status.toolTip()
    assert not panel._notice.isHidden()


def test_refresh_requests_discovery(status_panel):
    panel, ffmpeg, ytdlp, _ = status_panel

    panel._check_button.click()

    ffmpeg.refresh.assert_called_once_with()
    ytdlp.refresh.assert_called_once_with()


def test_refresh_skips_checks_in_progress(status_panel):
    panel, ffmpeg, ytdlp, event_bus = status_panel
    update_availability(ffmpeg, event_bus, FFmpegAvailability(status=ToolAvailabilityStatus.CHECKING))

    panel._check_button.click()

    ffmpeg.refresh.assert_not_called()
    ytdlp.refresh.assert_called_once_with()


def test_refresh_hides_previous_installation(status_panel, tmp_path):
    panel, ffmpeg, _, event_bus = status_panel
    update_availability(ffmpeg, event_bus, FFmpegAvailability(
        status=ToolAvailabilityStatus.AVAILABLE,
        installation=ffmpeg_installation(tmp_path),
    ))
    update_availability(ffmpeg, event_bus, FFmpegAvailability(status=ToolAvailabilityStatus.CHECKING))

    assert panel._ffmpeg_row.status.text() == "Checking"
    assert str(tmp_path) not in panel._ffmpeg_row.status.toolTip()
    assert "Source:" not in panel._ffmpeg_row.status.toolTip()


def test_inconsistent_available_is_not_ready(status_panel):
    panel, ffmpeg, _, event_bus = status_panel
    update_availability(ffmpeg, event_bus, FFmpegAvailability(status=ToolAvailabilityStatus.AVAILABLE))

    assert panel._ffmpeg_row.status.text() == "Check again"
    assert "valid installation" in panel._ffmpeg_row.status.toolTip()
    assert not panel._notice.isHidden()


def test_dispose(status_panel):
    panel, ffmpeg, _, event_bus = status_panel
    panel.dispose()
    assert all(not subscription.active for subscription in panel._subscriptions)
    update_availability(ffmpeg, event_bus, FFmpegAvailability(status=ToolAvailabilityStatus.CHECKING))
    assert panel._ffmpeg_row.status.text() == "Not checked"
