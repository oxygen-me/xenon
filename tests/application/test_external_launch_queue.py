"""Application-window dispatch checks without creating native torrent sessions."""
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock

from xenon.application.launch.request import LaunchRequest, MAX_PENDING
from xenon.gui.shell.navigation import PageId
from xenon.gui.shell.window import Shell


MAGNET = "magnet:?xt=urn:btih:" + "a" * 40


def make_shell():
    shell = SimpleNamespace(
        _closing=False, _dispatching_external_launch=False, _external_launches=deque(),
        _external_launch_timer=Mock(), _torrent_page=Mock(can_import=True),
        _allow_magnets=True, isMinimized=Mock(return_value=False), show=Mock(),
        showNormal=Mock(), raise_=Mock(), activateWindow=Mock(), navigate=Mock(),
    )
    shell._external_launch_timer.isActive.return_value = False
    return shell


def test_launch_opens_existing_import_workflow(qapp):
    shell = make_shell()
    request = LaunchRequest(MAGNET)
    assert Shell.accept_external_launch(shell, request)
    shell._torrent_page.open_import.assert_not_called()
    Shell._dispatch_external_launch(shell)
    shell.navigate.assert_called_once_with(PageId.TORRENT)
    shell._torrent_page.open_import.assert_called_once_with(MAGNET)
    shell.activateWindow.assert_called_once()
    assert not shell._external_launches


def test_busy_import_waits_and_preserves_request(qapp):
    shell = make_shell()
    shell._torrent_page.can_import = False
    assert Shell.accept_external_launch(shell, LaunchRequest(MAGNET))
    Shell._dispatch_external_launch(shell)
    assert len(shell._external_launches) == 1
    shell._torrent_page.open_import.assert_not_called()
    shell._torrent_page.can_import = True
    Shell._dispatch_external_launch(shell)
    shell._torrent_page.open_import.assert_called_once_with(MAGNET)


def test_plain_activation_no_import(qapp):
    shell = make_shell()
    shell.isMinimized.return_value = True
    assert Shell.accept_external_launch(shell, LaunchRequest())
    Shell._dispatch_external_launch(shell)
    shell.showNormal.assert_called_once()
    shell._torrent_page.open_import.assert_not_called()


def test_queue_limit_and_shutdown_rejection():
    shell = make_shell()
    for _ in range(MAX_PENDING):
        assert Shell.accept_external_launch(shell, LaunchRequest(MAGNET))
    assert not Shell.accept_external_launch(shell, LaunchRequest(MAGNET))
    shell._external_launches.clear()
    shell._closing = True
    assert not Shell.accept_external_launch(shell, LaunchRequest())


def test_magnet_disabled_rejects_external_magnet():
    shell = make_shell()
    shell._allow_magnets = False
    assert not Shell.accept_external_launch(shell, LaunchRequest(MAGNET))
    assert not shell._external_launches
