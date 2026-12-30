"""Preview generation, artwork selection and stale-source checks."""

from pathlib import Path
import subprocess

import pytest
from PySide6.QtGui import QColor, QImage

from xenon.features.library.adapters.preview_generator import PreviewGenerator
from xenon.features.library.domain.models import LibraryEntry
from xenon.features.library.domain.previews import PreviewKey, PreviewTools
from xenon.features.library.persistence.preview_cache import PreviewCache
from xenon.shared.errors import OperationCancelledError


def record(path, duration=None):
    info = path.stat()
    entry = LibraryEntry(path, info.st_size, info.st_mtime_ns, duration)
    key = PreviewKey("c:/media/" + path.name.lower(), entry.size, entry.modified_ns,
                     entry.category, entry.duration)
    return entry, key


def image_at(path, width=480, height=270):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(QColor("#4477aa"))
    assert image.save(str(path), "PNG")


def test_still_preview_and_stale_cache(tmp_path, qapp):
    path = tmp_path / "cover.png"
    image_at(path)
    entry, key = record(path)
    cache = PreviewCache(tmp_path / "previews")
    generator = PreviewGenerator(cache, inspect_source=Path.stat)
    image = generator(entry, key, PreviewTools(), lambda: False)
    assert image is not None and image.width() <= 256 and image.height() <= 160
    assert len(list((tmp_path / "previews").glob("*.png"))) == 1
    assert generator(entry, key, PreviewTools(), lambda: False) is not None
    with path.open("ab") as stream:
        stream.write(b"changed")
    assert generator(entry, key, PreviewTools(), lambda: False) is None


@pytest.mark.parametrize("suffix,artwork,expected", [
    (".mp4", None, True), (".mp3", True, True), (".mp3", False, False),
])
def test_media_preview_command_and_artwork_mapping(tmp_path, qapp, suffix, artwork, expected):
    path = tmp_path / f"sample{suffix}"
    path.write_bytes(b"test fixture")
    entry, key = record(path, duration=60)
    calls = []

    def run(command, *, timeout, is_cancelled):
        calls.append(command)
        assert timeout > 0
        assert not is_cancelled()
        assert command[command.index("-protocol_whitelist") + 1] == "file"
        formats = command[command.index("-format_whitelist") + 1].split(",")
        assert "concat" not in formats and "hls" not in formats
        if command[0] == "ffprobe.exe":
            data = '{"streams":[{"index":1,"disposition":{"attached_pic":%d}}]}' % int(artwork)
            return subprocess.CompletedProcess(command, 0, data, "")
        assert command[command.index("-frames:v") + 1] == "1"
        assert "-an" in command
        assert command[command.index("-map") + 1] == ("0:V:0" if artwork is None else "0:1")
        image_at(Path(command[-1]), width=256, height=144)
        return subprocess.CompletedProcess(command, 0, "", "")

    generator = PreviewGenerator(PreviewCache(tmp_path / "previews"), run=run, inspect_source=Path.stat)
    result = generator(entry, key, PreviewTools(Path("ffmpeg.exe"), Path("ffprobe.exe")), lambda: False)
    assert (result is not None) == expected
    assert len(calls) == (2 if artwork else 1)


def test_generation_rejects_changed_source_and_cancellation(tmp_path, qapp):
    path = tmp_path / "sample.mp4"
    path.write_bytes(b"original")
    entry, key = record(path)
    cache = PreviewCache(tmp_path / "previews")
    def run(command, **kwargs):
        image_at(Path(command[-1]), width=256, height=144)
        path.write_bytes(b"changed input file")
        return subprocess.CompletedProcess(command, 0, "", "")
    generator = PreviewGenerator(cache, run=run, inspect_source=Path.stat)
    tools = PreviewTools(Path("ffmpeg.exe"), Path("ffprobe.exe"))
    assert generator(entry, key, tools, lambda: False) is None
    assert not list((tmp_path / "previews").glob("*.png"))
    with pytest.raises(OperationCancelledError):
        generator(entry, key, tools, lambda: True)
