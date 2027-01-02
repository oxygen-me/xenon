"""Application restart coordination without an actual new process."""

from unittest.mock import Mock

import pytest

from xenon.application import bootstrap
from xenon.application.launch.request import LaunchRequest
from xenon.shared.errors import OperationError


@pytest.fixture
def application(tmp_path, monkeypatch):
    app = bootstrap.XenonApplication.__new__(bootstrap.XenonApplication)
    app._startup_error = None
    app._startup_cancelled = False
    app._forward_only = False
    app._splash = None
    app._onboarding_tools = ()
    app._pending_application_update = None
    app._restart_requested = False
    app._launch_request = LaunchRequest()
    app.data_directory = tmp_path
    app._dependency_recovery = ()
    for name in (
        "event_bus", "task_manager", "media_probe_service",
        "_ffmpeg_availability_service", "_ffmpeg_capability_service",
        "_ytdlp_availability_service", "_conversion_service", "_edit_service",
        "_remote_extraction_service", "_download_service", "_direct_download_service", "_torrent_service",
        "_library_service", "settings_service", "appearance_service",
        "_data_lock", "qt_app",
    ):
        setattr(app, name, Mock())
    app.shell = Mock(is_closing=False, shutdown_complete=True)
    monkeypatch.setattr(bootstrap, "Shell", Mock(return_value=app.shell))
    monkeypatch.setattr(bootstrap, "StartupNotifications", Mock())
    app.qt_app.exec.return_value = 0
    return app


def test_restart_uses_shutdown_then_releases_lock(application, monkeypatch):
    sequence = []
    server = Mock()
    server.close.side_effect = lambda: sequence.append("server closed")
    launch = Mock(side_effect=lambda: sequence.append("restart launched"))
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock(return_value=server))
    monkeypatch.setattr(bootstrap, "launch_restart", launch)
    application._data_lock.unlock.side_effect = lambda: sequence.append("lock released")

    def close_and_exit():
        application._request_restart()
        application._request_restart()
        return 0

    application.qt_app.exec.side_effect = close_and_exit
    assert application.run() == 0
    application.shell.close.assert_called_once_with()
    assert sequence == ["server closed", "lock released", "restart launched"]
    assert bootstrap.Shell.call_args.kwargs["request_restart"] == application._request_restart
    assert bootstrap.Shell.call_args.kwargs["edit_service"] is application._edit_service


@pytest.mark.parametrize("exit_code,shutdown_complete", [(1, True), (0, False)])
def test_no_relaunch_after_unsuccessful_shutdown(application, monkeypatch, exit_code, shutdown_complete):
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock())
    launch = Mock()
    monkeypatch.setattr(bootstrap, "launch_restart", launch)
    application._restart_requested = True
    application.qt_app.exec.return_value = exit_code
    application.shell.shutdown_complete = shutdown_complete
    assert application.run() == exit_code
    launch.assert_not_called()
    application._data_lock.unlock.assert_not_called()


def test_relaunch_failure_surfaces_error(application, monkeypatch):
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock())
    monkeypatch.setattr(bootstrap, "launch_restart", Mock(side_effect=OperationError("denied")))
    critical = Mock()
    monkeypatch.setattr(bootstrap.QMessageBox, "critical", critical)
    application._restart_requested = True
    assert application.run() == 1
    critical.assert_called_once_with(None, "Application restart", "denied")


def test_restart_and_update_are_mutually_exclusive(application):
    staged = Mock()
    application._request_restart()
    application._request_update_install(staged)
    assert application._restart_requested
    assert application._pending_application_update is None
    application.shell.close.assert_called_once_with()

    application._restart_requested = False
    application.shell.close.reset_mock()
    application._request_update_install(staged)
    application._request_restart()
    assert not application._restart_requested
    assert application._pending_application_update is staged
    application.shell.close.assert_called_once_with()


def test_reject_restart_during_existing_shutdown(application):
    application.shell.is_closing = True
    application._request_restart()
    application._request_update_install(Mock())
    assert not application._restart_requested
    assert application._pending_application_update is None
    application.shell.close.assert_not_called()


def test_startup_updates_only_for_primary(application, monkeypatch):
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock())
    assert application.run() == 0
    bootstrap.StartupNotifications.assert_called_once_with(application.shell)
    bootstrap.StartupNotifications.return_value.start.assert_called_once_with()
    bootstrap.StartupNotifications.return_value.stop.assert_called_once_with()
    application._data_lock.unlock.assert_called_once_with()


def test_secondary_launch_never_checks_updates(application, monkeypatch):
    application._forward_only = True
    forward = Mock()
    monkeypatch.setattr(bootstrap, "forward_launch", forward)
    assert application.run() == 0
    forward.assert_called_once_with(application.data_directory, application._launch_request)
    bootstrap.StartupNotifications.assert_not_called()
    bootstrap.Shell.assert_not_called()


def test_update_launch_releases_profile_after_shutdown(application, monkeypatch):
    sequence = []
    server = Mock()
    server.close.side_effect = lambda: sequence.append("server closed")
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock(return_value=server))
    launch = Mock(side_effect=lambda *args: sequence.append("installer launched"))
    monkeypatch.setattr(bootstrap, "launch_update", launch)
    application._data_lock.unlock.side_effect = lambda: sequence.append("locks released")
    staged = Mock()
    application._pending_application_update = staged
    assert application.run() == 0
    launch.assert_called_once_with(application.data_directory / "updates", staged)
    assert sequence == ["server closed", "locks released", "installer launched"]


def test_declined_profile_migration_exits_without_shell(application):
    application._startup_cancelled = True
    assert application.run() == 0
    bootstrap.Shell.assert_not_called()
    bootstrap.StartupNotifications.assert_not_called()


def test_onboarding_installs_begin_after_shell_is_shown(application, monkeypatch):
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock())
    application._onboarding_tools = ("ffmpeg", "yt-dlp")
    sequence = []
    application.shell.show.side_effect = lambda: sequence.append("shown")
    application.shell.start_onboarding_installs.side_effect = lambda *a, **kw: sequence.append("tools")
    assert application.run() == 0
    assert sequence == ["shown", "tools"]
    application.shell.start_onboarding_installs.assert_called_once_with(
        ("ffmpeg", "yt-dlp"), reveal=True,
    )


def test_splash_finishes_before_shell_is_shown(application, monkeypatch):
    application._splash = splash = Mock()
    server = Mock()
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock(return_value=server))
    sequence = []
    splash.show_stage.side_effect = lambda stage: sequence.append(stage)
    server.start.side_effect = lambda: sequence.append("server started")
    splash.finish.side_effect = lambda: sequence.append("splash finished")
    application.shell.show.side_effect = lambda: sequence.append("shell shown")
    assert application.run() == 0
    assert sequence == [
        bootstrap.StartupStage.BUILD_WORKSPACE,
        bootstrap.StartupStage.START_LAUNCH_SERVER,
        "server started", "splash finished", "shell shown",
    ]
    assert application._splash is None


def test_splash_finishes_before_startup_warning(application, monkeypatch):
    from xenon.shared.errors import ConfigurationError

    application._splash = splash = Mock()
    server = Mock()
    server.start.side_effect = ConfigurationError("IPC unavailable")
    monkeypatch.setattr(bootstrap, "LocalLaunchServer", Mock(return_value=server))
    warning = Mock(side_effect=lambda *_: splash.finish.assert_called_once_with())
    monkeypatch.setattr(bootstrap, "show_startup_warning", warning)
    assert application.run() == 0
    warning.assert_called_once_with("IPC unavailable")
    splash.finish.assert_called_once_with()
    application.shell.show.assert_called_once_with()


def test_splash_finishes_if_shell_construction_fails(application, monkeypatch):
    application._splash = splash = Mock()
    monkeypatch.setattr(bootstrap, "Shell", Mock(side_effect=RuntimeError("construction failed")))
    try:
        application.run()
    except RuntimeError as error:
        assert str(error) == "construction failed"
    else:
        raise AssertionError("Expected shell construction failure")
    splash.finish.assert_called_once_with()
    assert application._splash is None


def test_secondary_instance_never_creates_splash(application, monkeypatch):
    monkeypatch.setattr(bootstrap, "QApplication", Mock())
    monkeypatch.setattr(bootstrap.XenonApplication, "_configure_metadata", Mock())
    monkeypatch.setattr(bootstrap, "apply_styles", Mock())
    monkeypatch.setattr(bootstrap, "parse_launch_arguments", Mock(return_value=application._launch_request))
    monkeypatch.setattr(bootstrap, "acquire_profile", Mock(return_value=Mock(forward_only=True)))
    splash = Mock()
    monkeypatch.setattr(bootstrap, "StartupSplash", splash)
    secondary = bootstrap.XenonApplication(["xenon"])
    assert secondary._forward_only and secondary._splash is None
    splash.assert_not_called()


def test_declined_onboarding_dismisses_splash_and_releases_profile(application, monkeypatch):
    application._splash = splash = Mock()
    monkeypatch.setattr(bootstrap, "recover_updates", Mock(return_value=()))
    def decline(root, *, before_prompt):
        before_prompt()
        splash.pause.assert_called_once_with()
        return None
    monkeypatch.setattr(bootstrap, "prompt_onboarding", decline)
    application._initialize_primary()
    assert application._startup_cancelled
    assert application._splash is None
    splash.show_stage.assert_called_once_with(bootstrap.StartupStage.RECOVER_DEPENDENCIES)
    splash.finish.assert_called_once_with()
    application._data_lock.unlock.assert_called_once_with()


def test_primary_initialization_resumes_splash_after_setup(application, monkeypatch):
    application._splash = splash = Mock()
    sequence = []
    splash.show_stage.side_effect = lambda stage: sequence.append(stage)
    splash.pause.side_effect = lambda: sequence.append("paused")
    monkeypatch.setattr(bootstrap, "recover_updates", Mock(return_value=()))
    def setup(root, *, before_prompt):
        before_prompt()
        sequence.append("setup completed")
        return ("ffmpeg",)
    monkeypatch.setattr(bootstrap, "prompt_onboarding", setup)
    monkeypatch.setattr(bootstrap, "apply_styles", Mock())
    for name in (
        "EventBus", "SettingsService", "SettingsStore", "AppearanceService",
        "AppearanceStore", "TaskManager", "FFmpegLocator", "FFmpegAvailabilityService",
        "FFmpegCapabilityService", "FFprobeEngine", "MediaProbeService", "LibraryService",
        "LibraryStore", "FFmpegEngine", "ConversionService", "EditService", "EditEngine",
        "YtDlpLocator", "YtDlpAvailabilityService", "RemoteExtractionService", "YtDlpEngine",
        "DownloadService", "DownloadEngine", "DirectDownloadService", "DirectDownloadEngine",
        "DirectHttpTransport", "DirectResumeStore", "TorrentEngine", "TorrentStore",
        "TorrentPersistenceService", "TorrentService",
    ):
        monkeypatch.setattr(bootstrap, name, Mock())
    application._initialize_primary()
    assert application._onboarding_tools == ("ffmpeg",)
    assert sequence == [
        bootstrap.StartupStage.RECOVER_DEPENDENCIES,
        "paused", "setup completed",
        bootstrap.StartupStage.LOAD_PREFERENCES,
        bootstrap.StartupStage.INITIALIZE_MEDIA,
        bootstrap.StartupStage.OPEN_LIBRARY,
        bootstrap.StartupStage.PREPARE_WORKFLOWS,
        bootstrap.StartupStage.RESTORE_TRANSFERS,
    ]


def test_initialization_exception_dismisses_splash(application, monkeypatch):
    monkeypatch.setattr(bootstrap, "QApplication", Mock())
    monkeypatch.setattr(bootstrap.XenonApplication, "_configure_metadata", Mock())
    monkeypatch.setattr(bootstrap, "apply_styles", Mock())
    monkeypatch.setattr(bootstrap, "parse_launch_arguments", Mock(return_value=application._launch_request))
    monkeypatch.setattr(bootstrap, "acquire_profile", Mock(return_value=Mock(forward_only=False)))
    splash = Mock()
    monkeypatch.setattr(bootstrap, "StartupSplash", Mock(return_value=splash))
    monkeypatch.setattr(bootstrap.XenonApplication, "_initialize_primary",
                        Mock(side_effect=RuntimeError("initialization failed")))
    try:
        bootstrap.XenonApplication(["xenon"])
    except RuntimeError as error:
        assert str(error) == "initialization failed"
    else:
        raise AssertionError("Expected initialization failure")
    splash.finish.assert_called_once_with()
