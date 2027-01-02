"""Non-interactive branded startup surface, driven by completed startup stages."""

from enum import IntEnum
import logging
from pathlib import Path
from time import perf_counter

from PySide6.QtCore import QEventLoop, QRectF, Qt
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

from xenon.gui.icons import ASSET_DIRECTORY
from xenon.gui.theme.tokens import DARK_COLORS, Typography
from xenon.metadata import APPLICATION_NAME, VERSION


class StartupStage(IntEnum):
    RECOVER_DEPENDENCIES = 0
    LOAD_PREFERENCES = 1
    INITIALIZE_MEDIA = 2
    OPEN_LIBRARY = 3
    PREPARE_WORKFLOWS = 4
    RESTORE_TRANSFERS = 5
    BUILD_WORKSPACE = 6
    START_LAUNCH_SERVER = 7


_STAGE_TEXT = {
    StartupStage.RECOVER_DEPENDENCIES: "Checking managed dependencies…",
    StartupStage.LOAD_PREFERENCES: "Loading preferences…",
    StartupStage.INITIALIZE_MEDIA: "Initializing media tools…",
    StartupStage.OPEN_LIBRARY: "Opening media library…",
    StartupStage.PREPARE_WORKFLOWS: "Preparing media workflows…",
    StartupStage.RESTORE_TRANSFERS: "Restoring transfers…",
    StartupStage.BUILD_WORKSPACE: "Building workspace…",
    StartupStage.START_LAUNCH_SERVER: "Starting local launch service…",
}

SPLASH_WIDTH = 480
SPLASH_HEIGHT = 270
_MARGIN = 28


def splash_artwork_path() -> Path:
    """Resolve the identical PNG in the frozen bundle or source checkout."""
    packaged = ASSET_DIRECTORY / "splash.png"
    if packaged.is_file():
        return packaged
    return ASSET_DIRECTORY.parent.parent / "packaging" / "windows" / "artwork" / "splash.png"


def _cover_rect(width: int, height: int) -> QRectF:
    """Crop the artwork centrally; never stretch its geometry."""
    target_aspect = SPLASH_WIDTH / SPLASH_HEIGHT
    if width / height > target_aspect:
        cropped_width = height * target_aspect
        return QRectF((width - cropped_width) / 2, 0, cropped_width, height)
    cropped_height = width / target_aspect
    return QRectF(0, (height - cropped_height) / 2, width, cropped_height)


class StartupSplash(QWidget):
    """Dark branded artwork with live status, not a timer or startup worker."""

    def __init__(self):
        super().__init__(
            None,
            Qt.WindowType.SplashScreen | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowDoesNotAcceptFocus,
        )
        self.setObjectName("startupSplash")
        self.setWindowTitle(f"{APPLICATION_NAME} startup")
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setFixedSize(SPLASH_WIDTH, SPLASH_HEIGHT)
        self._artwork = QPixmap(str(splash_artwork_path()))
        self._wordmark = QSvgRenderer(str(ASSET_DIRECTORY / "xenon-wordmark.svg"), self)
        self._stage = StartupStage.RECOVER_DEPENDENCIES
        self._visible_since = None
        self._visible_seconds = 0.0
        self._finished = False
        self.setAccessibleName(f"{APPLICATION_NAME} startup")

    @property
    def status(self) -> str:
        return _STAGE_TEXT[self._stage]

    @property
    def completed_stages(self) -> int:
        return self._stage.value

    @property
    def stage_count(self) -> int:
        return len(StartupStage)

    def _center(self):
        screen = QApplication.screenAt(QCursor.pos()) or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - self.width() // 2,
                      area.center().y() - self.height() // 2)

    def show_stage(self, stage: StartupStage):
        if self._finished:
            return
        self._stage = stage
        self.setAccessibleDescription(self.status)
        if not self.isVisible():
            self._center()
            self._visible_since = perf_counter()
            self.show()
        # Paint each real checkpoint before the next synchronous initialization
        # group. Do not admit input or socket activity during composition.
        self.repaint()
        QApplication.processEvents(
            QEventLoop.ProcessEventsFlag.ExcludeUserInputEvents
            | QEventLoop.ProcessEventsFlag.ExcludeSocketNotifiers
        )

    def pause(self):
        """Remove the splash before an interactive startup prompt."""
        if self._visible_since is not None:
            self._visible_seconds += perf_counter() - self._visible_since
            self._visible_since = None
        self.hide()

    def finish(self):
        if self._finished:
            return
        self._finished = True
        self.pause()
        logging.getLogger(__name__).debug(
            "Splash visible for %.3f seconds during startup", self._visible_seconds,
        )
        self.deleteLater()

    @staticmethod
    def _font(size: int, *, bold: bool = False) -> QFont:
        font = QFont(Typography.FAMILY)
        font.setPixelSize(size)
        font.setBold(bold)
        return font

    def paintEvent(self, event):
        painter = QPainter(self)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.fillRect(self.rect(), QColor(DARK_COLORS.BACKGROUND))
            if not self._artwork.isNull():
                painter.drawPixmap(
                    QRectF(self.rect()), self._artwork,
                    _cover_rect(self._artwork.width(), self._artwork.height()),
                )
            # The SVG, version, and status remain runtime layers at native DPI.
            if self._wordmark.isValid():
                self._wordmark.render(painter, QRectF(_MARGIN, 30, 156, 84))
            else:
                painter.setFont(self._font(38, bold=True))
                painter.setPen(QColor(DARK_COLORS.TEXT_PRIMARY))
                painter.drawText(QRectF(_MARGIN, 30, 240, 84),
                                 Qt.AlignmentFlag.AlignVCenter, APPLICATION_NAME)
            painter.setFont(self._font(12))
            painter.setPen(QColor(DARK_COLORS.TEXT_MUTED))
            painter.drawText(QRectF(_MARGIN, 124, 240, 18),
                             Qt.AlignmentFlag.AlignVCenter, f"Version {VERSION}")
            painter.setFont(self._font(12))
            painter.setPen(QColor(DARK_COLORS.TEXT_SECONDARY))
            painter.drawText(QRectF(_MARGIN, 226, SPLASH_WIDTH - 2 * _MARGIN, 18),
                             Qt.AlignmentFlag.AlignVCenter, self.status)
            track = QRectF(_MARGIN, 250, SPLASH_WIDTH - 2 * _MARGIN, 3)
            painter.fillRect(track, QColor(DARK_COLORS.BORDER))
            # This is completed groups of startup operations, not an ETA.
            if self.completed_stages:
                fill = QRectF(track.x(), track.y(),
                              track.width() * self.completed_stages / self.stage_count,
                              track.height())
                painter.fillRect(fill, QColor(DARK_COLORS.ACCENT))
        finally:
            painter.end()
