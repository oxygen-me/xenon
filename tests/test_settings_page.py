from pathlib import Path
from unittest.mock import Mock

import pytest

from xenon.core.errors import ConfigurationError
from xenon.core.events import EventBus
from xenon.core.settings import ApplicationSettings
from xenon.core.settings_persistence import SettingsStore
from xenon.core.tool_availability import FFmpegAvailability, YtDlpAvailability
from xenon.gui.pages.settings import SettingsPage
from xenon.services.settings import SettingsService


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
    from xenon.tools.installer import stage_update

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
