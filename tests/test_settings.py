from dataclasses import FrozenInstanceError
from pathlib import Path
from unittest.mock import patch

import pytest

from xenon.shared.errors import ConfigurationError, ValidationError
from xenon.features.settings.domain.models import ApplicationSettings, validate_settings
from xenon.features.settings.persistence.store import SettingsStore


def test_defaults(tmp_path):
    path = tmp_path / "settings.json"
    assert SettingsStore(path).load() == ApplicationSettings()
    assert not path.exists()


def test_immutable():
    with pytest.raises(FrozenInstanceError):
        ApplicationSettings().ffmpeg_directory = None


@pytest.mark.parametrize("settings", [
    ApplicationSettings(),
    ApplicationSettings(Path(r"C:\Tools\ffmpeg\bin"), Path(r"D:\Tools\yt-dlp.exe")),
])
def test_roundtrip(tmp_path, settings):
    path = tmp_path / "nested" / "settings.json"
    SettingsStore(path).save(settings)
    assert SettingsStore(path).load() == settings


@pytest.mark.parametrize("settings", [
    ApplicationSettings(ffmpeg_directory="C:\\Tools"),
    ApplicationSettings(ffmpeg_directory=Path("relative")),
    ApplicationSettings(ffmpeg_directory=Path(r"C:\Tools\..\bin")),
    ApplicationSettings(ffmpeg_directory=Path(r"\\server\share")),
    ApplicationSettings(ytdlp_path=Path(r"C:\Tools\NUL.exe")),
    ApplicationSettings(ytdlp_path=Path(r"C:\Tools\yt-dlp.txt")),
])
def test_invalid_settings(settings):
    with pytest.raises(ValidationError):
        validate_settings(settings)


@pytest.mark.parametrize("content", [
    b"", b"[]", b"\xff", b"{", b'{"version":2}',
    b'{"version":true,"ffmpeg_directory":null,"ytdlp_path":null}',
    b'{"version":1,"version":1,"ffmpeg_directory":null,"ytdlp_path":null}',
    b'{"version":1,"ffmpeg_directory":null}',
    b'{"version":1,"ffmpeg_directory":false,"ytdlp_path":null}',
    b'{"version":1,"ffmpeg_directory":"relative","ytdlp_path":null}',
])
def test_invalid_document_preserved(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_bytes(content)
    store = SettingsStore(path)
    with pytest.raises(ConfigurationError):
        store.load()
    with pytest.raises(ConfigurationError):
        store.save(ApplicationSettings())
    assert path.read_bytes() == content


def test_failed_replace(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.save(ApplicationSettings())
    original = path.read_bytes()
    with patch("xenon.features.settings.persistence.store.os.replace", side_effect=PermissionError):
        with pytest.raises(ConfigurationError):
            store.save(ApplicationSettings(ffmpeg_directory=Path(r"C:\Tools")))
    assert path.read_bytes() == original
    assert not list(tmp_path.glob(".settings-*.tmp"))


def test_size_limit(tmp_path):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.save(ApplicationSettings())
    with patch("xenon.features.settings.persistence.store.MAX_SETTINGS_BYTES", 8):
        with pytest.raises(ConfigurationError):
            store.load()
        with pytest.raises(ValidationError):
            store.save(ApplicationSettings())


@pytest.mark.parametrize("content", [b"{", b'{"version":2}', b"\xff" * 300000])
def test_explicit_recovery_backs_up_original(tmp_path, content):
    path = tmp_path / "settings.json"
    path.write_bytes(content)
    store = SettingsStore(path)
    backup = store.recover_defaults()
    assert backup.parent == path.parent
    assert backup.read_bytes() == content
    assert store.load() == ApplicationSettings()


@pytest.mark.parametrize("exists", [True, False])
def test_recovery_refuses_valid_or_missing_file(tmp_path, exists):
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    if exists:
        store.save(ApplicationSettings())
    with pytest.raises(ConfigurationError, match="valid"):
        store.recover_defaults()
    assert path.exists() == exists
    assert not list(tmp_path.glob("*.bak"))


def test_recovery_failed_replace_retains_original_and_backup(tmp_path):
    path = tmp_path / "settings.json"
    path.write_bytes(b"broken")
    store = SettingsStore(path)
    with patch("xenon.features.settings.persistence.store.os.replace", side_effect=PermissionError):
        with pytest.raises(ConfigurationError):
            store.recover_defaults()
    assert path.read_bytes() == b"broken"
    backup, = tmp_path.glob("*.bak")
    assert backup.read_bytes() == b"broken"
    assert not list(tmp_path.glob(".settings-*.tmp"))
