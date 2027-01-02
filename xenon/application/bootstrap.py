"""Xenon application composition and lifecycle."""

import logging

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication, QMessageBox

from xenon.application.paths import legacy_user_data_directory, user_data_directory
from xenon.application.startup.profile import MigrationDeclined, acquire_profile
from xenon.application.startup.migration_prompt import prompt_profile_migration
from xenon.application.startup.onboarding import prompt_onboarding
from xenon.application.startup.notifications import (
    StartupNotifications, show_startup_error, show_startup_warning,
)
from xenon.shared.errors import ConfigurationError, OperationError, ValidationError
from xenon.application.launch.request import parse_launch_arguments
from xenon.application.launch.restart import launch_restart
from xenon.application.launch.local_server import LocalLaunchServer, forward_launch
from xenon.features.updates.application.service import StagedUpdate, launch_update
from xenon.features.settings.persistence.store import AppearanceStore, SettingsStore
from xenon.features.settings.application.service import AppearanceService, SettingsService
from xenon.features.library.persistence.store import LibraryStore
from xenon.features.library.persistence.preferences import LibraryPreferencesStore
from xenon.features.library.persistence.preview_cache import PreviewCache
from xenon.features.library.adapters.preview_generator import PreviewGenerator
from xenon.features.library.application.service import LibraryService
from xenon.features.torrents.adapters.libtorrent.engine import TorrentEngine
from xenon.features.torrents.persistence.store import TorrentStore
from xenon.features.torrents.application.lifecycle import TorrentPersistenceService
from xenon.features.torrents.application.service import TorrentService
from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.adapters.http.transport import DirectHttpTransport
from xenon.features.downloads.execution.direct_engine import DirectDownloadEngine
from xenon.features.downloads.execution.direct_resume import DirectResumeStore
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.execution.engine import DownloadEngine
from xenon.features.downloads.adapters.ytdlp.engine import YtDlpEngine
from xenon.shared.events.bus import EventBus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine
from xenon.features.conversion.execution.engine import FFmpegEngine
from xenon.features.conversion.execution.service import ConversionService
from xenon.features.editing.execution.engine import EditEngine
from xenon.features.editing.execution.service import EditService
from xenon.gui.shell.window import Shell
from xenon.gui.icons import application_icon
from xenon.gui.components.startup_splash import StartupSplash, StartupStage
from xenon.gui.theme.stylesheet import apply_styles
from xenon.metadata import (
    APPLICATION_NAME,
    EXECUTABLE_NAME,
    ORGANIZATION_NAME,
    VERSION,
)
from xenon.application.services.media_probe import MediaProbeService
from xenon.application.dependencies.ffmpeg_availability import (
    FFmpegAvailabilityService,
)
from xenon.application.dependencies.ffmpeg_capabilities import (
    FFmpegCapabilityService,
)
from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegLocator
from xenon.infrastructure.dependencies.installer import recover_updates

from xenon.application.dependencies.ytdlp_availability import (
    YtDlpAvailabilityService,
)
from xenon.infrastructure.dependencies.ytdlp.locator import YtDlpLocator


class XenonApplication:
    def __init__(self, argv: list[str]) -> None:
        # Association input is data, never Qt command-line configuration.
        self.qt_app = QApplication(argv[:1] or [EXECUTABLE_NAME])
        self._configure_metadata()
        self._startup_error = None
        self._startup_cancelled = False
        self._forward_only = False
        self._splash: StartupSplash | None = None
        apply_styles(self.qt_app)
        try:
            self._launch_request = parse_launch_arguments(argv[1:])
        except ValidationError as error:
            self._startup_error = str(error)
            return

        self.data_directory = user_data_directory()

        # Discover and migrate the profile before opening any stateful services.
        try:
            self._data_lock = acquire_profile(
                legacy_user_data_directory(), self.data_directory,
                perform_migration=prompt_profile_migration,
            )
        except MigrationDeclined:
            self._startup_cancelled = True
            return
        except ConfigurationError as error:
            self._startup_error = str(error)
            return
        if self._data_lock.forward_only:
            self._forward_only = True
            return
        # Only the primary instance displays startup artwork. Migration consent
        # comes before this point and has its own progress/error surface.
        try:
            self._splash = StartupSplash()
            self._initialize_primary()
        except BaseException:
            self._dismiss_splash()
            raise

    def _show_startup_stage(self, stage: StartupStage) -> None:
        if self._splash is not None:
            self._splash.show_stage(stage)

    def _pause_splash(self) -> None:
        if self._splash is not None:
            self._splash.pause()

    def _dismiss_splash(self) -> None:
        splash, self._splash = self._splash, None
        if splash is not None:
            splash.finish()

    def _initialize_primary(self) -> None:
        self._show_startup_stage(StartupStage.RECOVER_DEPENDENCIES)
        self._dependency_recovery = recover_updates(self.data_directory / "tools")
        for message in self._dependency_recovery:
            logging.getLogger(__name__).warning("%s", message)

        tools = prompt_onboarding(self.data_directory, before_prompt=self._pause_splash)
        if tools is None:
            self._startup_cancelled = True
            self._dismiss_splash()
            self._data_lock.unlock()
            return
        self._onboarding_tools = tools

        self._show_startup_stage(StartupStage.LOAD_PREFERENCES)
        self.event_bus = EventBus()
        self.settings_service = SettingsService(
            SettingsStore(self.data_directory / "settings.json"), event_bus=self.event_bus
        )
        if self.settings_service.startup_error is not None:
            logging.getLogger(__name__).warning(
                "Using default dependency settings: %s",
                self.settings_service.startup_error,
            )
        settings = self.settings_service.active
        self.appearance_service = AppearanceService(
            AppearanceStore(self.data_directory / "appearance.json")
        )
        if self.appearance_service.startup_error is not None:
            logging.getLogger(__name__).warning(
                "Using default appearance: %s", self.appearance_service.startup_error
            )
        apply_styles(self.qt_app, self.appearance_service.theme, self.appearance_service.accent)

        self._show_startup_stage(StartupStage.INITIALIZE_MEDIA)
        self.task_manager = TaskManager(self.event_bus, preferences=settings.scheduling)

        self.ffmpeg_locator = FFmpegLocator(
            managed_directory=(
                self.data_directory / "tools" / "ffmpeg" / "bin"
            ),
            configured_directory=settings.ffmpeg_directory,
            freeze_missing_managed=True,
        )

        self._ffmpeg_availability_service = (
            FFmpegAvailabilityService(
                event_bus=self.event_bus,
                locator=self.ffmpeg_locator,
            )
        )

        self._ffmpeg_capability_service = (
            FFmpegCapabilityService(
                event_bus=self.event_bus,
                locator=self.ffmpeg_locator,
            )
        )

        self.ffprobe_engine = FFprobeEngine(
            self.ffmpeg_locator,
        )

        self.media_probe_service = MediaProbeService(
            engine=self.ffprobe_engine,
            task_manager=self.task_manager,
        )

        self._show_startup_stage(StartupStage.OPEN_LIBRARY)
        self._library_service = LibraryService(
            LibraryStore(self.data_directory / "library.sqlite3"),
            self.media_probe_service, self.task_manager,
        )

        self._show_startup_stage(StartupStage.PREPARE_WORKFLOWS)
        self._ffmpeg_engine = FFmpegEngine(
            self.ffmpeg_locator
        )

        self._conversion_service = ConversionService(
            engine=self._ffmpeg_engine,
            task_manager=self.task_manager,
        )

        self._edit_service = EditService(
            EditEngine(self.ffmpeg_locator, probe_engine=self.ffprobe_engine), self.task_manager,
        )

        self.ytdlp_locator = YtDlpLocator(
            managed_directory=(
                    self.data_directory / "tools" / "yt-dlp"
            ),
            configured_path=settings.ytdlp_path,
            freeze_missing_managed=True,
        )

        self._ytdlp_availability_service = (
            YtDlpAvailabilityService(
                event_bus=self.event_bus,
                locator=self.ytdlp_locator,
            )
        )

        self._remote_extraction_service = RemoteExtractionService(
            YtDlpEngine(self.ytdlp_locator), self.task_manager,
        )
        self._download_service = DownloadService(
            DownloadEngine(self.ytdlp_locator, self.ffmpeg_locator),
            self.task_manager,
        )

        self._direct_download_service = DirectDownloadService(
            DirectDownloadEngine(
                DirectHttpTransport(),
                DirectResumeStore(self.data_directory / "direct-downloads"),
            ),
            self.task_manager,
        )

        self._show_startup_stage(StartupStage.RESTORE_TRANSFERS)
        engine = TorrentEngine(experimental_magnets=True, peer_discovery=True)
        persistence = TorrentPersistenceService(
            engine, TorrentStore(self.data_directory / "torrents.json")
        )
        self._torrent_service = TorrentService(engine, persistence)
        self.shell: Shell | None = None
        self._pending_application_update: StagedUpdate | None = None
        self._restart_requested = False

    def run(self) -> int:
        if self._startup_cancelled:
            return 0
        if self._startup_error is not None:
            show_startup_error(self._startup_error)
            return 1
        if self._forward_only:
            try:
                forward_launch(self.data_directory, self._launch_request)
            except (ConfigurationError, ValidationError) as error:
                show_startup_warning(str(error))
                return 1
            return 0

        try:
            launch_server = self._build_shell()
        finally:
            # Hide even if shell construction fails. No extra hold on success.
            self._dismiss_splash()

        self.shell.show()
        if self._onboarding_tools:
            self.shell.start_onboarding_installs(
                self._onboarding_tools, reveal=self._launch_request.source is None,
            )
        if self._launch_request.source is not None:
            self.shell.accept_external_launch(self._launch_request)

        self._ffmpeg_availability_service.check()
        notifications = StartupNotifications(self.shell)
        notifications.start()

        try:
            exit_code = self.qt_app.exec()
        finally:
            notifications.stop()
            launch_server.close()
        if (
                exit_code == 0
                and self._pending_application_update is not None
                and self.shell.shutdown_complete
        ):
            self._data_lock.unlock()
            try:
                launch_update(self.data_directory / "updates", self._pending_application_update)
            except OperationError as error:
                logging.getLogger(__name__).error("Update installation failed: %s", error)
                QMessageBox.critical(None, "Application update", str(error))
                return 1
        elif exit_code == 0 and self._restart_requested and self.shell.shutdown_complete:
            # IPC is closed and all services have stopped. Release the instance
            # lock before the replacement process tries to become primary.
            self._data_lock.unlock()
            try:
                launch_restart()
            except OperationError as error:
                logging.getLogger(__name__).error("Application restart failed: %s", error)
                QMessageBox.critical(None, "Application restart", str(error))
                return 1
        elif exit_code == 0 and self.shell.shutdown_complete:
            self._data_lock.unlock()
        return exit_code

    def _build_shell(self):
        self._show_startup_stage(StartupStage.BUILD_WORKSPACE)
        self.shell = Shell(
            event_bus=self.event_bus,
            task_manager=self.task_manager,
            media_probe_service=self.media_probe_service,
            ffmpeg_availability_service=(
                self._ffmpeg_availability_service
            ),
            ffmpeg_capability_service=(
                self._ffmpeg_capability_service
            ),
            conversion_service=self._conversion_service,
            edit_service=self._edit_service,
            extraction_service=self._remote_extraction_service,
            download_service=self._download_service,
            direct_download_service=self._direct_download_service,
            torrent_service=self._torrent_service,
            allow_magnets=True,
            library_service=self._library_service,
            library_preferences_store=LibraryPreferencesStore(self.data_directory / "library-preferences.json"),
            library_preview_generator=PreviewGenerator(PreviewCache(self.data_directory / "library-thumbnails")),
            settings_service=self.settings_service,
            appearance_service=self.appearance_service,
            tools_root=self.data_directory / "tools",
            dependency_recovery=self._dependency_recovery,
            update_root=self.data_directory / "updates",
            request_update_install=self._request_update_install,
            request_restart=self._request_restart,
            ytdlp_availability_service=(
                self._ytdlp_availability_service
            ),
        )

        self._show_startup_stage(StartupStage.START_LAUNCH_SERVER)
        launch_server = LocalLaunchServer(
            self.data_directory, self.shell.accept_external_launch, self.qt_app,
        )
        try:
            launch_server.start()
        except ConfigurationError as error:
            # The data lock remains held; a second instance still cannot
            # access any state. Keep the primary GUI usable.
            logging.getLogger(__name__).warning("%s", error)
            self._dismiss_splash()
            show_startup_warning(str(error))
        return launch_server

    def _request_restart(self) -> None:
        if not self._can_request_restart_or_update():
            return
        self._restart_requested = True
        self.shell.close()

    def _can_request_restart_or_update(self) -> bool:
        return (
            self.shell is not None
            and not self.shell.is_closing
            and self._pending_application_update is None
            and not self._restart_requested
        )

    def _request_update_install(self, staged: StagedUpdate) -> None:
        if not self._can_request_restart_or_update():
            return
        self._pending_application_update = staged
        self.shell.close()

    
    @staticmethod
    def _configure_metadata() -> None:
        # Qt's technical application name remains stable for platform paths.
        QCoreApplication.setApplicationName(EXECUTABLE_NAME)
        QApplication.setApplicationDisplayName(APPLICATION_NAME)
        QApplication.setWindowIcon(application_icon())
        QCoreApplication.setApplicationVersion(VERSION)
        QCoreApplication.setOrganizationName(ORGANIZATION_NAME)