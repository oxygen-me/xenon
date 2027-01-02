"""Shared primary profile ownership, real Qt scheduling and worker completion."""

from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

from PySide6.QtCore import QTimer

from xenon.application.startup.profile import PROFILE_LOCK_NAME, acquire_profile
from xenon.cli import runtime
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import SettingsStore
from xenon.shared.errors import ConfigurationError, OperationCancelledError, OperationError, ValidationError
from xenon.shared.media.models import MediaFormat, MediaInfo
from xenon.shared.tasks.preferences import SchedulingPreferences


def configure(qt_app, tmp_path, monkeypatch):
    root, legacy = tmp_path / "Xenon", tmp_path / "xenon-122"
    monkeypatch.setattr(runtime, "user_data_directory", lambda: root)
    monkeypatch.setattr(runtime, "legacy_user_data_directory", lambda: legacy)
    recovery = Mock(return_value=())
    monkeypatch.setattr(runtime, "recover_updates", recovery)
    source = tmp_path / "こんにちは clip.mp4"
    source.write_bytes(b"synthetic fixture; the native probe is mocked")
    return root, legacy, source, recovery


def mock_probe(monkeypatch, *, result=None, side_effect=None):
    engine = Mock()
    engine.probe.return_value = result
    engine.probe.side_effect = side_effect
    factory = Mock(return_value=engine)
    monkeypatch.setattr(runtime, "FFprobeEngine", factory)
    return engine, factory


def test_inspection_uses_scheduler_and_releases_profile(qt_app, tmp_path, monkeypatch):
    root, legacy, source, recover = configure(qt_app, tmp_path, monkeypatch)
    root.mkdir()
    store = SettingsStore(root / "settings.json")
    settings = ApplicationSettings(scheduling=SchedulingPreferences(max_concurrent_downloads=6))
    store.save(settings)
    before = (root / "settings.json").read_bytes()
    result = MediaInfo(MediaFormat(filename=str(source), duration=3), ())
    engine, factory = mock_probe(monkeypatch, result=result)
    manager = runtime.TaskManager
    manager_factory = Mock(wraps=manager)
    monkeypatch.setattr(runtime, "TaskManager", manager_factory)
    assert runtime.inspect_media(str(source)) == result
    manager_factory.assert_called_once()
    assert manager_factory.call_args.kwargs["preferences"] == settings.scheduling
    engine.probe.assert_called_once()
    assert engine.probe.call_args.args[0] == source.resolve()
    recover.assert_called_once_with(root / "tools")
    assert (root / "settings.json").read_bytes() == before
    assert not (root / PROFILE_LOCK_NAME).exists()
    assert not (root / "onboarding.json").exists()
    assert not (root / "library.sqlite3").exists()


def test_busy_profile_refuses_operations(qt_app, tmp_path, monkeypatch):
    root, legacy, source, recover = configure(qt_app, tmp_path, monkeypatch)
    primary = acquire_profile(legacy, root)
    engine, _ = mock_probe(monkeypatch)
    try:
        try:
            runtime.inspect_media(str(source))
        except ConfigurationError as error:
            assert "profile is in use" in str(error)
        else:
            raise AssertionError("Expected busy profile rejection")
        assert (root / PROFILE_LOCK_NAME).is_file()
        recover.assert_not_called()
        engine.probe.assert_not_called()
    finally:
        primary.unlock()


def test_legacy_profile_requires_gui_consent(qt_app, tmp_path, monkeypatch):
    root, legacy, source, recover = configure(qt_app, tmp_path, monkeypatch)
    legacy.mkdir()
    settings = legacy / "settings.json"
    settings.write_bytes(b"legacy data")
    try:
        runtime.inspect_media(str(source))
    except ConfigurationError as error:
        assert "migration" in str(error).lower()
        assert "GUI" in str(error)
    else:
        raise AssertionError("Expected consent requirement")
    assert not root.exists()
    assert settings.read_bytes() == b"legacy data"
    assert not (legacy / PROFILE_LOCK_NAME).exists()
    recover.assert_not_called()


def test_invalid_settings_are_preserved(qt_app, tmp_path, monkeypatch):
    root, legacy, source, recover = configure(qt_app, tmp_path, monkeypatch)
    root.mkdir()
    settings = root / "settings.json"
    settings.write_bytes(b"broken")
    try:
        runtime.inspect_media(str(source))
    except ConfigurationError as error:
        assert "settings" in str(error).lower()
    else:
        raise AssertionError("Expected invalid settings rejection")
    assert settings.read_bytes() == b"broken"
    assert not (root / PROFILE_LOCK_NAME).exists()
    recover.assert_not_called()


def test_invalid_input_never_opens_profile(qt_app, tmp_path, monkeypatch):
    root, _, _, recover = configure(qt_app, tmp_path, monkeypatch)
    owner = Mock()
    monkeypatch.setattr(runtime, "acquire_profile", owner)
    try:
        runtime.inspect_media(str(tmp_path / "missing.mkv"))
    except ValidationError:
        pass
    else:
        raise AssertionError("Expected invalid input rejection")
    owner.assert_not_called()
    recover.assert_not_called()
    assert not root.exists()


def test_failed_probe_releases_profile(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    mock_probe(monkeypatch, side_effect=OperationError("invalid media"))
    try:
        runtime.inspect_media(str(source))
    except OperationError as error:
        assert "invalid media" in str(error)
    else:
        raise AssertionError("Expected probe failure")
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_cancel_waits_for_worker_to_exit(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    started, cleaned = Event(), Event()
    interrupt = runtime.InterruptFlag()

    def probe(path, *, is_cancelled):
        started.set()
        end = monotonic() + 3
        try:
            while not is_cancelled() and monotonic() < end:
                sleep(0.01)
            if not is_cancelled():
                raise OperationError("Cancellation was not delivered.")
            assert (root / PROFILE_LOCK_NAME).exists()
            sleep(0.03)
            raise OperationCancelledError("cancelled")
        finally:
            cleaned.set()

    mock_probe(monkeypatch, side_effect=probe)
    flag_factory = Mock(return_value=interrupt)
    monkeypatch.setattr(runtime, "InterruptFlag", flag_factory)
    timer = QTimer()
    timer.setInterval(10)
    def cancel_when_started():
        if started.is_set():
            interrupt.request()
            timer.stop()
    timer.timeout.connect(cancel_when_started)
    timer.start()
    try:
        try:
            runtime.inspect_media(str(source))
        except OperationCancelledError:
            pass
        else:
            raise AssertionError("Expected cancellation")
    finally:
        timer.stop()
    assert cleaned.is_set()
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_console_signal_handler_restored(qt_app):
    import signal
    previous = signal.getsignal(signal.SIGINT)
    with runtime.console_interrupts() as interrupt:
        handler = signal.getsignal(signal.SIGINT)
        assert handler == interrupt.request
        signal.raise_signal(signal.SIGINT)
        assert interrupt.requested
    assert signal.getsignal(signal.SIGINT) == previous
