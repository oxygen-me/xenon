"""Startup artwork, stage-driven progress, and non-interactive lifecycle."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from xenon.gui.components import startup_splash
from xenon.gui.components.startup_splash import (
    StartupSplash, StartupStage, SPLASH_WIDTH, SPLASH_HEIGHT,
)
from xenon.gui.theme.stylesheet import apply_styles, current_theme, ACCENT_PROPERTY
from xenon.shared.appearance import Theme


def test_artwork_loads_and_crops_without_distortion(qtbot):
    splash = StartupSplash()
    qtbot.addWidget(splash)
    assert splash.width() == SPLASH_WIDTH
    assert splash.height() == SPLASH_HEIGHT
    assert not splash._artwork.isNull()
    assert splash._wordmark.isValid()
    width, height = splash._artwork.width(), splash._artwork.height()
    crop = startup_splash._cover_rect(width, height)
    assert abs(crop.width() / crop.height() - SPLASH_WIDTH / SPLASH_HEIGHT) < 0.000001
    assert crop.width() <= width and crop.height() <= height
    assert abs(crop.center().x() - width / 2) < 0.000001
    assert abs(crop.center().y() - height / 2) < 0.000001


def test_stages_show_pause_resume_and_finish(qtbot):
    splash = StartupSplash()
    qtbot.addWidget(splash)
    assert not splash.isVisible()
    splash.show_stage(StartupStage.RECOVER_DEPENDENCIES)
    assert splash.isVisible()
    assert splash.completed_stages == 0
    assert splash.stage_count == 8
    assert "dependencies" in splash.status
    assert splash.focusPolicy() == Qt.FocusPolicy.NoFocus
    assert splash.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    splash.pause()
    assert not splash.isVisible()
    splash.show_stage(StartupStage.LOAD_PREFERENCES)
    assert splash.isVisible()
    assert splash.completed_stages == 1
    splash.show_stage(StartupStage.BUILD_WORKSPACE)
    assert splash.completed_stages == 6
    assert "workspace" in splash.status
    splash.finish()
    assert not splash.isVisible()
    splash.finish()
    splash.show_stage(StartupStage.START_LAUNCH_SERVER)
    assert not splash.isVisible()


def test_splash_remains_dark_under_light_theme(qtbot):
    app = QApplication.instance()
    previous_theme, previous_accent = current_theme(), app.property(ACCENT_PROPERTY)
    try:
        apply_styles(app, Theme.DARK)
        splash = StartupSplash()
        qtbot.addWidget(splash)
        splash.show_stage(StartupStage.OPEN_LIBRARY)
        dark = splash.grab().toImage()
        apply_styles(app, Theme.LIGHT, "#D040B0")
        splash.repaint()
        light = splash.grab().toImage()
        assert dark == light
        splash.pause()
    finally:
        apply_styles(app, previous_theme, previous_accent)


def test_packaged_artwork_preferred_over_checkout(tmp_path, monkeypatch):
    assets = tmp_path / "xenon" / "assets"
    assets.mkdir(parents=True)
    master = tmp_path / "packaging" / "windows" / "artwork" / "splash.png"
    master.parent.mkdir(parents=True)
    master.touch()
    monkeypatch.setattr(startup_splash, "ASSET_DIRECTORY", assets)
    assert startup_splash.splash_artwork_path() == master
    packaged = assets / "splash.png"
    packaged.touch()
    assert startup_splash.splash_artwork_path() == packaged


def test_missing_artwork_or_wordmark_falls_back(qtbot, tmp_path, monkeypatch):
    assets = tmp_path / "xenon" / "assets"
    assets.mkdir(parents=True)
    monkeypatch.setattr(startup_splash, "ASSET_DIRECTORY", assets)
    splash = StartupSplash()
    qtbot.addWidget(splash)
    assert splash._artwork.isNull()
    assert not splash._wordmark.isValid()
    splash.show_stage(StartupStage.LOAD_PREFERENCES)
    assert not splash.grab().isNull()
    splash.pause()
