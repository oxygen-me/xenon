"""Settings updater controls, with no network or real installer invocation."""
from unittest.mock import Mock, patch


from xenon.shared.events.types import TaskFinished, TaskProgressChanged, TaskStateChanged
from xenon.features.updates.presentation import panel as ui
from xenon.features.updates.application.service import Release, StagedUpdate


def make_panel(qtbot, tmp_path):
    event_bus = Mock()
    tasks = Mock()
    tasks.submit.return_value.id = "check-id"
    install = Mock()
    panel = ui.ApplicationUpdatePanel(event_bus, tasks, tmp_path, install)
    qtbot.addWidget(panel)
    return panel, tasks, install, event_bus


def test_check_result_without_signing(qtbot, tmp_path):
    with patch.object(ui, "install_supported", return_value=False), patch.object(ui, "signing_configured", return_value=False):
        panel, tasks, install, _ = make_panel(qtbot, tmp_path)
        panel._start_check()
        tasks.submit.assert_called_once_with("Check for Xenon updates", ui.check_for_update)
        assert not panel._check.isEnabled()
        assert not panel._progress.isHidden()
        assert panel._progress.maximum() == 0
        panel._progress_changed(TaskProgressChanged("other", 50))
        assert panel._progress.maximum() == 0
        tasks.get.return_value.result = Release("99.1.2", "setup.exe", "url", 1, "a" * 64)
        panel._finished(TaskFinished("other", "COMPLETED"))
        assert not panel._check.isEnabled()
        panel._finished(TaskFinished("check-id", "COMPLETED"))
        assert "available: 99.1.2" in panel._status.text()
        assert panel._check.isEnabled()
        assert not panel._download.isEnabled()
        assert not panel._install.isEnabled()
        assert panel._download.isHidden()
        assert panel._install.isHidden()
        assert panel._progress.isHidden()
        assert "Installed version:" in panel._installed_version.text()
        assert "authentication" in panel._capability_notice.text()
        install.assert_not_called()
        panel.dispose()


def test_signed_update_requires_confirmation(qtbot, tmp_path):
    with patch.object(ui, "install_supported", return_value=True):
        panel, tasks, install, _ = make_panel(qtbot, tmp_path)
        release = Release("99.1.2", "setup.exe", "url", 1, "a" * 64)
        panel._start_check()
        tasks.get.return_value.result = release
        panel._finished(TaskFinished("check-id", "COMPLETED"))
        assert panel._download.isEnabled()
        assert not panel._download.isHidden()
        assert panel._install.isHidden()
        tasks.submit.return_value.id = "download-id"
        panel._start_download()
        tasks.submit.assert_called_with("Download Xenon update", ui.download_update, tmp_path, release)
        staged = StagedUpdate(release, tmp_path / "setup.exe")
        tasks.get.return_value.result = staged
        panel._finished(TaskFinished("download-id", "COMPLETED"))
        assert panel._install.isEnabled()
        assert not panel._install.isHidden()
        assert panel._check.isHidden()
        assert panel._download.isHidden()
        assert panel._progress.isHidden()
        with patch.object(ui, "ask_action", return_value=False):
            panel._install_update()
        install.assert_not_called()
        with patch.object(ui, "ask_action", return_value=True):
            panel._install_update()
        install.assert_called_once_with(staged)
        panel.dispose()


def test_failed_check_and_disposal(qtbot, tmp_path):
    panel, tasks, install, events = make_panel(qtbot, tmp_path)
    panel._start_check()
    panel._finished(TaskFinished("check-id", "FAILED", "No release"))
    assert panel._status.text() == "No release"
    assert panel._check.isEnabled()
    assert not panel._download.isEnabled()
    panel.dispose()
    assert events.subscribe.call_count == len(panel._subscriptions) == 3
    assert events.subscribe.return_value.cancel.call_count == 3
    panel._start_check()
    tasks.submit.assert_called_once()
    install.assert_not_called()



def test_update_download_progress_and_cancellation(qtbot, tmp_path):
    with patch.object(ui, "install_supported", return_value=True):
        panel, tasks, install, _ = make_panel(qtbot, tmp_path)
        release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
        panel._start_check()
        tasks.get.return_value.result = release
        panel._finished(TaskFinished("check-id", "COMPLETED"))
        tasks.submit.return_value.id = "download-id"
        panel._start_download()
        panel._progress_changed(TaskProgressChanged("download-id", 45))
        assert panel._progress.value() == 45
        panel._state_changed(TaskStateChanged("download-id", "RUNNING", "CANCELLING"))
        assert "Cancelling update download" in panel._status.text()
        panel._finished(TaskFinished("download-id", "CANCELLED"))
        assert panel._status.text() == "Update download cancelled."
        assert panel._progress.isHidden()
        assert panel._download.isEnabled()
        assert panel._install.isHidden()
        install.assert_not_called()
        panel.dispose()


def test_install_rechecks_support_after_confirmation(qtbot, tmp_path):
    panel, _, install, _ = make_panel(qtbot, tmp_path)
    release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
    panel._staged = StagedUpdate(release, tmp_path / "setup.exe")
    with patch.object(ui, "install_supported", side_effect=[True, False]), patch.object(
        ui, "ask_action", return_value=True
    ):
        panel._install_update()
    install.assert_not_called()
    panel.dispose()


def test_startup_check_and_download_share_manual_state(qtbot, tmp_path):
    with patch.object(ui, "install_supported", return_value=True):
        panel, tasks, install, _ = make_panel(qtbot, tmp_path)
        available = Mock()
        ready = Mock()
        panel.startup_update_available.connect(available)
        panel.startup_update_ready.connect(ready)
        panel.start_startup_check()
        panel.start_startup_check()
        panel._start_check()
        tasks.submit.assert_called_once_with("Check for Xenon updates", ui.check_for_update)
        release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
        tasks.get.return_value.result = release
        panel._finished(TaskFinished("check-id", "COMPLETED"))
        available.assert_called_once_with(release)
        assert panel._download.isEnabled()
        install.assert_not_called()

        tasks.submit.return_value.id = "download-id"
        panel.start_startup_download(release)
        panel._start_download()
        assert tasks.submit.call_count == 2
        staged = StagedUpdate(release, tmp_path / "setup.exe")
        tasks.get.return_value.result = staged
        panel._finished(TaskFinished("download-id", "COMPLETED"))
        ready.assert_called_once_with(staged)
        install.assert_not_called()
        panel.dispose()


def test_startup_check_failure_or_current_never_prompts(qtbot, tmp_path):
    for status in ("FAILED", "CANCELLED", "COMPLETED"):
        panel, tasks, install, _ = make_panel(qtbot, tmp_path)
        available = Mock()
        panel.startup_update_available.connect(available)
        panel.start_startup_check()
        tasks.get.return_value.result = None
        panel._finished(TaskFinished("check-id", status))
        available.assert_not_called()
        install.assert_not_called()
        panel.dispose()


def test_manual_check_does_not_trigger_startup_prompt(qtbot, tmp_path):
    panel, tasks, _, _ = make_panel(qtbot, tmp_path)
    available = Mock()
    panel.startup_update_available.connect(available)
    panel._start_check()
    panel.start_startup_check()
    tasks.get.return_value.result = Release("99.1.2", "setup.exe", "url", 1, "a" * 64)
    panel._finished(TaskFinished("check-id", "COMPLETED"))
    available.assert_not_called()
    tasks.submit.assert_called_once()
    panel.dispose()

def test_startup_download_progress_and_failure_are_shared(qtbot, tmp_path):
    with patch.object(ui, "install_supported", return_value=True):
        panel, tasks, install, _ = make_panel(qtbot, tmp_path)
        progress = Mock()
        failed = Mock()
        panel.startup_download_progress.connect(progress)
        panel.startup_download_failed.connect(failed)
        panel.start_startup_check()
        release = Release("99.1.2", "setup.exe", "url", 2048, "a" * 64)
        tasks.get.return_value.result = release
        panel._finished(TaskFinished("check-id", "COMPLETED"))
        tasks.submit.return_value.id = "download-id"
        assert panel.start_startup_download(release)
        panel._progress_changed(TaskProgressChanged("other-task", 80))
        progress.assert_not_called()
        panel._progress_changed(TaskProgressChanged("download-id", 45))
        progress.assert_called_once_with(45.0)
        assert panel.cancel_startup_download()
        tasks.request_cancellation.assert_called_once_with("download-id")
        panel._finished(TaskFinished("download-id", "CANCELLED"))
        failed.assert_called_once_with("Update download cancelled.")
        assert not panel.cancel_startup_download()
        install.assert_not_called()
        panel.dispose()
