"""Compact readiness summary for the tools behind media workflows."""

from html import escape

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from xenon.application.dependencies.availability import (
    FFmpegAvailability, ToolAvailabilityStatus, YtDlpAvailability,
)
from xenon.application.dependencies.ffmpeg_availability import FFmpegAvailabilityService
from xenon.application.dependencies.ytdlp_availability import YtDlpAvailabilityService
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.presentation.dependency_status import (
    availability_tone, format_availability_description,
    format_availability_source, format_availability_status,
)
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Spacing
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import FFmpegAvailabilityChanged, YtDlpAvailabilityChanged


class _ReadinessRow(QWidget):
    def __init__(
        self, title: str, purpose: str,
        service: FFmpegAvailabilityService | YtDlpAvailabilityService, parent=None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.status = FeedbackLabel()
        title_label = workspace_label(title, "primary")
        purpose_label = workspace_label(purpose, "secondary")
        text = QVBoxLayout()
        text.setContentsMargins(0, 0, 0, 0)
        text.setSpacing(Spacing.XS)
        text.addWidget(title_label)
        text.addWidget(purpose_label)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.MD)
        layout.addLayout(text, 1)
        layout.addWidget(self.status)

    def refresh(self) -> None:
        availability: FFmpegAvailability | YtDlpAvailability = self.service.availability
        if availability.status == ToolAvailabilityStatus.AVAILABLE and not availability.is_available:
            self.status.set_feedback("Check again", FeedbackTone.WARNING)
        else:
            self.status.set_feedback(
                format_availability_status(availability),
                availability_tone(availability),
            )

        # Technical diagnostics stay available on demand, not in the primary
        # dashboard. Settings continues to show the actual dependency paths.
        if isinstance(availability, FFmpegAvailability):
            detail = format_availability_description(availability)
            path = availability.installation.directory if availability.installation else None
        else:
            detail = availability.error or {
                ToolAvailabilityStatus.UNCHECKED: "yt-dlp has not been checked.",
                ToolAvailabilityStatus.CHECKING: "Checking yt-dlp.",
                ToolAvailabilityStatus.AVAILABLE: "yt-dlp is available.",
                ToolAvailabilityStatus.UNAVAILABLE: "No valid yt-dlp installation was found.",
                ToolAvailabilityStatus.ERROR: "yt-dlp discovery failed.",
            }[availability.status]
            path = availability.installation.executable_path if availability.installation else None
        if availability.status == ToolAvailabilityStatus.AVAILABLE and not availability.is_available:
            detail = "The check did not return a valid installation. Check again."
        lines = [detail]
        if availability.is_available and availability.installation is not None:
            lines.extend((
                "Source: " + format_availability_source(availability.installation.source),
                str(path),
            ))
        tooltip = "<qt>" + "<br>".join(escape(line) for line in lines) + "</qt>"
        self.setToolTip(tooltip)
        self.status.setToolTip(tooltip)


class DependencyReadinessPanel(WorkspaceSection):
    """Show cached tool readiness and explicit setup/check actions."""

    settings_requested = Signal()

    def __init__(
        self,
        event_bus: EventBus,
        ffmpeg_service: FFmpegAvailabilityService,
        ytdlp_service: YtDlpAvailabilityService | None = None,
        *,
        settings_available: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("Tool readiness", parent, framed=True)
        self._settings_available = settings_available
        self._disposed = False
        self._ffmpeg_row = _ReadinessRow(
            "Media processing", "Inspect and convert video or audio files.", ffmpeg_service,
        )
        self._rows = [self._ffmpeg_row]
        if ytdlp_service is not None:
            self._ytdlp_row = _ReadinessRow(
                "Link downloads", "Read media information from supported links.", ytdlp_service,
            )
            self._rows.append(self._ytdlp_row)

        self._check_button = QPushButton("Check tools")
        self._check_button.clicked.connect(self._request_check)
        self.header.addWidget(self._check_button)
        self._settings_button = QPushButton("Tool settings")
        self._settings_button.clicked.connect(lambda: self.settings_requested.emit())
        self.header.addWidget(self._settings_button)
        self._settings_button.setVisible(settings_available)

        for row in self._rows:
            self.body.addWidget(row)
        self._notice = FeedbackLabel()
        self._notice.setWordWrap(True)
        self.body.addWidget(self._notice)

        self._subscriptions = [
            event_bus.subscribe(FFmpegAvailabilityChanged, self._availability_changed),
        ]
        if ytdlp_service is not None:
            self._subscriptions.append(
                event_bus.subscribe(YtDlpAvailabilityChanged, self._availability_changed)
            )
        self.refresh()

    def _request_check(self) -> None:
        if self._disposed or not self.isEnabled():
            return
        for row in self._rows:
            if not row.service.availability.is_checking:
                row.service.refresh()

    def refresh(self) -> None:
        if self._disposed:
            return
        for row in self._rows:
            row.refresh()
        snapshots = [row.service.availability for row in self._rows]
        self._check_button.setEnabled(any(not item.is_checking for item in snapshots))
        needs_attention = any(
            item.status in (ToolAvailabilityStatus.UNAVAILABLE, ToolAvailabilityStatus.ERROR)
            or (item.status == ToolAvailabilityStatus.AVAILABLE and not item.is_available)
            for item in snapshots
        )
        if needs_attention:
            text = (
                "Open Tool settings to configure or install the required tools."
                if self._settings_available else "Check the missing tools before using affected features."
            )
            self._notice.set_feedback(text, FeedbackTone.WARNING)
        self._notice.setVisible(needs_attention)

    def _availability_changed(self, event) -> None:
        self.refresh()

    def dispose(self) -> None:
        self._disposed = True
        for subscription in self._subscriptions:
            subscription.cancel()
