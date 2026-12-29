import hashlib
from pathlib import Path
from threading import Event
from unittest.mock import Mock
import json

import pytest

from xenon.shared.errors import (
    OperationCancelledError,
    OperationError,
)
from xenon.infrastructure.tasks.qt_worker import TaskContext
from xenon.infrastructure.dependencies import installer


@pytest.mark.parametrize("tool", ["ffmpeg", "yt-dlp"])
@pytest.mark.parametrize(
    "outcome", ["invalid", "cancelled", "success"]
)
def test_staged_installation(
    tmp_path, monkeypatch, tool, outcome
):
    root = tmp_path / "tools"
    cancellation = Event()
    progress = Mock()
    context = TaskContext(cancellation, progress)

    payload = b"synthetic executable"
    digest = hashlib.sha256(payload).hexdigest()

    def download(context, url, destination, limit):
        version = "12.34.56"
        asset_name = f"ffmpeg-{version}-essentials_build.zip"

        ffmpeg_url = (
            "https://github.com/GyanD/codexffmpeg/releases/download/"
            f"{version}/{asset_name}"
        )

        if destination.name == "release.json":
            assert tool == "ffmpeg"
            assert url == installer.FFMPEG

            data = json.dumps({
                "tag_name": version,
                "draft": False,
                "prerelease": False,
                "assets": [
                    {
                        "name": asset_name,
                        "browser_download_url": ffmpeg_url,
                        "digest": f"sha256:{digest}",
                        "size": len(payload),
                    }
                ],
            }).encode("utf-8")

        elif destination.name == "checksum":
            assert tool == "yt-dlp"
            assert url == installer.YTDLP + "SHA2-256SUMS"

            data = f"{digest}  yt-dlp.exe".encode("utf-8")

        elif destination.name == "payload":
            expected_url = (
                ffmpeg_url if tool == "ffmpeg"
                else installer.YTDLP + "yt-dlp.exe"
            )

            assert url == expected_url

            data = payload

        else:
            raise AssertionError(
                f"Unexpected download destination: {destination}"
            )

        assert len(data) <= limit

        destination.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    def extract_pair(context, archive, destination):
        destination.mkdir()
        (destination / "ffmpeg.exe").write_bytes(payload)
        (destination / "ffprobe.exe").write_bytes(payload)

    def validate(path, source):
        assert path.exists()
        assert not (root / tool).exists()

        if outcome == "invalid":
            return None

        if outcome == "cancelled":
            cancellation.set()

        return object()

    monkeypatch.setattr(installer, "download", download)
    monkeypatch.setattr(installer, "extract_pair", extract_pair)

    monkeypatch.setattr(
        installer.FFmpegLocator,
        "_validate_directory",
        staticmethod(validate),
    )

    monkeypatch.setattr(
        installer.YtDlpLocator,
        "_validate_executable",
        staticmethod(validate),
    )

    if outcome == "invalid":
        with pytest.raises(OperationError, match="validation"):
            installer.install(context, root, tool)

    elif outcome == "cancelled":
        with pytest.raises(OperationCancelledError):
            installer.install(context, root, tool)

    else:
        result = installer.install(context, root, tool)

        assert result == root / tool

        if tool == "ffmpeg":
            assert (result / "bin" / "ffmpeg.exe").is_file()
            assert (result / "bin" / "ffprobe.exe").is_file()
        else:
            assert (result / "yt-dlp.exe").is_file()

        progress.assert_called_with(100)

    assert not list(root.glob(".install-*"))

    if outcome != "success":
        assert not (root / tool).exists()


def _windows_rename_error(code):
    error = PermissionError('simulated Windows directory lock')
    error.winerror = code
    return error


@pytest.mark.parametrize('code', [5, 32, 33])
@pytest.mark.parametrize('replacement', [False, True])
def test_final_move_retries_transient_lock(tmp_path, monkeypatch, code, replacement):
    root = tmp_path / 'tools'
    root.mkdir()
    target = root / 'ffmpeg'
    if replacement:
        target.mkdir()
        (target / 'old').write_bytes(b'old')
    destination = root / '.pending-ffmpeg' if replacement else target
    cancellation = Event()
    detail = Mock()
    context = TaskContext(cancellation, Mock(), detail)

    def prepare(context, work, tool):
        staged = work / 'staged'
        staged.mkdir()
        (staged / 'new').write_bytes(b'new')
        return staged

    original = Path.rename
    attempts = []

    def rename(path, destination):
        attempts.append(path)
        if len(attempts) < 3:
            raise _windows_rename_error(code)
        return original(path, destination)

    monkeypatch.setattr(installer, '_prepare', prepare)
    monkeypatch.setattr(installer, 'sleep', lambda _: None)
    monkeypatch.setattr(Path, 'rename', rename)

    operation = installer.stage_update if replacement else installer.install
    assert operation(context, root, 'ffmpeg') == destination
    assert len(attempts) == 3
    assert (destination / 'new').read_bytes() == b'new'
    if replacement:
        assert (target / 'old').read_bytes() == b'old'
    assert not list(root.glob('.install-*'))
    detail.assert_any_call('Waiting for Windows to release the staged files...')


@pytest.mark.parametrize('outcome', ['permanent', 'cancelled', 'other-error', 'occupied'])
def test_final_move_does_not_override_or_retry_forever(tmp_path, monkeypatch, outcome):
    source = tmp_path / 'staged'
    source.mkdir()
    destination = tmp_path / 'ffmpeg'
    cancellation = Event()
    context = TaskContext(cancellation, Mock())
    attempts = []

    def rename(path, target):
        attempts.append(path)
        if outcome == 'other-error':
            raise OSError('unrelated filesystem error')
        if outcome == 'cancelled':
            cancellation.set()
        if outcome == 'occupied':
            target.mkdir()
            (target / 'keep').write_bytes(b'keep')
        raise _windows_rename_error(5)

    monkeypatch.setattr(Path, 'rename', rename)
    monkeypatch.setattr(installer, 'sleep', lambda _: None)
    if outcome == 'permanent':
        error, message, count = OperationError, 'Windows denied', 40
    elif outcome == 'cancelled':
        error, message, count = OperationCancelledError, 'cancelled', 1
    elif outcome == 'occupied':
        error, message, count = OperationError, 'already exists', 1
    else:
        error, message, count = OSError, 'unrelated filesystem error', 1

    with pytest.raises(error, match=message):
        installer._publish_staged(context, source, destination)
    assert len(attempts) == count
    assert source.is_dir()
    if outcome == 'occupied':
        assert (destination / 'keep').read_bytes() == b'keep'
    else:
        assert not destination.exists()
