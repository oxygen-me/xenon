"""Root Xenon application window."""

from collections import deque
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QCloseEvent, QMouseEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)

from xenon.shared.appearance import Theme
from xenon.shared.errors import XenonError
from xenon.application.launch.request import LaunchRequest, MAX_PENDING
from xenon.features.torrents.domain.models import TorrentRequest
from xenon.features.library.presentation.page import LibraryPage
from xenon.features.settings.presentation.page import SettingsPage
from xenon.features.settings.application.service import AppearanceService, SettingsService
from xenon.features.library.application.service import LibraryService
from xenon.features.torrents.presentation.page import TorrentPage
from xenon.features.torrents.application.service import TorrentService
from xenon.shared.events.bus import EventBus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.gui.shell.sidebar import Sidebar
from xenon.gui.shell.status_bar import StatusBar
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.shell.title_bar import TitleBar
from xenon.gui.components.workspace import Workspace
from xenon.gui.shell.navigation import PageId
from xenon.gui.dashboard.page import HomePage
from xenon.features.inspection.presentation.page import InspectPage
from xenon.features.tasks.presentation.page import TasksPage
from xenon.gui.platform.windows import (
    enable_native_window_styles,
    get_resize_edges,
    start_window_resize,
)
from xenon.gui.theme.tokens import Dimensions
from xenon.gui.theme.stylesheet import apply_styles
from xenon.metadata import APPLICATION_NAME
from xenon.application.services.media_probe import MediaProbeService
from xenon.application.dependencies.ffmpeg_availability import (
    FFmpegAvailabilityService,
)
from xenon.application.dependencies.ffmpeg_capabilities import (
    FFmpegCapabilityService,
)

from xenon.application.dependencies.ytdlp_availability import (
    YtDlpAvailabilityService,
)

from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.presentation.page import DownloadPage
from xenon.features.conversion.presentation.page import ConvertPage
from xenon.features.conversion.execution.service import ConversionService


class Shell(QMainWindow):
    """Persistent application window and navigation host."""

    def __init__(
            self,
            event_bus: EventBus,
            task_manager: TaskManager,
            media_probe_service: MediaProbeService,
            ffmpeg_availability_service: FFmpegAvailabilityService,
            ffmpeg_capability_service: FFmpegCapabilityService,
            conversion_service: ConversionService,
            ytdlp_availability_service: YtDlpAvailabilityService,
            extraction_service: RemoteExtractionService,
            download_service: DownloadService,
            torrent_service: TorrentService | None = None,
            *, allow_magnets: bool = False,
            library_service: LibraryService | None = None,
            settings_service: SettingsService | None = None,
            appearance_service: AppearanceService | None = None,
            tools_root: Path | None = None,
            dependency_recovery: tuple[str, ...] = (),
            update_root: Path | None = None,
            request_update_install=None,
            request_restart=None,
    ) -> None:
        super().__init__()

        self._event_bus = event_bus
        self._task_manager = task_manager
        self._media_probe_service = media_probe_service

        self._ffmpeg_availability_service = (
            ffmpeg_availability_service
        )

        self._ffmpeg_capability_service = (
            ffmpeg_capability_service
        )

        self._conversion_service = conversion_service

        self._ytdlp_availability_service = (
            ytdlp_availability_service
        )

        self._extraction_service = extraction_service
        self._download_service = download_service
        self._closing = False
        self.shutdown_complete = False
        self._external_launches = deque()
        self._dispatching_external_launch = False
        self._external_launch_timer = QTimer(self)
        self._external_launch_timer.setInterval(100)
        self._external_launch_timer.timeout.connect(self._dispatch_external_launch)
        self._update_root = update_root
        self._request_update_install = request_update_install
        self._request_restart = request_restart
        self._tools_root = tools_root
        self._dependency_recovery = dependency_recovery
        self._settings_service = settings_service
        self._appearance_service = appearance_service
        self._settings_page = None
        self._library_service = library_service
        self._library_page = None
        self._torrent_service = torrent_service
        self._allow_magnets = allow_magnets
        self._torrent_page = None
        self._torrent_timer = QTimer(self)
        self._torrent_timer.setInterval(500)
        self._torrent_timer.timeout.connect(self._poll_torrents)

        self._shutdown_timer = QTimer(self)
        self._shutdown_timer.setInterval(100)
        self._shutdown_timer.timeout.connect(self.close)

        self._configure_window()
        self._build_ui()
        self._connect_signals()
        self._register_pages()
    def _configure_window(self) -> None:
        self.setWindowTitle(APPLICATION_NAME)

        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinimizeButtonHint
            | Qt.WindowType.WindowMaximizeButtonHint
            | Qt.WindowType.WindowCloseButtonHint
        )

        self.resize(
            Dimensions.WINDOW_WIDTH,
            Dimensions.WINDOW_HEIGHT,
        )

        self.setMinimumSize(
            Dimensions.WINDOW_MIN_WIDTH,
            Dimensions.WINDOW_MIN_HEIGHT,
        )

        self.setMouseTracking(True)

    def _build_ui(self) -> None:
        self._root = QWidget(self)
        self._root.setObjectName("shellRoot")
        self._root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._root.setMouseTracking(True)
        self._root.installEventFilter(self)

        self._title_bar = TitleBar(self)

        self._sidebar = Sidebar()
        self._workspace = Workspace()

        self._status_bar = StatusBar(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
        )

        self._status_bar.set_tasks_available(False)

        self._body = QWidget(self._root)

        body_layout = QHBoxLayout(self._body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        body_layout.addWidget(self._sidebar)
        body_layout.addWidget(self._workspace, 1)

        self._root_layout = QVBoxLayout(self._root)
        self._root_layout.setSpacing(0)

        self._root_layout.addWidget(self._title_bar)
        self._root_layout.addWidget(self._body, 1)
        self._root_layout.addWidget(self._status_bar)

        self.setCentralWidget(self._root)

        for widget in (
                self._title_bar,
                self._body,
                self._status_bar,
        ):
            widget.setCursor(Qt.CursorShape.ArrowCursor)

        self._update_window_margins()

    def _connect_signals(self) -> None:
        self._sidebar.page_requested.connect(
            self.navigate
        )

        self._workspace.page_changed.connect(
            self._sidebar.set_current_page
        )

        self._status_bar.tasks_requested.connect(
            self._navigate_to_tasks
        )

    def _register_pages(self) -> None:
        self._home_page = HomePage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
            ffmpeg_availability_service=(
                self._ffmpeg_availability_service
            ),
            ytdlp_availability_service=self._ytdlp_availability_service,
            torrent_available=self._torrent_service is not None,
            settings_available=self._settings_service is not None,
        )

        self._home_page.page_requested.connect(
            self.navigate
        )

        self.register_page(
            PageId.HOME,
            self._home_page,
        )

        self._inspect_page = InspectPage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
            media_probe_service=self._media_probe_service,
        )

        self.register_page(
            PageId.INSPECT,
            self._inspect_page,
        )

        self._convert_page = ConvertPage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
            capability_service=(
                self._ffmpeg_capability_service
            ),
            conversion_service=self._conversion_service,
            media_probe_service=self._media_probe_service,
        )

        self.register_page(
            PageId.CONVERT,
            self._convert_page,
        )

        self._download_page = DownloadPage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
            extraction_service=self._extraction_service,
            download_service=self._download_service,
            ffmpeg_availability_service=self._ffmpeg_availability_service,
            ytdlp_availability_service=self._ytdlp_availability_service,
        )
        self.register_page(PageId.DOWNLOAD, self._download_page)

        self._tasks_page = TasksPage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
        )

        self.register_page(
            PageId.TASKS,
            self._tasks_page,
        )

        if self._torrent_service is not None:
            self._torrent_page = TorrentPage(inspect=self._torrent_service.inspect, allow_magnets=self._allow_magnets)
            self._torrent_page.registration_requested.connect(self._register_torrent)
            self._torrent_page.action_requested.connect(self._torrent_action)
            self._torrent_page.selection_requested.connect(self._select_torrent_files)
            self.register_page(PageId.TORRENT, self._torrent_page)
            self._refresh_torrents()
            self._torrent_timer.start()

        if self._library_service is not None:
            self._library_page = LibraryPage(self._library_service, self._event_bus, self._task_manager)
            self._library_page.inspect_requested.connect(self._inspect_library_file)
            self._library_page.convert_requested.connect(self._convert_library_file)
            self.register_page(PageId.LIBRARY, self._library_page)

        if self._settings_service is not None:
            self._settings_page = SettingsPage(
                self._settings_service, self._event_bus,
                self._ffmpeg_availability_service, self._ytdlp_availability_service,
                task_manager=self._task_manager, tools_root=self._tools_root,
                dependency_recovery=self._dependency_recovery,
                update_root=self._update_root,
                request_update_install=self._request_update_install,
                request_restart=self._request_restart,
                appearance_service=self._appearance_service,
            )
            self._settings_page.theme_changed.connect(
                self._apply_theme
            )
            self.register_page(PageId.SETTINGS, self._settings_page)

        self.navigate(PageId.HOME)

    def _apply_theme(self, theme: Theme) -> None:
        apply_styles(QApplication.instance(), theme)

    def accept_external_launch(self, request: LaunchRequest) -> bool:
        """Queue a validated secondary launch without opening a nested dialog."""
        if (
                self._closing or not isinstance(request, LaunchRequest)
                or len(self._external_launches) >= MAX_PENDING
                or (request.source is not None and self._torrent_page is None)
                or (isinstance(request.source, str) and not self._allow_magnets)
        ):
            return False
        self._external_launches.append(request)
        if not self._external_launch_timer.isActive():
            self._external_launch_timer.start()
        return True

    def _dispatch_external_launch(self) -> None:
        if self._closing or not self._external_launches:
            self._external_launch_timer.stop()
            return
        if self._dispatching_external_launch or QApplication.activeModalWidget() is not None:
            return
        request = self._external_launches[0]
        if request.source is not None and (
                self._torrent_page is None or not self._torrent_page.can_import
        ):
            return

        self._external_launches.popleft()
        self._dispatching_external_launch = True
        try:
            if self.isMinimized():
                self.showNormal()
            else:
                self.show()
            self.raise_()
            self.activateWindow()
            if request.source is not None:
                self.navigate(PageId.TORRENT)
                self._torrent_page.open_import(request.source)
        finally:
            self._dispatching_external_launch = False
            if not self._external_launches:
                self._external_launch_timer.stop()

    def _inspect_library_file(self, path: Path) -> None:
        if self._closing or self._library_page is None:
            return
        if self._inspect_page.is_inspecting:
            self._library_page.set_operation_error("Inspection is already active.")
            return
        self._inspect_page.select_file(path)
        self.navigate(PageId.INSPECT)
        self._inspect_page.start_inspection()

    def _convert_library_file(self, path: Path) -> None:
        if self._closing or self._library_page is None:
            return
        if self._convert_page.is_busy or self._convert_page.is_inspecting:
            self._library_page.set_operation_error("Conversion or source inspection is already active.")
            return
        try:
            self._convert_page.select_file(path)
        except (OSError, XenonError) as error:
            self._library_page.set_operation_error(str(error))
            return
        self.navigate(PageId.CONVERT)

    def _refresh_torrents(self) -> None:
        if self._torrent_page is not None:
            self._torrent_page.set_pending_actions(self._torrent_service.pending_ids())
            self._torrent_page.set_transfers(self._torrent_service.snapshots())

    def _poll_torrents(self) -> None:
        if self._closing or self._torrent_page is None:
            return
        try:
            self._torrent_service.poll()
        except XenonError as error:
            self._torrent_page.set_operation_error(str(error))
        finally:
            self._refresh_torrents()

    def _register_torrent(self, request: TorrentRequest) -> None:
        if self._closing or self._torrent_page is None:
            return
        self._torrent_page.set_operation_error("")
        try:
            self._torrent_service.register(request)
        except XenonError as error:
            self._torrent_page.set_operation_error(str(error))
        finally:
            self._refresh_torrents()

    def _select_torrent_files(self, transfer_id: str, indices: tuple[int, ...]) -> None:
        if self._closing or self._torrent_page is None:
            return
        self._torrent_page.set_operation_error("")
        try:
            self._torrent_service.select_files(transfer_id, indices)
        except XenonError as error:
            self._torrent_page.set_operation_error(str(error))
        finally:
            self._refresh_torrents()

    def _torrent_action(self, action: str, transfer_id: str) -> None:
        if self._closing or self._torrent_page is None:
            return
        self._torrent_page.set_operation_error("")
        try:
            self._torrent_service.action(action, transfer_id)
        except XenonError as error:
            self._torrent_page.set_operation_error(str(error))
        finally:
            self._refresh_torrents()

    def register_page(
        self,
        page_id: PageId,
        widget: QWidget,
    ) -> None:
        self._workspace.register_page(page_id, widget)

        self._sidebar.set_page_available(
            page_id,
            True,
        )

        if page_id == PageId.TASKS:
            self._status_bar.set_tasks_available(True)

    def navigate(self, page_id: PageId) -> None:
        if self._closing:
            return

        if not self._workspace.has_page(page_id):
            return

        self._workspace.navigate(page_id)

        if page_id == PageId.LIBRARY and self._library_page is not None:
            self._library_page.reload()
        elif page_id == PageId.CONVERT:
            self._ffmpeg_capability_service.check()
        elif page_id == PageId.SETTINGS:
            self._ffmpeg_availability_service.check()
            self._ytdlp_availability_service.check()
        elif page_id == PageId.DOWNLOAD:
            self._ytdlp_availability_service.check()
            self._ffmpeg_availability_service.check()

    def _navigate_to_tasks(self) -> None:
        self.navigate(PageId.TASKS)

    def _update_window_margins(self) -> None:
        margin = (
            0
            if self.isMaximized() or self.isFullScreen()
            else Dimensions.WINDOW_RESIZE_MARGIN
        )

        self._root_layout.setContentsMargins(
            margin,
            margin,
            margin,
            margin,
        )

    def _resize_edges_at(
        self,
        event: QMouseEvent,
    ) -> Qt.Edge:
        if self.isMaximized() or self.isFullScreen():
            return Qt.Edge(0)

        position = self.mapFromGlobal(
            event.globalPosition().toPoint()
        )

        return get_resize_edges(
            position=position,
            width=self.width(),
            height=self.height(),
            margin=Dimensions.WINDOW_RESIZE_MARGIN,
        )

    def mousePressEvent(
        self,
        event: QMouseEvent,
    ) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            edges = self._resize_edges_at(event)

            if edges and start_window_resize(self, edges):
                event.accept()
                return

        super().mousePressEvent(event)

    def _update_resize_cursor(
            self,
            event: QMouseEvent,
    ) -> None:
        edges = self._resize_edges_at(event)

        top_left = Qt.Edge.TopEdge | Qt.Edge.LeftEdge
        bottom_right = Qt.Edge.BottomEdge | Qt.Edge.RightEdge

        top_right = Qt.Edge.TopEdge | Qt.Edge.RightEdge
        bottom_left = Qt.Edge.BottomEdge | Qt.Edge.LeftEdge

        if edges in (top_left, bottom_right):
            cursor = Qt.CursorShape.SizeFDiagCursor

        elif edges in (top_right, bottom_left):
            cursor = Qt.CursorShape.SizeBDiagCursor

        elif edges in (
                Qt.Edge.LeftEdge,
                Qt.Edge.RightEdge,
        ):
            cursor = Qt.CursorShape.SizeHorCursor

        elif edges in (
                Qt.Edge.TopEdge,
                Qt.Edge.BottomEdge,
        ):
            cursor = Qt.CursorShape.SizeVerCursor

        else:
            self._root.unsetCursor()
            return

        self._root.setCursor(cursor)

    def eventFilter(
            self,
            watched: QObject,
            event: QEvent,
    ) -> bool:
        if watched is getattr(self, "_root", None):
            if event.type() == QEvent.Type.MouseMove:
                self._update_resize_cursor(event)

            elif event.type() == QEvent.Type.Leave:
                self._root.unsetCursor()

        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:
        if hasattr(self, "_root_layout"):
            self._update_window_margins()

        super().resizeEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)

        # Native snap/drag restore can deliver the resize before the
        # window state changes. Recalculate even if no further resize occurs.
        if (
            event.type() == QEvent.Type.WindowStateChange
            and hasattr(self, "_root_layout")
        ):
            self._update_window_margins()
            self._root.unsetCursor()

    @property
    def is_closing(self) -> bool:
        return self._closing

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._closing:
            self._closing = True
            self._torrent_timer.stop()
            self._external_launch_timer.stop()
            self._external_launches.clear()

            self._sidebar.setEnabled(False)
            self._workspace.setEnabled(False)

            self._status_bar.set_message(
                "Shutting down…", FeedbackTone.INFO
            )

            self._status_bar.set_tasks_available(False)

        tasks_stopped = self._task_manager.shutdown(
            timeout=0
        )

        ffmpeg_discovery_stopped = (
            self._ffmpeg_availability_service.shutdown(
                timeout=0
            )
        )

        capabilities_stopped = (
            self._ffmpeg_capability_service.shutdown(
                timeout=0
            )
        )

        ytdlp_discovery_stopped = (
            self._ytdlp_availability_service.shutdown(
                timeout=0
            )
        )

        if not (
                tasks_stopped
                and ffmpeg_discovery_stopped
                and capabilities_stopped
                and ytdlp_discovery_stopped
        ):
            event.ignore()

            if not self._shutdown_timer.isActive():
                self._shutdown_timer.start()

            return

        if self._torrent_service is not None:
            try:
                if self._torrent_service.close() is False:
                    event.ignore()
                    self._shutdown_timer.start()
                    return
            except XenonError as error:
                self._status_bar.set_message(
                    f"Shutdown blocked: {error}", FeedbackTone.ERROR
                )
                event.ignore()
                self._shutdown_timer.start()
                return
            self._torrent_page.dispose()

        self._shutdown_timer.stop()

        if self._library_page is not None:
            self._library_page.dispose()
        if self._settings_page is not None:
            self._settings_page.dispose()
        self._inspect_page.dispose()
        self._convert_page.dispose()
        self._download_page.dispose()
        self._tasks_page.dispose()
        self._home_page.dispose()

        self._status_bar.dispose()

        super().closeEvent(event)
        self.shutdown_complete = event.isAccepted()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)

        enable_native_window_styles(self)
