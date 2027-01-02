"""Root Xenon application window."""

from collections import deque
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QCloseEvent, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QVBoxLayout,
    QWidget,
)

from xenon.shared.appearance import AppearancePreferences
from xenon.shared.errors import ValidationError, XenonError
from xenon.shared.media.handoff import (
    HandoffTarget, MediaBatchHandoff, MediaHandoff, validate_batch_handoff, validate_handoff_file,
)
from xenon.shared.media.extensions import IMAGE_EXTENSIONS
from xenon.gui.components.action_popup import ask_action
from xenon.application.launch.request import LaunchRequest, MAX_PENDING
from xenon.features.torrents.domain.models import TorrentRequest
from xenon.features.library.presentation.page import LibraryPage
from xenon.features.settings.presentation.page import SettingsPage
from xenon.features.settings.domain.models import DirectoryPreferences
from xenon.features.settings.application.service import AppearanceService, SettingsService
from xenon.features.library.application.service import LibraryService
from xenon.features.library.persistence.preferences import LibraryPreferencesStore
from xenon.features.library.domain.previews import PreviewTools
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
    native_resize_hit_test,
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
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.presentation.page import DownloadPage
from xenon.features.conversion.presentation.page import ConvertPage
from xenon.features.editing.presentation.page import EditPage
from xenon.features.editing.execution.service import EditService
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
            edit_service: EditService | None = None,
            direct_download_service: DirectDownloadService | None = None,
            library_service: LibraryService | None = None,
            library_preferences_store: LibraryPreferencesStore | None = None,
            library_preview_generator=None,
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
        self._edit_service = edit_service

        self._ytdlp_availability_service = (
            ytdlp_availability_service
        )

        self._extraction_service = extraction_service
        self._download_service = download_service
        self._direct_download_service = direct_download_service
        self._closing = False
        self.shutdown_complete = False
        self._external_launches = deque()
        self._dispatching_external_launch = False
        self._dispatching_handoff = False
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
        self._library_preferences_store = library_preferences_store
        self._library_preview_generator = library_preview_generator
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
        self._root.setFocus(Qt.FocusReason.OtherFocusReason)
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

    def _build_ui(self) -> None:
        self._root = QWidget(self)
        self._root.setObjectName("shellRoot")
        self._root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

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
        self._root_layout.setContentsMargins(0, 0, 0, 0)
        self._root_layout.setSpacing(0)

        self._root_layout.addWidget(self._title_bar)
        self._root_layout.addWidget(self._body, 1)
        self._root_layout.addWidget(self._status_bar)

        self.setCentralWidget(self._root)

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
        directories = (self._settings_service.active.directories if self._settings_service is not None
                       else DirectoryPreferences())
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

        self._inspect_page.handoff_requested.connect(
            lambda request: self._dispatch_handoff(request, self._inspect_page.set_handoff_error)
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
            default_directory=directories.export_directory,
        )

        self._convert_page.handoff_requested.connect(
            lambda request: self._dispatch_handoff(request, self._convert_page.set_handoff_error)
        )
        self.register_page(
            PageId.CONVERT,
            self._convert_page,
        )

        self._edit_page = EditPage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
            media_probe_service=self._media_probe_service,
            export_service=self._edit_service,
            capability_service=self._ffmpeg_capability_service,
            default_directory=directories.export_directory,
        )
        self._edit_page.handoff_requested.connect(
            lambda request: self._dispatch_handoff(request, self._edit_page.set_handoff_error)
        )
        self.register_page(PageId.EDIT, self._edit_page)

        self._download_page = DownloadPage(
            event_bus=self._event_bus,
            task_manager=self._task_manager,
            extraction_service=self._extraction_service,
            download_service=self._download_service,
            direct_download_service=self._direct_download_service,
            ffmpeg_availability_service=self._ffmpeg_availability_service,
            ytdlp_availability_service=self._ytdlp_availability_service,
            default_directory=directories.download_directory,
        )
        self._download_page.handoff_requested.connect(
            lambda request: self._dispatch_handoff(request, self._download_page.set_handoff_error)
        )
        self._download_page.direct_handoff_requested.connect(
            lambda request: self._dispatch_handoff(request, self._download_page.set_direct_handoff_error)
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
            self._torrent_page = TorrentPage(inspect=self._torrent_service.inspect, allow_magnets=self._allow_magnets,
                                             default_directory=directories.download_directory)
            self._torrent_page.registration_requested.connect(self._register_torrent)
            self._torrent_page.action_requested.connect(self._torrent_action)
            self._torrent_page.selection_requested.connect(self._select_torrent_files)
            self.register_page(PageId.TORRENT, self._torrent_page)
            self._refresh_torrents()
            self._torrent_timer.start()

        if self._library_service is not None:
            self._library_page = LibraryPage(
                self._library_service, self._event_bus, self._task_manager,
                preferences_store=self._library_preferences_store,
                preview_generator=self._library_preview_generator,
                preview_tools=self._library_preview_tools,
            )
            self._library_page.handoff_requested.connect(
                lambda request: self._dispatch_handoff(request, self._library_page.set_handoff_error)
            )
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
                ffmpeg_capabilities=self._ffmpeg_capability_service,
            )
            self._settings_page.appearance_changed.connect(
                self._apply_appearance
            )
            self.register_page(PageId.SETTINGS, self._settings_page)

        self.navigate(PageId.HOME)

    def _library_preview_tools(self) -> PreviewTools:
        availability = self._ffmpeg_availability_service.availability
        if not availability.is_available:
            return PreviewTools()
        installation = availability.installation
        return PreviewTools(installation.ffmpeg_path, installation.ffprobe_path)

    def _apply_appearance(self, preferences: AppearancePreferences) -> None:
        apply_styles(QApplication.instance(), preferences.theme, preferences.accent)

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

    def _dispatch_handoff(self, request: MediaHandoff | MediaBatchHandoff, report_error) -> None:
        """Route explicit media actions; never submit conversion/export work."""
        if self._closing or self._dispatching_handoff:
            return
        self._dispatching_handoff = True
        try:
            if isinstance(request, MediaBatchHandoff):
                validate_batch_handoff(request)
                if not self._ffmpeg_availability_service.availability.is_available:
                    raise ValidationError("Media processing tools are not ready. Check tools in Settings.")
                if not self._convert_page.add_batch_files(request.paths, raise_on_error=True):
                    raise ValidationError("Unable to add files to the conversion batch.")
                self.navigate(PageId.CONVERT)
                return
            if not isinstance(request, MediaHandoff) or not isinstance(request.target, HandoffTarget):
                raise ValidationError("Invalid media action.")
            if request.target not in (HandoffTarget.INSPECT, HandoffTarget.CONVERT, HandoffTarget.EDIT):
                raise ValidationError("This media action is not available yet.")

            path = request.path
            validate_handoff_file(path)
            if not self._ffmpeg_availability_service.availability.is_available:
                raise ValidationError("Media processing tools are not ready. Check tools in Settings.")

            if request.target is HandoffTarget.INSPECT:
                if self._inspect_page.is_inspecting:
                    raise ValidationError("Inspection is already active.")
                self._inspect_page.select_file(path)
                self.navigate(PageId.INSPECT)
                self._inspect_page.start_inspection()
                return

            if request.target is HandoffTarget.EDIT:
                self._handoff_to_editor(path)
                return

            if self._convert_page.is_busy or self._convert_page.is_inspecting:
                raise ValidationError("Conversion or source inspection is already active.")
            current = self._convert_page.input_path
            if current == path:
                self._convert_page.show_single_mode()
                self.navigate(PageId.CONVERT)
                return
            if current is not None and not ask_action(
                self, "Replace conversion input?",
                "A different file is already loaded in Convert. "
                "Replacing it will reset the current conversion configuration.",
                primary="Replace input", secondary="Cancel",
            ):
                return

            # A confirmation may run a nested event loop. Recheck after it.
            if self._closing:
                return
            if self._convert_page.is_busy or self._convert_page.is_inspecting:
                raise ValidationError("Conversion or source inspection is already active.")
            if self._convert_page.input_path != current:
                raise ValidationError("The conversion input changed. Try again.")
            validate_handoff_file(path)
            if not self._ffmpeg_availability_service.availability.is_available:
                raise ValidationError("Media processing tools are not ready. Check tools in Settings.")
            self._convert_page.select_file(path)
            self.navigate(PageId.CONVERT)
        except (OSError, XenonError) as error:
            report_error(str(error))
        finally:
            self._dispatching_handoff = False

    def _handoff_to_editor(self, path) -> None:
        if path.suffix.casefold() in IMAGE_EXTENSIONS:
            raise ValidationError("Still-image editing is not supported.")
        page = self._edit_page
        if page.is_handoff_busy:
            raise ValidationError("An editor inspection or export is already active.")
        # The dispatcher has already validated the path and tool availability.
        current = page.selected_path
        if current == path and page.source is not None:
            self.navigate(PageId.EDIT)
            return
        snapshot = page.handoff_snapshot
        if current is not None and current != path and not ask_action(
            self, "Replace editor input?",
            "A different file is already loaded in Edit. Replacing it will discard the current edit.",
            primary="Replace input", secondary="Cancel",
        ):
            return
        if self._closing:
            return
        if page.is_handoff_busy:
            raise ValidationError("An editor inspection or export is already active.")
        if page.handoff_snapshot != snapshot:
            raise ValidationError("The current edit changed. Try again.")
        validate_handoff_file(path)
        if not self._ffmpeg_availability_service.availability.is_available:
            raise ValidationError("Media processing tools are not ready. Check tools in Settings.")
        if not page.select_file(path):
            raise ValidationError("Unable to open the selected file in Edit.")
        self.navigate(PageId.EDIT)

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
        elif page_id in (PageId.CONVERT, PageId.EDIT):
            self._ffmpeg_capability_service.check()
        elif page_id == PageId.SETTINGS:
            self._ffmpeg_availability_service.check()
            self._ytdlp_availability_service.check()
        elif page_id == PageId.DOWNLOAD:
            self._ytdlp_availability_service.check()
            self._ffmpeg_availability_service.check()

    def _navigate_to_tasks(self) -> None:
        self.navigate(PageId.TASKS)

    def nativeEvent(self, event_type, message):
        # Native non-client hit testing keeps resizing available even where
        # the workspace fills the client area. All non-edge messages still
        # go through Qt.
        hit = native_resize_hit_test(
            self, event_type, message, margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
        )
        if hit is not None:
            return True, hit
        return super().nativeEvent(event_type, message)

    @property
    def application_updates(self):
        return self._settings_page.application_updates if self._settings_page else None

    def start_onboarding_installs(self, tools, *, reveal=True) -> None:
        if self._settings_page is None or self._closing:
            return
        if reveal:
            self.navigate(PageId.SETTINGS)
            self._settings_page.show_category("dependencies")
        self._settings_page.begin_onboarding_installs(tools)

    def show_application_updates(self) -> None:
        if self.application_updates is not None and not self._closing:
            self.navigate(PageId.SETTINGS)
            self._settings_page.show_category("updates")
            self._settings_page.scroll.ensureWidgetVisible(self.application_updates)

    @property
    def has_pending_external_launch(self) -> bool:
        return bool(self._external_launches or self._dispatching_external_launch)

    @property
    def is_closing(self) -> bool:
        return self._closing

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._closing:
            self._closing = True
            self._torrent_timer.stop()
            self._external_launch_timer.stop()
            self._external_launches.clear()
            self._edit_page.dispose()

            self._sidebar.setEnabled(False)
            self._workspace.setEnabled(False)

            self._status_bar.set_message(
                "Shutting down…", FeedbackTone.INFO
            )

            self._status_bar.set_tasks_available(False)

        previews_stopped = self._library_page is None or self._library_page.shutdown_previews()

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
                previews_stopped
                and tasks_stopped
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
