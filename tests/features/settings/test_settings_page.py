from pathlib import Path
from unittest.mock import Mock

from PySide6.QtWidgets import QMessageBox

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
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()), request_restart=Mock())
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
    assert not page._restart_button.isHidden()
    assert page._restart_button.isEnabled()
    store.save.assert_called_once_with(service.saved)


def test_restart_button_tracks_saved_changes_and_confirmation(context, monkeypatch):
    page, service, store = context
    callback = page._request_restart
    assert page._restart_button.isHidden()
    page._ffmpeg_path.setText(r'C:\Tools')
    assert page._restart_button.isHidden()
    page.save()
    assert not page._restart_button.isHidden()
    assert page._restart_button.isEnabled()

    page._ffmpeg_path.clear()
    assert not page._restart_button.isHidden()
    assert not page._restart_button.isEnabled()
    page.revert()
    assert page._restart_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    page._restart_button.click()
    callback.assert_not_called()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    page._restart_button.click()
    callback.assert_called_once_with()

    page.restore_defaults()
    page.save()
    assert not service.restart_required
    assert page._restart_button.isHidden()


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

    path = tmp_path / "settings.json"
    path.write_bytes(b"broken")
    service = SettingsService(SettingsStore(path))
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()), request_restart=Mock())
    qtbot.addWidget(page)
    assert page._restart_button.isHidden()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    assert not page._save_button.isEnabled()
    assert not page._recover_button.isHidden()
    field = page._scheduling_fields["max_concurrent_downloads"]
    field.setValue(4)
    assert not page._save_scheduling_button.isEnabled()
    page._recover_button.click()
    assert field.value() == 2
    field.setValue(4)
    assert page._save_scheduling_button.isEnabled()
    assert service.startup_error is None
    assert service.active == service.saved == ApplicationSettings()
    assert SettingsStore(path).load() == ApplicationSettings()
    assert "Settings recovered" in page._feedback.text()
    backup, = tmp_path.glob("*.bak")
    assert backup.read_bytes() == b"broken"
    assert page._recover_button.isHidden()
    assert page._save_button.isEnabled()
    page.dispose()


def test_update_uses_managed_replacement_task(context, tmp_path, monkeypatch, qtbot):
    from xenon.infrastructure.dependencies.installer import stage_update

    _, service, _ = context
    root = tmp_path / "tools"
    (root / "yt-dlp").mkdir(parents=True)
    manager = Mock()
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()), task_manager=manager, tools_root=root)
    qtbot.addWidget(page)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    controls = page._managed_controls["yt-dlp"]
    install_button, update_button = controls.install, controls.update
    assert not install_button.isEnabled()
    assert install_button.isHidden()
    assert update_button.isEnabled()
    assert not update_button.isHidden()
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
        tools_root=tmp_path / 'tools', request_restart=Mock(),
    )
    qtbot.addWidget(page)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    controls = page._managed_controls['ffmpeg']
    install_button, update_button = controls.install, controls.update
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
    assert message in page._install_feedback.text()
    assert not page._install_feedback.isHidden()
    assert page._install_target.text() == "FFmpeg / FFprobe"
    assert page._restart_button.isHidden() == (status != "COMPLETED")
    assert page._restart_button.isEnabled() == (status == "COMPLETED")
    page.dispose()


def test_theme_switch_persists_without_saving_dependency_edits(context, tmp_path, qtbot):
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.shared.appearance import AppearancePreferences, Theme

    _, service, dependency_store = context
    appearance = AppearanceService(AppearanceStore(tmp_path / 'appearance.json'))
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), appearance_service=appearance, request_restart=Mock(),
    )
    qtbot.addWidget(page)
    changed = []
    page.appearance_changed.connect(changed.append)
    page._ffmpeg_path.setText(r'C:\Tools')
    page._theme_combo.setCurrentIndex(page._theme_combo.findData(Theme.LIGHT.value))
    assert changed == [AppearancePreferences(Theme.LIGHT)]
    assert appearance.theme == Theme.LIGHT
    assert AppearanceStore(tmp_path / 'appearance.json').load() == AppearancePreferences(Theme.LIGHT)
    assert page._ffmpeg_path.text() == r'C:\Tools'
    dependency_store.save.assert_not_called()
    assert not service.restart_required
    assert page._restart_button.isHidden()
    page._revert_button.click()
    assert page._theme_combo.currentData() == Theme.LIGHT.value
    page.dispose()


def test_theme_switch_failed_write_restores_selection(context, qtbot):
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.shared.appearance import AppearancePreferences, Theme

    _, service, _ = context
    store = Mock(spec=AppearanceStore)
    store.load.return_value = AppearancePreferences()
    store.save.side_effect = ConfigurationError('Unable to save appearance.')
    appearance = AppearanceService(store)
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), appearance_service=appearance,
    )
    qtbot.addWidget(page)
    changed = []
    page.appearance_changed.connect(changed.append)
    page._theme_combo.setCurrentIndex(page._theme_combo.findData(Theme.LIGHT.value))
    assert appearance.theme == Theme.DARK
    assert page._theme_combo.currentData() == Theme.DARK.value
    assert not page._theme_feedback.isHidden()
    assert 'Unable to save appearance' in page._theme_feedback.text()
    assert changed == []
    page.dispose()



def test_path_disclosure_preserves_draft_and_distinguishes_saved(context):
    page, service, store = context
    assert page._path_editor.isHidden()
    assert page._notice.isHidden()
    assert page._draft_notice.isHidden()
    assert "Automatic discovery" in page._path_summary.text()
    page._paths_toggle.click()
    assert not page._path_editor.isHidden()
    page._ffmpeg_path.setText(r"C:\Tools")
    assert not page._draft_notice.isHidden()
    page._paths_toggle.click()
    assert page._path_editor.isHidden()
    assert not page._draft_notice.isHidden()
    store.save.assert_not_called()
    page._paths_toggle.click()
    page._save_button.click()
    assert page._draft_notice.isHidden()
    assert "Restart required" in page._notice.text()
    assert "Running configuration" in page._active.text()
    assert "Saved for next restart" in page._active.text()
    assert str(service.saved.ffmpeg_directory) in page._active.text()
    assert "Custom path" in page._path_summary.text()
    page._defaults_button.click()
    assert not page._draft_notice.isHidden()
    assert service.saved.ffmpeg_directory is not None
    page._revert_button.click()
    assert page._draft_notice.isHidden()


def test_tools_status_and_recheck(context, qtbot, tmp_path):
    from xenon.application.dependencies.availability import ToolAvailabilityStatus
    from xenon.infrastructure.dependencies.ytdlp.locator import YtDlpInstallation

    _, service, _ = context
    ffmpeg = Mock(availability=FFmpegAvailability(ToolAvailabilityStatus.CHECKING))
    installation = YtDlpInstallation(tmp_path / "yt-dlp.exe", "2026.12.01", "path")
    ytdlp = Mock(availability=YtDlpAvailability(ToolAvailabilityStatus.AVAILABLE, installation))
    page = SettingsPage(service, EventBus(), ffmpeg, ytdlp)
    qtbot.addWidget(page)
    assert page._ffmpeg_status.text() == "Checking"
    assert page._ytdlp_status.text() == "Ready"
    assert page._ytdlp_status.property("textRole") == "success"
    details = page._tool_rows["yt-dlp"][2]
    assert "System PATH" in details.text()
    assert str(installation.executable_path) in details.text()
    page._check_tools_button.click()
    ffmpeg.refresh.assert_not_called()
    ytdlp.refresh.assert_called_once()
    ytdlp.availability = YtDlpAvailability(ToolAvailabilityStatus.CHECKING)
    page._availability_changed()
    assert not page._check_tools_button.isEnabled()
    page.dispose()


def test_pending_replacement_has_no_install_action(context, qtbot, tmp_path, monkeypatch):
    from xenon.application.dependencies import catalogue
    from xenon.application.dependencies.availability import ToolAvailabilityStatus
    from xenon.infrastructure.dependencies.ytdlp.locator import YtDlpInstallation
    from xenon.shared.dependencies import ManagedDependencyState, ManagedRecordState
    _, service, _ = context
    active = YtDlpInstallation(tmp_path / "external" / "yt-dlp.exe", "2026.12.01", "configured")

    def managed_snapshot(root, tool):
        return ManagedDependencyState(
            installed=True, record=ManagedRecordState.RECORDED, recorded_version="2026.11.01",
            files_complete=True, replacement_pending=True, staged_version="2026.12.31",
        ) if tool == "yt-dlp" else ManagedDependencyState()

    monkeypatch.setattr(catalogue, "managed_snapshot", managed_snapshot)
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability(ToolAvailabilityStatus.AVAILABLE, active)),
        task_manager=Mock(), tools_root=tmp_path,
        request_restart=Mock(),
    )
    qtbot.addWidget(page)
    controls = page._managed_controls["yt-dlp"]
    label, install_button, update_button = controls.status, controls.install, controls.update
    assert "recorded version 2026.11.01" in label.text()
    assert "replacement pending: 2026.12.31" in label.text()
    details = page._tool_rows["yt-dlp"][2].text()
    assert "Configured path · 2026.12.01" in details
    assert str(active.executable_path) in details
    assert label.property("textRole") == "warning"
    assert install_button.isHidden() and update_button.isHidden()
    assert controls.remove.isHidden() and controls.archive_row.isHidden()
    assert not install_button.isEnabled() and not update_button.isEnabled()
    assert "Restart required" in page._notice.text()
    assert not page._restart_button.isHidden()
    assert page._restart_button.isEnabled()
    page.dispose()


def test_dependency_path_controls_preserve_scheduling(context):
    from dataclasses import replace
    from xenon.shared.tasks.preferences import SchedulingPreferences

    page, service, store = context
    preferences = SchedulingPreferences(max_concurrent_downloads=4)
    service.save(replace(service.saved, scheduling=preferences))
    page._ffmpeg_path.setText(r"C:\Tools")
    page.save()
    assert service.saved.scheduling == preferences
    assert service.active.scheduling == preferences
    page.restore_defaults()
    page.save()
    assert service.saved.scheduling == preferences
    assert not service.restart_required


def test_settings_search_keeps_drafts_and_filters_real_controls(context):
    from xenon.features.settings.presentation.catalogue import SettingsCategory

    page, service, store = context
    tasks = next(section for category, section, _, _ in page._sections if category is SettingsCategory.TASKS)
    assert page._current_category is SettingsCategory.TASKS
    assert not tasks.isHidden()
    assert page._paths_section.isHidden()
    field = page._scheduling_fields["max_concurrent_conversions"]
    field.setValue(3)
    page._settings_search.setText("YT-DLP executable")
    assert not page._paths_section.isHidden()
    assert not page._path_editor.isHidden()
    assert tasks.isHidden()
    assert page._tool_sections["ytdlp_tool"].isHidden()
    page._ffmpeg_path.setText(r"C:\Tools")
    page._settings_search.setText("concurrency")
    assert not tasks.isHidden()
    assert page._paths_section.isHidden()
    page._settings_search.setText("no-such-setting")
    assert not page._empty_search.isHidden()
    assert all(section.isHidden() for _, section, _, _ in page._sections)
    page._settings_search.clear()
    assert page._empty_search.isHidden()
    assert not tasks.isHidden()
    assert field.value() == 3
    page._category_buttons[SettingsCategory.DEPENDENCIES].click()
    assert not page._paths_section.isHidden()
    assert page._ffmpeg_path.text() == r"C:\Tools"
    assert service.active == service.saved == ApplicationSettings()
    store.save.assert_not_called()


def test_search_filters_individual_rows(context):
    from xenon.features.settings.presentation.catalogue import SettingsCategory

    page, _, _ = context
    rows = next(rows for category, _, _, rows in page._sections if category is SettingsCategory.TASKS)
    page._settings_search.setText("simultaneous direct")
    assert {key for key, row in rows.items() if not row.isHidden()} == {"max_concurrent_downloads"}
    page._settings_search.setText("yt-dlp managed")
    assert {key for key, row in page._tool_sections.items() if not row.isHidden()} == {"ytdlp_tool"}
    page.show_category(SettingsCategory.TASKS)
    assert all(not row.isHidden() for row in rows.values())
    assert not page._settings_search.text()


def test_scheduling_save_and_revert_are_independent_from_paths(context):
    from xenon.shared.tasks.preferences import SchedulingPreferences, SCHEDULING_MAXIMUMS

    page, service, store = context
    page._ffmpeg_path.setText(r"C:\Tools")
    for key, field in page._scheduling_fields.items():
        assert field.minimum() == 1
        assert field.maximum() == SCHEDULING_MAXIMUMS[key]
    field = page._scheduling_fields["max_concurrent_conversions"]
    field.setValue(4)
    page._scheduling_fields["max_concurrent_processing"].setValue(4)
    assert page._save_scheduling_button.isEnabled()
    assert service.active.scheduling == SchedulingPreferences()
    page._save_scheduling_button.click()
    assert service.active.scheduling == service.saved.scheduling == SchedulingPreferences(
        max_concurrent_conversions=4, max_concurrent_processing=4,
    )
    assert service.saved.ffmpeg_directory is None
    assert page._ffmpeg_path.text() == r"C:\Tools"
    assert not service.restart_required
    store.save.assert_called_once_with(service.saved)

    field.setValue(3)
    page.save()
    assert service.saved.ffmpeg_directory == Path(r"C:\Tools")
    assert field.value() == 3
    assert service.saved.scheduling.max_concurrent_conversions == 4
    assert service.restart_required
    assert not page._restart_button.isEnabled()
    page.revert_scheduling()
    assert field.value() == 4
    assert page._restart_button.isEnabled()
    page.restore_scheduling_defaults()
    assert service.saved.scheduling.max_concurrent_conversions == 4
    assert field.value() == 1
    page.save_scheduling()
    assert service.saved.scheduling == service.active.scheduling == SchedulingPreferences()
    assert service.saved.ffmpeg_directory == Path(r"C:\Tools")
    assert service.restart_required


def test_failed_scheduling_save_keeps_draft(context):
    page, service, store = context
    store.save.side_effect = ConfigurationError("save failed")
    field = page._scheduling_fields["max_concurrent_downloads"]
    field.setValue(4)
    page.save_scheduling()
    assert page._scheduling_feedback.text() == "save failed"
    assert service.saved == service.active == ApplicationSettings()
    assert field.value() == 4
    assert page._save_scheduling_button.isEnabled()


def test_external_scheduling_change_does_not_overwrite_draft(qtbot):
    from dataclasses import replace
    from xenon.shared.tasks.preferences import SchedulingPreferences

    bus = EventBus()
    store = Mock(spec=SettingsStore)
    store.load.return_value = ApplicationSettings()
    service = SettingsService(store, event_bus=bus)
    page = SettingsPage(service, bus, Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()))
    qtbot.addWidget(page)
    try:
        field = page._scheduling_fields["max_concurrent_downloads"]
        service.save(replace(service.saved, scheduling=SchedulingPreferences(max_concurrent_downloads=3)))
        assert field.value() == 3
        field.setValue(4)
        service.save(replace(service.saved, scheduling=SchedulingPreferences(max_concurrent_downloads=5)))
        assert field.value() == 4
        assert "changed elsewhere" in page._scheduling_notice.text()
        assert not page._save_scheduling_button.isEnabled()
        store.save.reset_mock()
        page.save_scheduling()
        store.save.assert_not_called()
        page.revert_scheduling()
        assert field.value() == 5
        assert not page._save_scheduling_button.isEnabled()
    finally:
        page.dispose()


def test_scheduling_save_changes_live_scheduler(qtbot, tmp_path):
    from threading import Event
    from xenon.infrastructure.tasks.qt_manager import TaskManager
    from xenon.shared.tasks.models import TaskStatus
    from xenon.shared.tasks.scheduling import TaskCategory

    bus = EventBus()
    store = SettingsStore(tmp_path / "settings.json")
    service = SettingsService(store, event_bus=bus)
    manager = TaskManager(bus)
    page = SettingsPage(service, bus, Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()))
    qtbot.addWidget(page)
    release = Event()
    entered1, entered2 = Event(), Event()

    def run(context, entered):
        entered.set()
        while not release.wait(0.01):
            context.raise_if_cancelled()
        return "done"

    try:
        first = manager.submit("first", run, entered1, category=TaskCategory.CONVERSION)
        second = manager.submit("second", run, entered2, category=TaskCategory.CONVERSION)
        assert entered1.wait(2)
        assert second.status is TaskStatus.QUEUED
        page._scheduling_fields["max_concurrent_conversions"].setValue(2)
        page._scheduling_fields["max_concurrent_processing"].setValue(2)
        assert second.status is TaskStatus.QUEUED
        page.save_scheduling()
        assert entered2.wait(2)
        assert second.status is TaskStatus.RUNNING
        assert store.load() == service.saved
        page.restore_scheduling_defaults()
        page.save_scheduling()
        third = manager.submit("third", lambda context: "done", category=TaskCategory.CONVERSION)
        assert third.status is TaskStatus.QUEUED
        assert first.status is second.status is TaskStatus.RUNNING
        release.set()
        qtbot.waitUntil(lambda: manager.can_remove(third.id), timeout=5000)
        assert third.status is TaskStatus.COMPLETED
    finally:
        release.set()
        page.dispose()
        assert manager.shutdown(timeout=5000)


def test_updates_category_and_search_reveal_actual_panel(context, qtbot, tmp_path):
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.features.settings.presentation.catalogue import SettingsCategory

    _, service, _ = context
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()),
        appearance_service=AppearanceService(AppearanceStore(tmp_path / "appearance.json")),
        task_manager=Mock(), update_root=tmp_path / "updates", request_update_install=Mock(),
    )
    qtbot.addWidget(page)
    try:
        panel = page.application_updates
        assert panel.isHidden()
        page._settings_search.setText("release page")
        assert not panel.isHidden()
        page._settings_search.clear()
        assert panel.isHidden()
        assert page.show_category("updates")
        assert not panel.isHidden()
        assert page._category_buttons[SettingsCategory.UPDATES].isChecked()
        assert not page.show_category("missing")
    finally:
        page.dispose()


def test_accent_picker_search_cancel_save_theme_and_reset(context, qtbot, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.shared.appearance import AppearancePreferences, Theme

    _, service, store = context
    path = tmp_path / "appearance.json"
    appearance = AppearanceService(AppearanceStore(path))
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()), appearance_service=appearance)
    qtbot.addWidget(page)
    changed = []
    page.appearance_changed.connect(changed.append)
    try:
        page._settings_search.setText("accent palette")
        rows = next(rows for _, _, keys, rows in page._sections if "accent" in keys)
        assert not rows["accent"].isHidden()
        assert rows["theme"].isHidden()
        assert not page._reset_accent_button.isEnabled()

        monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor())
        page._accent_button.click()
        assert not path.exists()
        assert changed == []

        page._ffmpeg_path.setText(r"C:\Tools")
        page._scheduling_fields["max_concurrent_downloads"].setValue(4)
        monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#CC67E3"))
        page._accent_button.click()
        assert changed == [AppearancePreferences(Theme.DARK, "#CC67E3")]
        assert page._accent_button.text() == "#CC67E3"
        assert AppearanceStore(path).load() == appearance.preferences
        assert page._reset_accent_button.isEnabled()
        page._settings_search.clear()
        page._theme_combo.setCurrentIndex(page._theme_combo.findData(Theme.LIGHT.value))
        assert appearance.preferences == AppearancePreferences(Theme.LIGHT, "#CC67E3")
        assert changed[-1] == appearance.preferences
        page._reset_accent_button.click()
        assert appearance.preferences == AppearancePreferences(Theme.LIGHT)
        assert AppearanceStore(path).load() == appearance.preferences
        assert changed[-1] == appearance.preferences
        assert page._accent_button.text() == "Default"
        assert not page._reset_accent_button.isEnabled()
        assert page._ffmpeg_path.text() == r"C:\Tools"
        assert page._scheduling_fields["max_concurrent_downloads"].value() == 4
        store.save.assert_not_called()
    finally:
        page.dispose()


def test_failed_accent_save_keeps_current_swatch_and_does_not_emit(context, qtbot, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog
    from xenon.features.settings.application.service import AppearanceService
    from xenon.features.settings.persistence.store import AppearanceStore
    from xenon.shared.appearance import AppearancePreferences, Theme

    _, service, _ = context
    store = Mock(spec=AppearanceStore)
    store.load.return_value = AppearancePreferences(Theme.DARK, "#123456")
    store.save.side_effect = ConfigurationError("save failed")
    appearance = AppearanceService(store)
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()), appearance_service=appearance)
    qtbot.addWidget(page)
    changed = []
    page.appearance_changed.connect(changed.append)
    try:
        monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#ABCDEF"))
        page._accent_button.click()
        assert appearance.accent == "#123456"
        assert page._accent_button.text() == "#123456"
        assert not page._theme_feedback.isHidden()
        assert "save failed" in page._theme_feedback.text()
        page._reset_accent_button.click()
        assert appearance.accent == "#123456"
        assert page._reset_accent_button.isEnabled()
        assert changed == []
    finally:
        page.dispose()


def test_capability_summary_tracks_selected_tool(context, qtbot, tmp_path):
    from xenon.application.dependencies.availability import ToolAvailabilityStatus
    from xenon.application.dependencies.capability_availability import FFmpegCapabilityAvailability
    from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegInstallation
    from xenon.shared.events.types import FFmpegCapabilitiesChanged
    from xenon.shared.media.capabilities import FFmpegCapabilities, FormatCapability

    _, service, _ = context
    bus = EventBus()
    active = FFmpegInstallation(tmp_path, tmp_path / "ffmpeg.exe", tmp_path / "ffprobe.exe", "managed", "9.1")
    ffmpeg = Mock(availability=FFmpegAvailability(ToolAvailabilityStatus.AVAILABLE, active))
    capabilities = Mock(availability=FFmpegCapabilityAvailability())
    page = SettingsPage(service, bus, ffmpeg, Mock(availability=YtDlpAvailability()),
                        ffmpeg_capabilities=capabilities)
    qtbot.addWidget(page)
    assert "not checked" in page._capability_label.text()
    discovered = FFmpegCapabilities(muxers=(FormatCapability(("mp4",), "MP4"),))
    capabilities.availability = FFmpegCapabilityAvailability(ToolAvailabilityStatus.AVAILABLE, active, discovered)
    bus.publish(FFmpegCapabilitiesChanged())
    assert "1 muxers" in page._capability_label.text()
    assert "9.1" in page._tool_rows["ffmpeg"][2].text()
    ffmpeg.availability = FFmpegAvailability(ToolAvailabilityStatus.UNCHECKED)
    page._availability_changed()
    assert "not confirmed" in page._capability_label.text()
    page._check_tools_button.click()
    capabilities.refresh.assert_called_once()
    page.dispose()



def test_install_revalidates_managed_state_after_confirmation(context, qtbot, tmp_path, monkeypatch):
    _, service, _ = context
    manager = Mock()
    root = tmp_path / "tools"
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()), task_manager=manager, tools_root=root)
    qtbot.addWidget(page)

    def confirm(*args):
        (root / "ffmpeg").mkdir(parents=True)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", confirm)
    controls = page._managed_controls["ffmpeg"]
    install, repair = controls.install, controls.update
    install.click()
    manager.submit.assert_not_called()
    assert "state changed" in page._install_feedback.text()
    assert install.isHidden()
    assert repair.isEnabled()
    page.dispose()



def test_managed_removal_confirmation_and_restart_state(context, qtbot, tmp_path, monkeypatch):
    from xenon.infrastructure.dependencies.installer import stage_remove
    from xenon.shared.events.types import TaskFinished
    from xenon.shared.tasks.context import TaskContext
    from xenon.shared.tasks.models import Task
    from threading import Event

    _, service, _ = context
    manager = Mock()
    bus = EventBus()
    task = Task("Remove yt-dlp")
    manager.submit.return_value = task
    root = tmp_path / "tools"
    managed = root / "yt-dlp"
    managed.mkdir(parents=True)
    (managed / "yt-dlp.exe").write_bytes(b"managed")
    page = SettingsPage(service, bus, Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()), task_manager=manager, tools_root=root,
                        request_restart=Mock())
    qtbot.addWidget(page)
    controls = page._managed_controls["yt-dlp"]
    assert controls.remove.isEnabled()
    assert controls.archive_row.isHidden()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.No)
    controls.remove.click()
    manager.submit.assert_not_called()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    controls.remove.click()
    manager.submit.assert_called_once_with("Remove yt-dlp", stage_remove, root, "yt-dlp")
    assert not controls.remove.isEnabled()
    stage_remove(TaskContext(Event(), Mock()), root, "yt-dlp")
    bus.publish(TaskFinished(task.id, "COMPLETED", None))
    assert "removal pending" in controls.status.text()
    assert controls.remove.isHidden()
    assert controls.install.isHidden()
    assert controls.update.isHidden()
    assert controls.archive_row.isHidden()
    assert "Removal staged" in page._install_feedback.text()
    assert "Restart required" in page._notice.text()
    assert (managed / "yt-dlp.exe").read_bytes() == b"managed"
    page.dispose()


def test_managed_rollback_selects_and_revalidates_copy(context, qtbot, tmp_path, monkeypatch):
    from xenon.infrastructure.dependencies import installer
    from xenon.shared.dependencies import ArchivedDependency
    from xenon.shared.tasks.context import TaskContext
    from threading import Event

    _, service, _ = context
    manager = Mock()
    root = tmp_path / "tools"
    for archive_id, version in (("a" * 32, "v1"), ("b" * 32, "v2")):
        archive = root / f".previous-yt-dlp-{archive_id}"
        archive.mkdir(parents=True)
        (archive / "yt-dlp.exe").write_bytes(version.encode())
        installer._record(archive, "yt-dlp", version, TaskContext(Event(), Mock()))
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()), task_manager=manager, tools_root=root)
    qtbot.addWidget(page)
    controls = page._managed_controls["yt-dlp"]
    assert not controls.archive_row.isHidden()
    assert controls.archive.count() == 2
    assert not controls.install.isHidden()
    assert controls.remove.isHidden()
    selection = ArchivedDependency("a" * 32, "v1")
    controls.archive.setCurrentIndex(next(i for i in range(controls.archive.count()) if controls.archive.itemData(i) == selection))
    page._refresh_managed()
    assert controls.archive.currentData() == selection
    def confirm(*args):
        assert "v1" in args[2]
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", confirm)
    controls.restore.click()
    manager.submit.assert_called_once_with("Restore yt-dlp", installer.stage_rollback, root, "yt-dlp", selection)
    assert not controls.restore.isEnabled()
    assert not controls.archive.isEnabled()
    page.dispose()


def test_rollback_rejects_copy_disappearing_during_confirmation(context, qtbot, tmp_path, monkeypatch):
    from xenon.infrastructure.dependencies import installer
    from xenon.shared.tasks.context import TaskContext
    from threading import Event

    _, service, _ = context
    manager = Mock()
    root = tmp_path / "tools"
    archive = root / (".previous-yt-dlp-" + "a" * 32)
    archive.mkdir(parents=True)
    (archive / "yt-dlp.exe").write_bytes(b"old")
    installer._record(archive, "yt-dlp", "v1", TaskContext(Event(), Mock()))
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()), task_manager=manager, tools_root=root)
    qtbot.addWidget(page)
    controls = page._managed_controls["yt-dlp"]
    def confirm(*args):
        archive.rename(root / "unrelated")
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", confirm)
    controls.restore.click()
    manager.submit.assert_not_called()
    assert "state changed" in page._install_feedback.text() or "no longer available" in page._install_feedback.text()
    assert controls.archive_row.isHidden()
    page.dispose()


def test_directory_settings_keep_other_drafts_and_require_restart(context):
    from xenon.features.settings.domain.models import DirectoryPreferences
    from xenon.features.settings.presentation.catalogue import SettingsCategory

    page, service, store = context
    page._ffmpeg_path.setText(r"C:\Tools")
    page._scheduling_fields["max_concurrent_conversions"].setValue(3)
    page.show_category(SettingsCategory.DIRECTORIES)
    fields = page._directory_fields
    fields["download_directory"].setText(r"D:\Downloads")
    fields["export_directory"].setText(r"E:\Exports")
    assert page._save_directories_button.isEnabled()
    page._settings_search.setText("default export folder")
    rows = next(rows for category, _, _, rows in page._sections if category is SettingsCategory.DIRECTORIES)
    assert rows["download_directory"].isHidden()
    assert not rows["export_directory"].isHidden()
    page._save_directories_button.click()
    assert service.saved.directories == DirectoryPreferences(Path(r"D:\Downloads"), Path(r"E:\Exports"))
    assert service.active.directories == DirectoryPreferences()
    assert service.saved.ffmpeg_directory is None
    assert service.saved.scheduling == ApplicationSettings().scheduling
    assert page._ffmpeg_path.text() == r"C:\Tools"
    assert page._scheduling_fields["max_concurrent_conversions"].value() == 3
    assert not page._restart_button.isEnabled()
    page.revert()
    page.revert_scheduling()
    assert page._restart_button.isEnabled()
    assert not page._directory_active.isHidden()
    assert "System Downloads" in page._directory_active.text()
    page.restore_directory_defaults()
    assert not page._restart_button.isEnabled()
    assert all(not field.text() for field in fields.values())
    page.revert_directories()
    assert page._restart_button.isEnabled()
    assert fields["download_directory"].text() == r"D:\Downloads"
    page.restore_directory_defaults()
    page.save_directories()
    assert not service.restart_required
    assert service.saved.directories == DirectoryPreferences()
    assert store.save.call_count == 2


def test_directory_settings_validation_preserves_saved_config(qtbot, tmp_path):
    from xenon.features.settings.domain.models import DirectoryPreferences

    service = SettingsService(SettingsStore(tmp_path / "settings.json"))
    page = SettingsPage(service, EventBus(), Mock(availability=FFmpegAvailability()),
                        Mock(availability=YtDlpAvailability()))
    qtbot.addWidget(page)
    page._directory_fields["export_directory"].setText("relative")
    page.save_directories()
    assert "absolute local output directory" in page._directory_feedback.text()
    assert service.saved.directories == DirectoryPreferences()
    assert not (tmp_path / "settings.json").exists()
    page.dispose()


def test_onboarding_tools_are_sequential_and_do_not_reprompt(context, tmp_path, monkeypatch, qtbot):
    from xenon.shared.events.types import TaskFinished
    from xenon.shared.tasks.models import Task

    _, service, _ = context
    bus = EventBus()
    first, second = Task("Install ffmpeg"), Task("Install yt-dlp")
    manager = Mock()
    manager.submit.side_effect = [first, second]
    page = SettingsPage(
        service, bus, Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), task_manager=manager,
        tools_root=tmp_path / "tools", request_restart=Mock(),
    )
    qtbot.addWidget(page)
    confirm = Mock(side_effect=AssertionError("Unexpected extra confirmation"))
    monkeypatch.setattr(QMessageBox, "question", confirm)
    page.begin_onboarding_installs(("ffmpeg", "yt-dlp"))
    assert page._install_id == first.id
    assert manager.submit.call_count == 1
    bus.publish(TaskFinished(first.id, "COMPLETED", None))
    assert page._install_id == second.id
    assert manager.submit.call_count == 2
    bus.publish(TaskFinished(second.id, "FAILED", "Network error"))
    assert page._install_id is None
    assert "FFmpeg / FFprobe: Installation complete" in page._install_feedback.message
    assert "yt-dlp: Network error" in page._install_feedback.message
    assert page._restart_button.isEnabled()
    confirm.assert_not_called()
    page.dispose()


def test_onboarding_cancellation_skips_remaining_installs(context, tmp_path, qtbot):
    from xenon.shared.events.types import TaskFinished
    from xenon.shared.tasks.models import Task

    _, service, _ = context
    bus = EventBus()
    task = Task("Install ffmpeg")
    manager = Mock()
    manager.submit.return_value = task
    page = SettingsPage(
        service, bus, Mock(availability=FFmpegAvailability()),
        Mock(availability=YtDlpAvailability()), task_manager=manager,
        tools_root=tmp_path / "tools", request_restart=Mock(),
    )
    qtbot.addWidget(page)
    page.begin_onboarding_installs(("ffmpeg", "yt-dlp"))
    bus.publish(TaskFinished(task.id, "CANCELLED", None))
    assert page._install_id is None
    assert manager.submit.call_count == 1
    assert "Remaining setup installations skipped." in page._install_feedback.message
    page.dispose()


def test_hardware_recommendation_is_an_explicit_scheduling_draft(context, qtbot, monkeypatch):
    from xenon.features.settings.application.recommendations import SchedulingRecommendation
    from xenon.features.settings.presentation import page as presentation
    from xenon.shared.tasks.preferences import SchedulingPreferences
    from xenon.shared.tasks.recommendations import GIB, HardwareCapacity, recommend_scheduling

    _, service, store = context
    capacity = HardwareCapacity(16, 30 * GIB)
    recommendation = SchedulingRecommendation(capacity, recommend_scheduling(capacity))
    monkeypatch.setattr(presentation, "read_scheduling_recommendation", lambda: recommendation)
    page = SettingsPage(
        service, EventBus(), Mock(availability=FFmpegAvailability()), Mock(availability=YtDlpAvailability()),
    )
    qtbot.addWidget(page)
    page._settings_search.setText("recommended hardware")
    assert page._recommended_scheduling_button.isEnabled()
    page._ffmpeg_path.setText(r"C:\Tools")
    page._recommended_scheduling_button.click()
    assert page._scheduling_value() == recommendation.preferences
    assert service.saved.scheduling == SchedulingPreferences()
    store.save.assert_not_called()
    assert not page._recommended_scheduling_button.isEnabled()
    page._revert_scheduling_button.click()
    assert page._scheduling_value() == SchedulingPreferences()
    page._recommended_scheduling_button.click()
    page._save_scheduling_button.click()
    assert service.active.scheduling == service.saved.scheduling == recommendation.preferences
    assert service.saved.ffmpeg_directory is None
    assert page._ffmpeg_path.text() == r"C:\Tools"
    page._defaults_scheduling_button.click()
    assert page._scheduling_value() == SchedulingPreferences()
    assert service.active.scheduling == recommendation.preferences
    page.dispose()
    assert not page._recommended_scheduling_button.isEnabled()
