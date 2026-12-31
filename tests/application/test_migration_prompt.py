"""The blocking migration decision runs before stateful application startup."""

from threading import get_ident

import pytest
from PySide6.QtCore import QTimer

from xenon.application.startup import migration_prompt
from xenon.application.profile_migration import COMPLETION_MARKER
from xenon.gui.components.action_popup import ActionPopup
from xenon.shared.errors import ConfigurationError


@pytest.fixture
def profile_roots(tmp_path):
    old, new = tmp_path / "xenon-122", tmp_path / "Xenon"
    old.mkdir()
    (old / "settings.json").write_bytes(b"old")
    return old, new


@pytest.fixture
def automatic_popup(monkeypatch):
    """A missing completion callback must fail, not hang the entire suite."""
    def install(button):
        timed_out = []

        def popup_factory():
            popup = ActionPopup()
            watchdog = QTimer(popup)
            watchdog.setSingleShot(True)

            def timeout():
                timed_out.append(True)
                popup.finish()

            watchdog.timeout.connect(timeout)
            popup.finished.connect(watchdog.stop)
            watchdog.start(10000)
            QTimer.singleShot(0, getattr(popup, button).click)
            return popup

        monkeypatch.setattr(migration_prompt, "ActionPopup", popup_factory)
        return timed_out

    return install


def test_decline_does_not_open_profile(qtbot, profile_roots, automatic_popup):
    old, new = profile_roots
    timed_out = automatic_popup("secondary")
    assert not migration_prompt.prompt_profile_migration(old, new)
    assert not timed_out, "The migration popup did not dismiss after decline."
    assert not new.exists()
    assert (old / "settings.json").read_bytes() == b"old"


def test_accept_runs_transaction_off_gui_thread(qtbot, profile_roots, automatic_popup, monkeypatch):
    old, new = profile_roots
    gui_thread = get_ident()
    worker_threads = []
    migrate = migration_prompt.migrate_profile

    def execute(*args, **kwargs):
        worker_threads.append(get_ident())
        return migrate(*args, **kwargs)

    monkeypatch.setattr(migration_prompt, "migrate_profile", execute)
    timed_out = automatic_popup("primary")
    assert migration_prompt.prompt_profile_migration(old, new)
    assert not timed_out, "The migration worker finished but the popup never dismissed."
    assert worker_threads and worker_threads[0] != gui_thread
    assert (new / COMPLETION_MARKER).exists()
    assert (new / "settings.json").read_bytes() == b"old"


def test_worker_failure_dismisses_popup(qtbot, profile_roots, automatic_popup, monkeypatch):
    old, new = profile_roots

    def fail(*args, **kwargs):
        raise ConfigurationError("Injected migration failure.")

    monkeypatch.setattr(migration_prompt, "migrate_profile", fail)
    timed_out = automatic_popup("primary")
    with pytest.raises(ConfigurationError, match="Injected migration failure"):
        migration_prompt.prompt_profile_migration(old, new)
    assert not timed_out, "A failed migration left its popup open."
    assert not new.exists()


def test_submit_failure_dismisses_popup(qtbot, profile_roots, automatic_popup, monkeypatch):
    old, new = profile_roots

    class BrokenExecutor:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def submit(self, *args, **kwargs):
            raise RuntimeError("Injected worker start failure.")

    monkeypatch.setattr(migration_prompt, "ThreadPoolExecutor", BrokenExecutor)
    timed_out = automatic_popup("primary")
    with pytest.raises(ConfigurationError, match="Injected worker start failure"):
        migration_prompt.prompt_profile_migration(old, new)
    assert not timed_out, "A worker start failure left its popup open."
    assert not new.exists()
