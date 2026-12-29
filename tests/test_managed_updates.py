import hashlib
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock
import json

import pytest

from xenon.shared.errors import OperationCancelledError, OperationError
from xenon.infrastructure.tasks.qt_worker import TaskContext
from xenon.infrastructure.dependencies import installer


@pytest.fixture(params=["ffmpeg", "yt-dlp"])
def managed(tmp_path, monkeypatch, request):
    tool = request.param
    root = tmp_path / "tools"
    target = root / tool
    names = ("bin/ffmpeg.exe", "bin/ffprobe.exe") if tool == "ffmpeg" else ("yt-dlp.exe",)
    for name in names:
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"old")
    payload = b"new"
    digest = hashlib.sha256(payload).hexdigest()
    cancel = Event()
    context = TaskContext(cancel, Mock())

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

    def extract(context, archive, directory):
        directory.mkdir()
        for name in names:
            (directory / Path(name).name).write_bytes(payload)

    monkeypatch.setattr(installer, "download", download)
    monkeypatch.setattr(installer, "extract_pair", extract)
    monkeypatch.setattr(installer, "_version", lambda *args: "test-version")
    monkeypatch.setattr(
        installer.FFmpegLocator, "_validate_directory",
        staticmethod(lambda *args: SimpleNamespace(version="test-version")),
    )
    monkeypatch.setattr(
        installer.YtDlpLocator, "_validate_executable",
        staticmethod(lambda *args: SimpleNamespace(version="test-version")),
    )
    return SimpleNamespace(
        root=root, tool=tool, target=target, names=names,
        backup=root / (".backup-" + tool), pending=root / (".pending-" + tool),
        context=context, cancel=cancel,
    )


def assert_bytes(directory, managed, expected):
    for name in managed.names:
        assert (directory / name).read_bytes() == expected


def stage(managed):
    assert installer.stage_update(managed.context, managed.root, managed.tool) == managed.pending


def test_stage_then_activate(managed):
    assert installer.managed_status(managed.root, managed.tool)[:2] == (True, False)
    stage(managed)
    assert_bytes(managed.target, managed, b"old")
    assert_bytes(managed.pending, managed, b"new")
    installed, queued, status = installer.managed_status(managed.root, managed.tool)
    assert installed and queued and "test-version" in status
    assert "activated" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"new")
    previous, = managed.root.glob(".previous-" + managed.tool + "-*")
    assert_bytes(previous, managed, b"old")
    assert not managed.pending.exists()
    assert not managed.backup.exists()
    assert installer.recover_updates(managed.root) == ()
    assert installer.managed_status(managed.root, managed.tool) == (True, False, "installed: test-version")


def test_cancel_preserves_active(managed):
    managed.cancel.set()
    with pytest.raises(OperationCancelledError):
        stage(managed)
    assert_bytes(managed.target, managed, b"old")
    assert not managed.pending.exists()
    assert not list(managed.root.glob(".install-*"))


def test_failed_validation_preserves_active(managed, monkeypatch):
    monkeypatch.setattr(installer.FFmpegLocator, "_validate_directory", staticmethod(lambda *args: None))
    monkeypatch.setattr(installer.YtDlpLocator, "_validate_executable", staticmethod(lambda *args: None))
    with pytest.raises(OperationError, match="validation"):
        stage(managed)
    assert_bytes(managed.target, managed, b"old")
    assert not managed.pending.exists()


def test_pending_cannot_be_overwritten(managed):
    stage(managed)
    with pytest.raises(OperationError, match="pending"):
        stage(managed)
    assert_bytes(managed.target, managed, b"old")
    assert_bytes(managed.pending, managed, b"new")


def test_corrupt_pending_rejected_before_execution(managed, monkeypatch):
    stage(managed)
    (managed.pending / managed.names[0]).write_bytes(b"corrupt")
    validate = Mock(side_effect=AssertionError("must not execute corrupted staged files"))
    monkeypatch.setattr(installer, "_validate", validate)
    messages = installer.recover_updates(managed.root)
    assert "rejected" in " ".join(messages)
    validate.assert_not_called()
    assert_bytes(managed.target, managed, b"old")
    assert not managed.pending.exists()
    assert list(managed.root.glob(".rejected-" + managed.tool + "-*"))


def test_interrupted_before_activation(managed):
    stage(managed)
    managed.target.rename(managed.backup)
    messages = " ".join(installer.recover_updates(managed.root))
    assert "restored interrupted" in messages
    assert "activated" in messages
    assert_bytes(managed.target, managed, b"new")
    previous, = managed.root.glob(".previous-" + managed.tool + "-*")
    assert_bytes(previous, managed, b"old")


def test_interrupted_after_activation(managed):
    stage(managed)
    managed.target.rename(managed.backup)
    managed.pending.rename(managed.target)
    assert "completed interrupted" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"new")
    previous, = managed.root.glob(".previous-" + managed.tool + "-*")
    assert_bytes(previous, managed, b"old")


def test_invalid_interrupted_activation_rolls_back(managed):
    stage(managed)
    managed.target.rename(managed.backup)
    managed.pending.rename(managed.target)
    (managed.target / managed.names[0]).write_bytes(b"corrupt")
    assert "rolled back" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"old")
    assert not managed.backup.exists()


def test_failed_activation_rename_rolls_back(managed, monkeypatch):
    stage(managed)
    original = Path.rename

    def rename(path, destination):
        if path == managed.pending:
            raise PermissionError("simulated sharing violation")
        return original(path, destination)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", rename)
        assert "recovery incomplete" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"old")
    assert managed.pending.exists()
    assert not managed.backup.exists()
    assert "activated" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"new")


def test_failed_final_validation_rolls_back(managed, monkeypatch):
    stage(managed)
    original = installer._verify

    def verify(path, tool):
        if path == managed.target:
            raise OperationError("simulated final validation failure")
        return original(path, tool)

    monkeypatch.setattr(installer, "_verify", verify)
    assert "replacement failed" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"old")
    assert not managed.backup.exists()


def test_repair_corrupt_managed_installation(managed):
    (managed.target / managed.names[0]).unlink()
    stage(managed)
    assert "activated" in " ".join(installer.recover_updates(managed.root))
    assert_bytes(managed.target, managed, b"new")


def test_no_managed_target_does_not_replace_external(tmp_path):
    external = tmp_path / "external"
    external.mkdir()
    (external / "yt-dlp.exe").write_bytes(b"external")
    with pytest.raises(OperationError, match="No managed"):
        installer.stage_update(TaskContext(Event(), Mock()), tmp_path / "tools", "yt-dlp")
    assert (external / "yt-dlp.exe").read_bytes() == b"external"


def test_symlink_target_is_not_replaced(tmp_path):
    root = tmp_path / "tools"
    root.mkdir()
    external = tmp_path / "external"
    external.mkdir()
    target = root / "yt-dlp"
    try:
        target.symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("Directory symlinks unavailable")
    with pytest.raises(OperationError, match="Unsafe"):
        installer.stage_update(TaskContext(Event(), Mock()), root, "yt-dlp")
    assert target.is_symlink()
