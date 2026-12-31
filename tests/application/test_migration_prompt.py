"""The blocking migration decision runs before stateful application startup."""

from threading import get_ident

from PySide6.QtCore import QTimer

from xenon.application.startup import migration_prompt
from xenon.application.profile_migration import COMPLETION_MARKER
from xenon.gui.components.action_popup import ActionPopup


def test_decline_does_not_open_profile(qtbot, tmp_path, monkeypatch):
    old, new = tmp_path / "xenon-122", tmp_path / "Xenon"
    old.mkdir()
    (old / "settings.json").write_bytes(b"old")
    def popup_factory():
        popup = ActionPopup()
        QTimer.singleShot(0, popup.secondary.click)
        return popup
    monkeypatch.setattr(migration_prompt, "ActionPopup", popup_factory)
    assert not migration_prompt.prompt_profile_migration(old, new)
    assert not new.exists()
    assert (old / "settings.json").read_bytes() == b"old"


def test_accept_runs_transaction_off_gui_thread(qtbot, tmp_path, monkeypatch):
    old, new = tmp_path / "xenon-122", tmp_path / "Xenon"
    old.mkdir()
    (old / "settings.json").write_bytes(b"old")
    gui_thread = get_ident()
    worker_threads = []
    migrate = migration_prompt.migrate_profile

    def execute(*args, **kwargs):
        worker_threads.append(get_ident())
        return migrate(*args, **kwargs)

    def popup_factory():
        popup = ActionPopup()
        QTimer.singleShot(0, popup.primary.click)
        return popup

    monkeypatch.setattr(migration_prompt, "migrate_profile", execute)
    monkeypatch.setattr(migration_prompt, "ActionPopup", popup_factory)
    assert migration_prompt.prompt_profile_migration(old, new)
    assert worker_threads and worker_threads[0] != gui_thread
    assert (new / COMPLETION_MARKER).exists()
    assert (new / "settings.json").read_bytes() == b"old"
