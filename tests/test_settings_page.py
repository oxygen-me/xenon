from pathlib import Path
from unittest.mock import Mock

import pytest

from xenon.shared.errors import ConfigurationError
from xenon.shared.events.bus import EventBus
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import SettingsStore
from xenon.application.dependencies.availability import FFmpegAvailability, YtDlpAvailability
from xenon.features.settings.presentation.page import SettingsPage
from xenon.features.settings.application.service import SettingsService


@pytest.fixture
def context(qtbot):
    store = Mock(spec=SettingsStore)
    store.load.return_value = ApplicationSettings()
    service = SettingsService(store)
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()))
    qtbot.addWidget(page)
    yield page, service, store
    page.dispose()


def test_save_pending(context):
    page, service, store = context
    page._ffmpeg_path.setText(r'C:\Tools')
    page._save_button.click()
    assert service.saved.ffmpeg_directory == Path(r'C:\Tools')
    assert service.active == ApplicationSettings()
    assert 'Restart required' in page._notice.text()
    store.save.assert_called_once_with(service.saved)


def test_defaults_and_revert_do_not_save(context):
    page, service, store = context
    page._ffmpeg_path.setText(r'C:\Tools')
    page._defaults_button.click()
    assert not page._ffmpeg_path.text()
    page._ytdlp_path.setText(r'C:\Tools\yt-dlp.exe')
    page._revert_button.click()
    assert not page._ytdlp_path.text()
    store.save.assert_not_called()


def test_failed_save(context):
    page, service, store = context
    store.save.side_effect = ConfigurationError('save failed')
    page._ffmpeg_path.setText(r'C:\Tools')
    page._save_button.click()
    assert page._feedback.text() == 'save failed'
    assert service.saved == service.active
    assert page._ffmpeg_path.text() == r'C:\Tools'


def test_dispose(context):
    page, _, _ = context
    page.dispose()
    assert all(not subscription.active for subscription in page._subscriptions)


def test_recover_invalid_settings(qtbot, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / "settings.json"
    path.write_bytes(b"broken")
    service = SettingsService(SettingsStore(path))
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()))
    qtbot.addWidget(page)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    page._recover_button.click()
    assert service.startup_error is None
    assert service.active == service.saved == ApplicationSettings()
    assert SettingsStore(path).load() == ApplicationSettings()
    assert "Settings recovered" in page._feedback.text()
    backup, = tmp_path.glob("*.bak")
    assert backup.read_bytes() == b"broken"
    assert page._recover_button.isHidden()
    page.dispose()


def test_update_uses_managed_replacement_task(context, tmp_path, monkeypatch, qtbot):
    from PySide6.QtWidgets import QMessageBox
    from xenon.infrastructure.dependencies.installer import stage_update

    _, service, _ = context
    root = tmp_path / "tools"
    (root / "yt-dlp").mkdir(parents=True)
    manager = Mock()
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()), task_manager=manager, tools_root=root)
    qtbot.addWidget(page)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    _, install_button, update_button = page._managed_controls["yt-dlp"]
    assert not install_button.isEnabled()
    assert update_button.isEnabled()
    update_button.click()
    manager.submit.assert_called_once_with("Update / repair yt-dlp", stage_update, root, "yt-dlp")
    assert not update_button.isEnabled()
    page.dispose()


@pytest.mark.parametrize('status,error,message', [
    ('COMPLETED', None, 'Installation complete'),
    ('CANCELLED', None, 'Installation cancelled'),
    ('FAILED', 'Network error', 'Network error'),
])
def test_managed_install_progress_and_terminal_state(
    context, tmp_path, monkeypatch, qtbot, status, error, message
):
    from PySide6.QtWidgets import QMessageBox
    from xenon.shared.events.types import TaskDetailChanged, TaskFinished, TaskProgressChanged, TaskStateChanged
    from xenon.shared.tasks.models import Task

    _, service, _ = context
    bus = EventBus()
    manager = Mock()
    task = Task('Install ffmpeg')
    manager.submit.return_value = task
    page = SettingsPage(
        service, bus, Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), task_manager=manager,
        tools_root=tmp_path / 'tools',
    )
    qtbot.addWidget(page)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    _, install_button, update_button = page._managed_controls['ffmpeg']
    install_button.click()
    assert not page._install_progress_bar.isHidden()
    assert page._install_progress_bar.maximum() == 0
    assert not install_button.isEnabled()

    bus.publish(TaskDetailChanged('other', 'Unrelated'))
    assert 'Unrelated' not in page._install_detail_label.text()
    bus.publish(TaskProgressChanged('other', 99))
    assert page._install_progress_bar.maximum() == 0
    bus.publish(TaskDetailChanged(task.id, 'Downloading: 10 MiB'))
    bus.publish(TaskProgressChanged(task.id, 25))
    assert page._install_detail_label.text() == 'Downloading: 10 MiB'
    assert page._install_progress_bar.value() == 25

    if status == 'CANCELLED':
        page._cancel_install_button.click()
        manager.request_cancellation.assert_called_once_with(task.id)
        assert not page._cancel_install_button.isEnabled()
        bus.publish(TaskStateChanged(task.id, 'RUNNING', 'CANCELLING'))
        bus.publish(TaskDetailChanged(task.id, 'Downloading again'))
        assert 'Cancelling' in page._install_detail_label.text()

    if status == 'COMPLETED':
        (tmp_path / 'tools' / 'ffmpeg').mkdir(parents=True)
    bus.publish(TaskFinished(task.id, status, error))
    assert page._install_progress_bar.isHidden()
    assert page._cancel_install_button.isHidden()
    assert install_button.isEnabled() == (status != 'COMPLETED')
    assert update_button.isEnabled() == (status == 'COMPLETED')
    assert message in page._feedback.text()
    page.dispose()


def test_theme_switch_persists_without_saving_dependency_edits(context, tmp_path, qtbot):
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.shared.appearance import Theme

    _, service, dependency_store = context
    appearance = AppearanceService(AppearanceStore(tmp_path / 'appearance.json'))
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), appearance_service=appearance,
    )
    qtbot.addWidget(page)
    changed = []
    page.theme_changed.connect(changed.append)
    page._ffmpeg_path.setText(r'C:\Tools')
    page._theme_combo.setCurrentIndex(page._theme_combo.findData(Theme.LIGHT.value))
    assert changed == [Theme.LIGHT]
    assert appearance.theme == Theme.LIGHT
    assert AppearanceStore(tmp_path / 'appearance.json').load() == Theme.LIGHT
    assert page._ffmpeg_path.text() == r'C:\Tools'
    dependency_store.save.assert_not_called()
    assert not service.restart_required
    page._revert_button.click()
    assert page._theme_combo.currentData() == Theme.LIGHT.value
    page.dispose()


def test_theme_switch_failed_write_restores_selection(context, qtbot):
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.shared.appearance import Theme

    _, service, _ = context
    store = Mock(spec=AppearanceStore)
    store.load.return_value = Theme.DARK
    store.save.side_effect = ConfigurationError('Unable to save appearance.')
    appearance = AppearanceService(store)
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), appearance_service=appearance,
    )
    qtbot.addWidget(page)
    changed = []
    page.theme_changed.connect(changed.append)
    page._theme_combo.setCurrentIndex(page._theme_combo.findData(Theme.LIGHT.value))
    assert appearance.theme == Theme.DARK
    assert page._theme_combo.currentData() == Theme.DARK.value
    assert not page._theme_feedback.isHidden()
    assert 'Unable to save appearance' in page._theme_feedback.text()
    assert changed == []
    page.dispose()
