import hashlib
from pathlib import Path
from threading import Event
from unittest.mock import Mock
import json

import pytest

from xenon.core.errors import (
    OperationCancelledError,
    OperationError,
)
from xenon.core.workers import TaskContext
from xenon.tools import installer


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
