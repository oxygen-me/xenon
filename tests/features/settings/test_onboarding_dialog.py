"""Setup choices stay a draft until explicit completion or skip."""

from pathlib import Path

from PySide6.QtWidgets import QDialog

from xenon.application.startup.onboarding_session import OnboardingSession
from xenon.features.settings.persistence.store import SettingsStore, AppearanceStore
from xenon.features.settings.presentation.onboarding import OnboardingDialog
from xenon.shared.appearance import AppearancePreferences, Theme
from xenon.features.settings.domain.models import ApplicationSettings


def make_dialog(qtbot, root):
    dialog = OnboardingDialog(OnboardingSession.load(root))
    qtbot.addWidget(dialog)
    dialog.show()
    return dialog


def test_accept_onboarding(qtbot, tmp_path):
    dialog = make_dialog(qtbot, tmp_path)
    dialog._theme.setCurrentIndex(dialog._theme.findData(Theme.LIGHT.value))
    dialog._paths["download_directory"].setText(r"C:\Media")
    dialog.primary.click()
    assert dialog._step == 1
    assert not any(choice.isChecked() for choice in dialog._tool_choices.values())
    dialog._tool_choices["ffmpeg"].setChecked(True)
    dialog._back.click()
    assert not (tmp_path / "settings.json").exists()
    assert dialog._paths["download_directory"].text() == r"C:\Media"
    dialog.primary.click()
    dialog.primary.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.tools == ("ffmpeg",)
    assert SettingsStore(tmp_path / "settings.json").load().directories.download_directory == Path(r"C:\Media")
    assert AppearanceStore(tmp_path / "appearance.json").load() == AppearancePreferences(Theme.LIGHT)
    assert OnboardingSession.load(tmp_path) is None
    assert not (tmp_path / "tools").exists()


def test_skip_discards_draft(qtbot, tmp_path):
    dialog = make_dialog(qtbot, tmp_path)
    dialog._paths["download_directory"].setText(r"C:\Media")
    dialog.primary.click()
    dialog._tool_choices["ffmpeg"].setChecked(True)
    dialog.secondary.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert dialog.tools == ()
    assert not (tmp_path / "settings.json").exists()
    assert OnboardingSession.load(tmp_path) is None


def test_dismiss_does_not_complete(qtbot, tmp_path):
    dialog = make_dialog(qtbot, tmp_path)
    dialog.reject()
    assert dialog.result() == QDialog.DialogCode.Rejected
    assert OnboardingSession.load(tmp_path) is not None
    assert not list(tmp_path.iterdir())


def test_invalid_directory_blocks_continue(qtbot, tmp_path):
    dialog = make_dialog(qtbot, tmp_path)
    dialog._paths["export_directory"].setText("relative")
    dialog.primary.click()
    assert dialog._step == 0
    assert not dialog._feedback.isHidden()
    assert not (tmp_path / "onboarding.json").exists()


def test_custom_tools_are_not_selected_for_install(qtbot, tmp_path):
    SettingsStore(tmp_path / "settings.json").save(
        ApplicationSettings(ffmpeg_directory=Path(r"C:\Tools"))
    )
    dialog = make_dialog(qtbot, tmp_path)
    dialog.primary.click()
    assert not dialog._tool_choices["ffmpeg"].isEnabled()
    assert not dialog._tool_choices["ffmpeg"].isChecked()
    assert dialog._tool_choices["yt-dlp"].isEnabled()
    dialog.primary.click()
    assert SettingsStore(tmp_path / "settings.json").load().ffmpeg_directory == Path(r"C:\Tools")


def test_invalid_preferences_are_protected_in_dialog(qtbot, tmp_path):
    (tmp_path / "settings.json").write_bytes(b"invalid")
    (tmp_path / "appearance.json").write_bytes(b"invalid")
    dialog = make_dialog(qtbot, tmp_path)
    assert not dialog._theme.isEnabled()
    assert not dialog._paths["download_directory"].isEnabled()
    dialog.primary.click()
    assert not dialog._reset_limits.isEnabled()
    assert all(not choice.isEnabled() for choice in dialog._tool_choices.values())
    dialog.primary.click()
    assert dialog.result() == QDialog.DialogCode.Accepted
    assert (tmp_path / "settings.json").read_bytes() == b"invalid"
    assert (tmp_path / "appearance.json").read_bytes() == b"invalid"


def test_live_preview_and_skip_restore_appearance(qtbot, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QColorDialog
    from xenon.gui.theme.stylesheet import apply_styles, current_theme, ACCENT_PROPERTY

    app = QApplication.instance()
    original = AppearancePreferences(Theme.DARK)
    apply_styles(app, original.theme, original.accent)
    dialog = make_dialog(qtbot, tmp_path)
    assert dialog._accent_reset.isHidden()
    assert "Change" in dialog._accent_button.text()
    dialog._theme.setCurrentIndex(dialog._theme.findData(Theme.LIGHT.value))
    assert current_theme() is Theme.LIGHT
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#9147FF"))
    dialog._accent_button.click()
    assert app.property(ACCENT_PROPERTY) == "#9147FF"
    assert not dialog._accent_reset.isHidden()
    assert "#9147FF" in dialog._accent_button.text()
    dialog._accent_reset.click()
    assert app.property(ACCENT_PROPERTY) is None
    assert dialog._accent_reset.isHidden()
    assert current_theme() is Theme.LIGHT
    assert not (tmp_path / "appearance.json").exists()
    dialog.primary.click()
    assert current_theme() is Theme.LIGHT
    dialog.secondary.click()
    assert current_theme() is Theme.DARK
    assert not (tmp_path / "appearance.json").exists()


def test_dismissing_setup_restores_theme_and_accent(qtbot, tmp_path, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QApplication, QColorDialog
    from xenon.gui.theme.stylesheet import apply_styles, current_theme, ACCENT_PROPERTY

    app = QApplication.instance()
    AppearanceStore(tmp_path / "appearance.json").save(AppearancePreferences(Theme.LIGHT, "#4477AA"))
    apply_styles(app, Theme.LIGHT, "#4477AA")
    try:
        dialog = make_dialog(qtbot, tmp_path)
        dialog._theme.setCurrentIndex(dialog._theme.findData(Theme.DARK.value))
        monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#AA7744"))
        dialog._accent_button.click()
        assert current_theme() is Theme.DARK
        assert app.property(ACCENT_PROPERTY) == "#AA7744"
        dialog.reject()
        assert current_theme() is Theme.LIGHT
        assert app.property(ACCENT_PROPERTY) == "#4477AA"
        assert AppearanceStore(tmp_path / "appearance.json").load() == AppearancePreferences(Theme.LIGHT, "#4477AA")
    finally:
        apply_styles(app, Theme.DARK)


def _mock_recommendation(monkeypatch):
    from xenon.application.startup import onboarding_session
    from xenon.features.settings.application.recommendations import SchedulingRecommendation
    from xenon.shared.tasks.recommendations import GIB, HardwareCapacity, recommend_scheduling

    capacity = HardwareCapacity(16, 30 * GIB)
    recommendation = SchedulingRecommendation(capacity, recommend_scheduling(capacity))
    monkeypatch.setattr(onboarding_session, "read_scheduling_recommendation", lambda: recommendation)
    return recommendation.preferences


def test_fresh_setup_suggests_hardware_limits(qtbot, tmp_path, monkeypatch):
    recommended = _mock_recommendation(monkeypatch)
    dialog = make_dialog(qtbot, tmp_path)
    dialog.primary.click()
    assert dialog._reset_limits.isChecked()
    assert "6 downloads, 3 processing jobs" in dialog._reset_limits.text()
    assert not (tmp_path / "settings.json").exists()
    dialog.primary.click()
    assert SettingsStore(tmp_path / "settings.json").load().scheduling == recommended


def test_upgrade_keeps_existing_limits_unless_selected(qtbot, tmp_path, monkeypatch):
    from xenon.shared.tasks.preferences import SchedulingPreferences

    _mock_recommendation(monkeypatch)
    store = SettingsStore(tmp_path / "settings.json")
    existing = SchedulingPreferences(max_concurrent_downloads=8, max_concurrent_processing=4)
    store.save(ApplicationSettings(scheduling=existing))
    dialog = make_dialog(qtbot, tmp_path)
    dialog.primary.click()
    assert not dialog._reset_limits.isChecked()
    dialog.primary.click()
    assert store.load().scheduling == existing


def test_upgrade_can_select_recommended_limits(qtbot, tmp_path, monkeypatch):
    recommended = _mock_recommendation(monkeypatch)
    store = SettingsStore(tmp_path / "settings.json")
    store.save(ApplicationSettings())
    dialog = make_dialog(qtbot, tmp_path)
    dialog.primary.click()
    assert not dialog._reset_limits.isChecked()
    dialog._reset_limits.setChecked(True)
    dialog.primary.click()
    assert store.load().scheduling == recommended
