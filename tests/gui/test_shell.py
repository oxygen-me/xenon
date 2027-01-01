"""Tests for application shell integration."""

from unittest.mock import Mock

import pytest

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QResizeEvent, QWindowStateChangeEvent

from xenon.application.dependencies.capability_availability import (
    FFmpegCapabilityAvailability,
)
from xenon.features.torrents.application.service import TorrentService
from xenon.shared.events.bus import EventBus
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff, MediaBatchHandoff
from xenon.shared.tasks.models import Task
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.application.dependencies.availability import FFmpegAvailability
from xenon.gui.shell.navigation import PageId
from xenon.features.downloads.execution.service import DownloadService
from xenon.features.downloads.execution.extraction_service import RemoteExtractionService
from xenon.features.downloads.presentation.page import DownloadPage
from xenon.features.conversion.presentation.page import ConvertPage
from xenon.gui.shell.window import Shell
from xenon.features.conversion.execution.service import ConversionService
from xenon.features.editing.execution.service import EditService
from xenon.application.dependencies.ffmpeg_availability import (
    FFmpegAvailabilityService,
)
from xenon.application.dependencies.ffmpeg_capabilities import (
    FFmpegCapabilityService,
)
from xenon.application.services.media_probe import MediaProbeService

from xenon.application.dependencies.availability import YtDlpAvailability
from xenon.application.dependencies.ytdlp_availability import (
    YtDlpAvailabilityService,
)


@pytest.fixture
def shell_context(qt_app):
    event_bus = EventBus()
    manager = TaskManager(event_bus)

    media_probe_service = Mock(
        spec=MediaProbeService
    )

    availability_service = Mock(
        spec=FFmpegAvailabilityService
    )

    availability_service.availability = (
        FFmpegAvailability()
    )

    availability_service.shutdown.return_value = True

    capability_service = Mock(
        spec=FFmpegCapabilityService
    )

    capability_service.availability = (
        FFmpegCapabilityAvailability()
    )

    capability_service.shutdown.return_value = True

    conversion_service = Mock(
        spec=ConversionService
    )

    ytdlp_availability_service = Mock(
        spec=YtDlpAvailabilityService
    )

    ytdlp_availability_service.availability = (
        YtDlpAvailability()
    )

    ytdlp_availability_service.shutdown.return_value = True

    torrent_service = Mock(spec=TorrentService)
    torrent_service.snapshots.return_value = ()
    torrent_service.pending_ids.return_value = frozenset()

    shell = Shell(
        event_bus=event_bus,
        task_manager=manager,
        media_probe_service=media_probe_service,
        ffmpeg_availability_service=availability_service,
        ffmpeg_capability_service=capability_service,
        conversion_service=conversion_service,
        ytdlp_availability_service=ytdlp_availability_service,
        extraction_service=Mock(spec=RemoteExtractionService),
        download_service=Mock(spec=DownloadService),
        torrent_service=torrent_service,
        edit_service=Mock(spec=EditService),
    )

    yield (
        shell,
        manager,
        availability_service,
        capability_service,
        conversion_service,
    )

    availability_service.shutdown.side_effect = None
    availability_service.shutdown.return_value = True

    capability_service.shutdown.side_effect = None
    capability_service.shutdown.return_value = True

    ytdlp_availability_service.shutdown.side_effect = None
    ytdlp_availability_service.shutdown.return_value = True

    shell.close()
    shell.deleteLater()

    manager.shutdown()


@pytest.mark.parametrize(
    "expanded_state",
    [Qt.WindowState.WindowMaximized, Qt.WindowState.WindowFullScreen],
)
def test_client_layout_stays_flush_through_window_state_changes(
    shell_context, qt_app, monkeypatch, expanded_state
):
    shell, *_ = shell_context
    state = Qt.WindowState.WindowNoState
    monkeypatch.setattr(
        shell, "isMaximized",
        lambda: bool(state & Qt.WindowState.WindowMaximized),
    )
    monkeypatch.setattr(
        shell, "isFullScreen",
        lambda: bool(state & Qt.WindowState.WindowFullScreen),
    )
    assert shell._root_layout.getContentsMargins() == (0, 0, 0, 0)

    state = expanded_state
    qt_app.sendEvent(
        shell, QWindowStateChangeEvent(Qt.WindowState.WindowNoState)
    )
    assert shell._root_layout.getContentsMargins() == (0, 0, 0, 0)

    # Native drag-restore may deliver geometry before the state changes.
    qt_app.sendEvent(shell, QResizeEvent(shell.size(), shell.size()))
    state = Qt.WindowState.WindowNoState
    qt_app.sendEvent(shell, QWindowStateChangeEvent(expanded_state))
    assert shell._root_layout.getContentsMargins() == (0, 0, 0, 0)


def test_window_title_remains_xenon(shell_context):
    shell, *_ = shell_context
    assert shell.windowTitle() == "Xenon"
    assert shell._sidebar.collapsed


def test_conversion_page_registered(shell_context):
    shell, *_ = shell_context

    assert shell._workspace.has_page(PageId.CONVERT)


def test_registered_conversion_page_type(shell_context):
    shell, *_ = shell_context

    assert isinstance(
        shell._convert_page,
        ConvertPage,
    )


def test_conversion_service_injected(shell_context):
    shell, _, _, _, service = shell_context

    assert (
        shell._convert_page._conversion_service
        is service
    )


def test_capability_service_injected(shell_context):
    shell, _, _, service, _ = shell_context

    assert (
        shell._convert_page._capability_service
        is service
    )
    assert shell._edit_page._capability_service is service


def test_edit_export_service_and_capability_check(shell_context):
    shell, _, _, capability_service, _ = shell_context
    assert shell._edit_page._export_service is shell._edit_service
    capability_service.check.reset_mock()
    shell.navigate(PageId.EDIT)
    capability_service.check.assert_called_once_with()


def test_task_manager_shared(shell_context):
    shell, manager, *_ = shell_context

    assert (
        shell._convert_page._task_manager
        is manager
    )


def test_existing_pages_remain_registered(shell_context):
    shell, *_ = shell_context

    for page_id in (
        PageId.HOME,
        PageId.INSPECT,
        PageId.EDIT,
        PageId.TASKS,
    ):
        assert shell._workspace.has_page(page_id)


def test_unimplemented_pages_not_registered(shell_context):
    shell, *_ = shell_context

    for page_id in (
        PageId.LIBRARY,
        PageId.SETTINGS,
    ):
        assert not shell._workspace.has_page(page_id)


def test_capability_discovery_is_lazy(shell_context):
    _, _, _, service, _ = shell_context

    service.check.assert_not_called()
    service.refresh.assert_not_called()


def test_conversion_navigation_checks_capabilities(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    shell.navigate(PageId.CONVERT)

    service.check.assert_called_once_with()


def test_home_navigation_does_not_check_capabilities(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    shell.navigate(PageId.HOME)

    service.check.assert_not_called()


def test_inspect_navigation_does_not_check_capabilities(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    shell.navigate(PageId.INSPECT)

    service.check.assert_not_called()


def test_home_conversion_quick_action(shell_context):
    shell, _, _, service, _ = shell_context

    shell._home_page._convert_button.click()

    service.check.assert_called_once_with()


def test_sidebar_conversion_navigation(shell_context):
    shell, _, _, service, _ = shell_context

    shell._sidebar.page_requested.emit(
        PageId.CONVERT
    )

    service.check.assert_called_once_with()


def test_conversion_page_persists_across_navigation(
    shell_context,
    tmp_path,
):
    shell, *_ = shell_context

    page = shell._convert_page

    path = tmp_path / "input.mkv"
    path.write_bytes(b"media")

    shell.navigate(PageId.CONVERT)

    page.select_file(path)

    shell.navigate(PageId.HOME)
    shell.navigate(PageId.CONVERT)

    assert shell._convert_page is page
    assert page.input_path == path.resolve()


def test_unregistered_navigation_ignored(shell_context):
    shell, _, _, service, _ = shell_context

    shell.navigate(PageId.LIBRARY)

    service.check.assert_not_called()


def test_shutdown_stops_availability_service(
    shell_context,
):
    shell, _, service, _, _ = shell_context

    event = QCloseEvent()

    shell.closeEvent(event)

    service.shutdown.assert_called_once_with(
        timeout=0
    )

    assert event.isAccepted()


def test_shutdown_stops_capability_service(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    event = QCloseEvent()

    shell.closeEvent(event)

    service.shutdown.assert_called_once_with(
        timeout=0
    )

    assert event.isAccepted()


def test_shutdown_disposes_conversion_page(
    shell_context,
):
    shell, *_ = shell_context

    subscriptions = (
        shell._convert_page._task_subscriptions
    )

    capability_subscription = (
        shell._convert_page._capability_subscription
    )

    shell.closeEvent(QCloseEvent())

    assert all(
        not subscription.active
        for subscription in subscriptions
    )

    assert not capability_subscription.active


def test_shutdown_waits_for_capability_discovery(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    service.shutdown.return_value = False

    event = QCloseEvent()

    shell.closeEvent(event)

    assert not event.isAccepted()
    assert shell._shutdown_timer.isActive()
    assert shell._closing


def test_shutdown_completes_after_discovery_stops(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    service.shutdown.side_effect = [
        False,
        True,
    ]

    first = QCloseEvent()
    second = QCloseEvent()

    shell.closeEvent(first)
    shell.closeEvent(second)

    assert not first.isAccepted()
    assert second.isAccepted()

    assert not shell._shutdown_timer.isActive()


def test_shutdown_attempts_both_discovery_services(
    shell_context,
):
    (
        shell,
        _,
        availability_service,
        capability_service,
        _,
    ) = shell_context

    availability_service.shutdown.return_value = False

    event = QCloseEvent()

    shell.closeEvent(event)

    availability_service.shutdown.assert_called_once_with(
        timeout=0
    )

    capability_service.shutdown.assert_called_once_with(
        timeout=0
    )

    assert not event.isAccepted()


def test_shutdown_defers_page_disposal(shell_context):
    shell, _, _, service, _ = shell_context

    service.shutdown.return_value = False

    subscriptions = (
        shell._convert_page._task_subscriptions
    )

    shell.closeEvent(QCloseEvent())

    assert all(
        subscription.active
        for subscription in subscriptions
    )


def test_navigation_blocked_during_shutdown(
    shell_context,
):
    shell, _, _, service, _ = shell_context

    service.shutdown.return_value = False

    shell.closeEvent(QCloseEvent())

    shell.navigate(PageId.CONVERT)

    service.check.assert_not_called()


def test_shutdown_disables_navigation(shell_context):
    shell, *_ = shell_context

    shell.closeEvent(QCloseEvent())

    assert not shell._sidebar.isEnabled()
    assert not shell._workspace.isEnabled()


def test_conversion_task_updates_home_metrics(
    shell_context,
    tmp_path,
):
    shell, manager, _, _, _ = shell_context

    task = Task(name="Convert input.mkv")

    manager.register(task)
    manager.start(task.id)

    assert shell._home_page._active_card.value == "1"

    manager.complete(task.id)

    assert shell._home_page._active_card.value == "0"
    assert shell._home_page._completed_card.value == "1"


def test_shutdown_waits_for_task_manager(
    shell_context,
    monkeypatch,
):
    shell, manager, *_ = shell_context

    with monkeypatch.context() as patch:
        shutdown = Mock(return_value=False)

        patch.setattr(
            manager,
            "shutdown",
            shutdown,
        )

        event = QCloseEvent()

        shell.closeEvent(event)

        shutdown.assert_called_once_with(timeout=0)

        assert not event.isAccepted()
        assert shell._shutdown_timer.isActive()

        assert not shell._convert_page._disposed


def test_shutdown_checks_discovery_while_tasks_running(
    shell_context,
    monkeypatch,
):
    (
        shell,
        manager,
        availability_service,
        capability_service,
        _,
    ) = shell_context

    with monkeypatch.context() as patch:
        patch.setattr(
            manager,
            "shutdown",
            Mock(return_value=False),
        )

        event = QCloseEvent()

        shell.closeEvent(event)

        availability_service.shutdown.assert_called_once_with(
            timeout=0
        )

        capability_service.shutdown.assert_called_once_with(
            timeout=0
        )

        assert not event.isAccepted()


def test_shutdown_disposes_page_after_tasks_stop(
    shell_context,
    monkeypatch,
):
    shell, manager, *_ = shell_context

    with monkeypatch.context() as patch:
        shutdown = Mock(
            side_effect=[False, True]
        )

        patch.setattr(
            manager,
            "shutdown",
            shutdown,
        )

        first = QCloseEvent()
        second = QCloseEvent()

        shell.closeEvent(first)

        assert not first.isAccepted()
        assert not shell._convert_page._disposed

        shell.closeEvent(second)

        assert second.isAccepted()
        assert shell._convert_page._disposed

        assert not shell._shutdown_timer.isActive()

        assert shutdown.call_count == 2


def test_shutdown_releases_conversion_subscriptions(
    shell_context,
):
    shell, *_ = shell_context

    page = shell._convert_page

    event = QCloseEvent()

    shell.closeEvent(event)

    assert event.isAccepted()

    assert page._disposed

    assert page._task_subscriptions == ()

    assert page._capability_subscription is None

    assert not page._capabilities_pending


def test_ytdlp_availability_service_injected(
    shell_context,
):
    shell, *_ = shell_context

    assert isinstance(
        shell._ytdlp_availability_service,
        YtDlpAvailabilityService,
    )


def test_ytdlp_discovery_not_started_during_construction(
    shell_context,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    service.check.assert_not_called()
    service.refresh.assert_not_called()


@pytest.mark.parametrize(
    "page_id",
    [
        PageId.HOME,
        PageId.INSPECT,
        PageId.CONVERT,
        PageId.TASKS,
    ],
)
def test_navigation_does_not_start_ytdlp_discovery(
    shell_context,
    page_id,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    shell.navigate(page_id)

    service.check.assert_not_called()
    service.refresh.assert_not_called()


def test_shutdown_stops_ytdlp_availability_service(
    shell_context,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    event = QCloseEvent()

    shell.closeEvent(event)

    service.shutdown.assert_called_once_with(
        timeout=0
    )

    assert event.isAccepted()


def test_shutdown_waits_for_ytdlp_discovery(
    shell_context,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    service.shutdown.return_value = False

    event = QCloseEvent()

    shell.closeEvent(event)

    assert not event.isAccepted()
    assert shell._closing
    assert shell._shutdown_timer.isActive()

    assert not shell._sidebar.isEnabled()
    assert not shell._workspace.isEnabled()


def test_shutdown_completes_after_ytdlp_discovery(
    shell_context,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    service.shutdown.side_effect = [
        False,
        True,
    ]

    first = QCloseEvent()
    second = QCloseEvent()

    shell.closeEvent(first)

    assert not first.isAccepted()
    assert shell._shutdown_timer.isActive()

    shell.closeEvent(second)

    assert second.isAccepted()
    assert not shell._shutdown_timer.isActive()

    assert service.shutdown.call_count == 2


def test_ytdlp_shutdown_defers_page_disposal(
    shell_context,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    service.shutdown.return_value = False

    page = shell._convert_page

    subscriptions = page._task_subscriptions

    shell.closeEvent(QCloseEvent())

    assert not page._disposed

    assert all(
        subscription.active
        for subscription in subscriptions
    )

    assert page._capability_subscription.active


def test_ytdlp_shutdown_releases_page_subscriptions(
    shell_context,
):
    shell, *_ = shell_context

    service = shell._ytdlp_availability_service

    service.shutdown.side_effect = [
        False,
        True,
    ]

    page = shell._convert_page

    subscriptions = page._task_subscriptions

    capability_subscription = (
        page._capability_subscription
    )

    shell.closeEvent(QCloseEvent())

    assert not page._disposed

    event = QCloseEvent()

    shell.closeEvent(event)

    assert event.isAccepted()
    assert page._disposed

    assert all(
        not subscription.active
        for subscription in subscriptions
    )

    assert not capability_subscription.active


def test_ytdlp_shutdown_attempted_while_tasks_running(
    shell_context,
    monkeypatch,
):
    shell, manager, *_ = shell_context

    service = shell._ytdlp_availability_service

    with monkeypatch.context() as patch:
        patch.setattr(
            manager,
            "shutdown",
            Mock(return_value=False),
        )

        event = QCloseEvent()

        shell.closeEvent(event)

        service.shutdown.assert_called_once_with(
            timeout=0
        )

        assert not event.isAccepted()


@pytest.mark.parametrize(
    "service_index",
    [2, 3],
)
def test_ytdlp_shutdown_attempted_while_ffmpeg_running(
    shell_context,
    service_index,
):
    shell, *_ = shell_context

    ffmpeg_service = shell_context[service_index]

    ffmpeg_service.shutdown.return_value = False

    service = shell._ytdlp_availability_service

    event = QCloseEvent()

    shell.closeEvent(event)

    service.shutdown.assert_called_once_with(
        timeout=0
    )

    assert not event.isAccepted()


def test_all_shutdown_operations_attempted_when_ytdlp_busy(
    shell_context,
    monkeypatch,
):
    (
        shell,
        manager,
        availability_service,
        capability_service,
        _,
    ) = shell_context

    ytdlp_service = shell._ytdlp_availability_service

    ytdlp_service.shutdown.return_value = False

    with monkeypatch.context() as patch:
        task_shutdown = Mock(return_value=True)

        patch.setattr(
            manager,
            "shutdown",
            task_shutdown,
        )

        event = QCloseEvent()

        shell.closeEvent(event)

        for shutdown in (
            task_shutdown,
            availability_service.shutdown,
            capability_service.shutdown,
            ytdlp_service.shutdown,
        ):
            shutdown.assert_called_once_with(
                timeout=0
            )

        assert not event.isAccepted()

def test_download_page_registered_and_injected(shell_context):
    shell, manager, *_ = shell_context
    page = shell._download_page
    assert isinstance(page, DownloadPage)
    assert shell._workspace.has_page(PageId.DOWNLOAD)
    assert page._task_manager is manager
    assert page._download_service is shell._download_service


def test_download_navigation_checks_dependencies(shell_context):
    shell, _, ffmpeg, _, _ = shell_context
    shell.navigate(PageId.DOWNLOAD)
    shell._ytdlp_availability_service.check.assert_called_once_with()
    ffmpeg.check.assert_called_once_with()


def test_download_disposed_on_shutdown(shell_context):
    shell, *_ = shell_context
    shell.closeEvent(QCloseEvent())
    assert shell._download_page._disposed
    assert all(not sub.active for sub in shell._download_page._dependency_subscriptions)



def test_torrent_page_registered(shell_context):
    shell, *_ = shell_context
    assert shell._workspace.has_page(PageId.TORRENT)
    assert shell._torrent_timer.isActive()


def test_torrent_registration_dispatch(shell_context):
    shell, *_ = shell_context
    request = object()
    shell._torrent_page.registration_requested.emit(request)
    shell._torrent_service.register.assert_called_once_with(request)
    shell._torrent_service.action.assert_not_called()


def test_torrent_action_dispatch(shell_context):
    shell, *_ = shell_context
    shell._torrent_page.action_requested.emit("start", "id")
    shell._torrent_service.action.assert_called_once_with("start", "id")


def test_torrent_poll(shell_context):
    shell, *_ = shell_context
    shell._poll_torrents()
    shell._torrent_service.poll.assert_called_once_with()


def test_torrent_registration_error(shell_context):
    from xenon.shared.errors import ValidationError
    shell, *_ = shell_context
    shell._torrent_service.register.side_effect = ValidationError("invalid torrent")
    shell._register_torrent(object())
    assert shell._torrent_page._operation_error.text() == "invalid torrent"


def test_torrent_shutdown(shell_context):
    shell, *_ = shell_context
    shell.closeEvent(QCloseEvent())
    assert not shell._torrent_timer.isActive()
    shell._torrent_service.close.assert_called_once_with()
    assert shell._torrent_page._disposed


def test_torrent_selection_dispatch(shell_context):
    shell, *_ = shell_context
    shell._torrent_page.selection_requested.emit("id", (0,))
    shell._torrent_service.select_files.assert_called_once_with("id", (0,))
    shell._torrent_service.action.assert_not_called()


@pytest.mark.parametrize("action", ["inspect", "convert", "edit"])
def test_media_handoff_dispatch(shell_context, tmp_path, monkeypatch, action):
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=True)
    path = tmp_path / "media.mp4"
    path.touch()
    report_error = Mock()
    target = {"inspect": shell._inspect_page, "convert": shell._convert_page, "edit": shell._edit_page}[action]
    select = Mock(return_value=True)
    monkeypatch.setattr(target, "select_file", select)
    start = Mock()
    monkeypatch.setattr(shell._inspect_page, "start_inspection", start)
    convert = Mock()
    monkeypatch.setattr(shell._convert_page, "start_conversion", convert)
    shell._dispatch_handoff(MediaHandoff(path, HandoffTarget(action)), report_error)
    select.assert_called_once_with(path)
    report_error.assert_not_called()
    assert shell._sidebar.current_page == {"inspect": PageId.INSPECT, "convert": PageId.CONVERT, "edit": PageId.EDIT}[action]
    if action == "inspect":
        start.assert_called_once_with()
    else:
        start.assert_not_called()
    convert.assert_not_called()
    shell._edit_service.submit.assert_not_called()


@pytest.mark.parametrize("reason", ["missing", "directory", "tools", "busy", "image"])
def test_handoff_rejected_without_navigation(shell_context, tmp_path, monkeypatch, reason):
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=reason != "tools")
    path = tmp_path / ("image.png" if reason == "image" else "media.mp4")
    if reason == "directory":
        path.mkdir()
    elif reason != "missing":
        path.touch()
    if reason == "busy":
        shell._convert_page._starting_conversion = True
    select = Mock()
    monkeypatch.setattr(shell._convert_page, "select_file", select)
    error = Mock()
    target = HandoffTarget.EDIT if reason == "image" else HandoffTarget.CONVERT
    try:
        shell._dispatch_handoff(MediaHandoff(path, target), error)
        error.assert_called_once()
        select.assert_not_called()
        assert shell._sidebar.current_page == PageId.HOME
    finally:
        shell._convert_page._starting_conversion = False


@pytest.mark.parametrize("decision", ["same", "decline", "accept", "removed"])
def test_conversion_handoff_protects_current_input(shell_context, tmp_path, monkeypatch, decision):
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=True)
    current = tmp_path / "current.mp4"
    current.touch()
    other = tmp_path / "other.mp4"
    other.touch()
    shell._convert_page._input_path = current
    select = Mock()
    monkeypatch.setattr(shell._convert_page, "select_file", select)

    def confirm(*args, **kwargs):
        if decision == "removed":
            other.unlink()
        return decision != "decline"

    ask = Mock(side_effect=confirm)
    monkeypatch.setattr("xenon.gui.shell.window.ask_action", ask)
    error = Mock()
    path = current if decision == "same" else other
    shell._dispatch_handoff(MediaHandoff(path, HandoffTarget.CONVERT), error)
    if decision == "same":
        ask.assert_not_called()
        select.assert_not_called()
    else:
        ask.assert_called_once()
        if decision == "accept":
            select.assert_called_once_with(other)
        else:
            select.assert_not_called()
    if decision == "removed":
        error.assert_called_once()
    else:
        error.assert_not_called()
    assert shell._sidebar.current_page == (
        PageId.CONVERT if decision in ("same", "accept") else PageId.HOME
    )



@pytest.mark.parametrize("decision", ["same", "decline", "accept", "removed", "changed", "busy"])
def test_editor_handoff_preserves_current_edit(shell_context, tmp_path, monkeypatch, decision):
    from xenon.features.editing.validation.source import capture_source_identity, build_edit_source
    from xenon.features.editing.presentation.timeline_state import TimelineState
    from xenon.shared.media.models import MediaFormat, MediaInfo, VideoStream
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=True)
    current = tmp_path / "current.mp4"
    current.write_bytes(b"synthetic")
    other = tmp_path / "other.mp4"
    other.write_bytes(b"synthetic")
    page = shell._edit_page
    page._identity = capture_source_identity(current)
    page._source = build_edit_source(page._identity, MediaInfo(
        MediaFormat(str(current.resolve()), "mp4", duration=5),
        (VideoStream(0, "video", "h264"),),
    ))
    page._state = TimelineState.for_duration(5000)
    page._apply_range(1000, 4000)
    original = page.handoff_snapshot
    select = Mock(return_value=True)
    monkeypatch.setattr(page, "select_file", select)

    def confirm(*args, **kwargs):
        if decision == "removed":
            other.unlink()
        elif decision == "changed":
            page._apply_range(1500, 4000)
        elif decision == "busy":
            page._probe_id = "pending"
        return decision != "decline"

    ask = Mock(side_effect=confirm)
    monkeypatch.setattr("xenon.gui.shell.window.ask_action", ask)
    error = Mock()
    try:
        shell._dispatch_handoff(MediaHandoff(current if decision == "same" else other, HandoffTarget.EDIT), error)
        if decision == "same":
            ask.assert_not_called()
        else:
            ask.assert_called_once()
        if decision == "accept":
            select.assert_called_once_with(other)
        else:
            select.assert_not_called()
        if decision in ("removed", "changed", "busy"):
            error.assert_called_once()
        else:
            error.assert_not_called()
        if decision != "changed":
            assert page.handoff_snapshot == original
        assert shell._sidebar.current_page == (PageId.EDIT if decision in ("same", "accept") else PageId.HOME)
        shell._edit_service.submit.assert_not_called()
    finally:
        page._probe_id = None


@pytest.mark.parametrize("state", ["_probe_id", "_export_id", "_configuring_export"])
def test_busy_editor_rejects_handoff(shell_context, tmp_path, monkeypatch, state):
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=True)
    path = tmp_path / "source.mkv"
    path.write_bytes(b"synthetic")
    page = shell._edit_page
    select = Mock()
    monkeypatch.setattr(page, "select_file", select)
    monkeypatch.setattr(page, state, True if state == "_configuring_export" else "pending")
    error = Mock()
    try:
        shell._dispatch_handoff(MediaHandoff(path, HandoffTarget.EDIT), error)
        error.assert_called_once()
        select.assert_not_called()
        assert shell._sidebar.current_page == PageId.HOME
    finally:
        setattr(page, state, False if state == "_configuring_export" else None)


def test_inspection_handoff_does_not_replace_busy_inspection(shell_context, tmp_path, monkeypatch):
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=True)
    path = tmp_path / "media.mp4"
    path.touch()
    shell._inspect_page._active_task_id = "active"
    select = Mock()
    monkeypatch.setattr(shell._inspect_page, "select_file", select)
    error = Mock()
    try:
        shell._dispatch_handoff(MediaHandoff(path, HandoffTarget.INSPECT), error)
        error.assert_called_once_with("Inspection is already active.")
        select.assert_not_called()
        assert shell._sidebar.current_page == PageId.HOME
    finally:
        shell._inspect_page._active_task_id = None


def test_download_handoff_signal_uses_shell_dispatcher(shell_context, tmp_path, monkeypatch):
    shell, _, availability, *_ = shell_context
    availability.availability = Mock(is_available=True)
    path = tmp_path / "media.mp4"
    path.touch()
    select = Mock()
    monkeypatch.setattr(shell._convert_page, "select_file", select)
    shell._download_page.handoff_requested.emit(MediaHandoff(path, HandoffTarget.CONVERT))
    select.assert_called_once_with(path)
    assert shell._sidebar.current_page == PageId.CONVERT


def test_shutdown_waits_for_library_preview_workers(shell_context, monkeypatch):
    shell, *_ = shell_context
    library = Mock()
    library.shutdown_previews.return_value = False
    monkeypatch.setattr(shell, "_library_page", library)
    first = QCloseEvent()
    shell.closeEvent(first)
    assert not first.isAccepted()
    assert shell._shutdown_timer.isActive()
    library.dispose.assert_not_called()
    library.shutdown_previews.return_value = True
    second = QCloseEvent()
    shell.closeEvent(second)
    assert second.isAccepted()
    library.dispose.assert_called_once_with()


def test_editor_registered_and_disposed(shell_context):
    shell, *_ = shell_context
    from xenon.features.editing.presentation.page import EditPage

    assert isinstance(shell._workspace.get_page(PageId.EDIT), EditPage)
    shell.navigate(PageId.EDIT)
    assert shell._sidebar.current_page == PageId.EDIT
    shell.close()
    assert shell._edit_page._disposed


def test_batch_handoff_preserves_independent_drafts(shell_context, tmp_path, monkeypatch):
    shell, _, availability, _, service = shell_context
    availability.availability = Mock(is_available=True)
    page = shell._convert_page
    single, first, second = tuple(tmp_path / name for name in ("single.mp4", "first.mp4", "second.flac"))
    for path in (single, first, second):
        path.touch()
    page._input_path = single
    assert page.add_batch_files((first,))
    page.show_single_mode()
    ask = Mock()
    select = Mock()
    monkeypatch.setattr("xenon.gui.shell.window.ask_action", ask)
    monkeypatch.setattr(page, "select_file", select)
    error = Mock()
    shell._dispatch_handoff(MediaBatchHandoff((first, second), HandoffTarget.CONVERT), error)
    assert shell._sidebar.current_page == PageId.CONVERT
    assert page._batch_mode_button.isChecked()
    assert tuple(entry.path for entry in page._batch_panel._entries) == (first, second)
    assert page.input_path == single
    assert not page._batch_panel._inspection_rows
    service.submit_batch.assert_not_called()
    error.assert_not_called()
    ask.assert_not_called()
    select.assert_not_called()

    shell._dispatch_handoff(MediaHandoff(single, HandoffTarget.CONVERT), error)
    assert page._single_mode_button.isChecked()
    assert tuple(entry.path for entry in page._batch_panel._entries) == (first, second)
    error.assert_not_called()
    ask.assert_not_called()
    select.assert_not_called()


@pytest.mark.parametrize("reason", ["missing", "directory", "image", "duplicate", "single", "target", "tools", "busy", "capacity"])
def test_batch_handoff_rejected_without_changing_draft(shell_context, tmp_path, monkeypatch, reason):
    shell, _, availability, _, service = shell_context
    availability.availability = Mock(is_available=reason != "tools")
    page = shell._convert_page
    existing, first, second = tuple(
        tmp_path / name for name in ("existing.mp4", "first.mp4", "cover.png" if reason == "image" else "second.mp4")
    )
    existing.touch()
    first.touch()
    if reason == "directory":
        second.mkdir()
    elif reason != "missing":
        second.touch()
    assert page.add_batch_files((existing,))
    page.show_single_mode()
    panel = page._batch_panel
    if reason == "busy":
        panel._active = True
    if reason == "capacity":
        monkeypatch.setattr("xenon.features.conversion.presentation.batch_panel.MAX_BATCH_SIZE", 2)
    paths = (first,) if reason == "single" else (first, first) if reason == "duplicate" else (first, second)
    target = HandoffTarget.EDIT if reason == "target" else HandoffTarget.CONVERT
    error = Mock()
    try:
        shell._dispatch_handoff(MediaBatchHandoff(paths, target), error)
        error.assert_called_once()
        assert tuple(entry.path for entry in panel._entries) == (existing,)
        assert page._single_mode_button.isChecked()
        assert shell._sidebar.current_page == PageId.HOME
        service.submit_batch.assert_not_called()
    finally:
        panel._active = False


def test_show_application_updates_selects_settings_category():
    shell = Mock()
    shell._closing = False
    shell.application_updates = object()
    Shell.show_application_updates(shell)
    shell.navigate.assert_called_once_with(PageId.SETTINGS)
    shell._settings_page.show_category.assert_called_once_with("updates")
    shell._settings_page.scroll.ensureWidgetVisible.assert_called_once_with(shell.application_updates)
