"""CLI review, actual task scheduling and result reporting with mocked native tools."""

from dataclasses import replace
from threading import Event
from time import monotonic, sleep
from unittest.mock import Mock

from PySide6.QtCore import QTimer

from tests.cli.test_cli_runtime import configure
from xenon.application.startup.profile import PROFILE_LOCK_NAME
from xenon.cli import conversion, runtime
from xenon.cli.contracts import ConversionCommand
from xenon.features.conversion.domain.models import ConversionResult, StreamMode
from xenon.shared.errors import OperationCancelledError, OperationError, ValidationError
from xenon.shared.media.capabilities import CodecCapability, CodecType, FFmpegCapabilities, FormatCapability
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, VideoStream


def fake_tools(monkeypatch, *, probe=None, convert=None, discover=None):
    def default_probe(path, *, is_cancelled):
        return MediaInfo(MediaFormat(str(path), duration=2), (
            VideoStream(0, "video", "h264" if path.suffix == ".mp4" else "vp9"),
            AudioStream(1, "audio", "aac"),
        ))

    def default_convert(request, **kwargs):
        request.output_path.write_bytes(b"converted")
        return ConversionResult(request.input_path, request.output_path, 9, 0.1)

    capabilities = FFmpegCapabilities(
        encoders=(
            CodecCapability("libx264", CodecType.VIDEO, "H264", ""),
            CodecCapability("libvpx-vp9", CodecType.VIDEO, "VP9", ""),
            CodecCapability("libopus", CodecType.AUDIO, "Opus", ""),
            CodecCapability("aac", CodecType.AUDIO, "AAC", ""),
            CodecCapability("libmp3lame", CodecType.AUDIO, "MP3", ""),
        ),
        muxers=tuple(FormatCapability((name,), name) for name in ("mp4", "matroska", "webm", "mp3")),
    )
    probe_engine = Mock()
    probe_engine.probe.side_effect = probe or default_probe
    converter = Mock()
    converter.convert.side_effect = convert or default_convert
    discovery = Mock()
    discovery.discover.side_effect = discover or (lambda **kwargs: capabilities)
    for name, instance in (
        ("FFprobeEngine", probe_engine), ("FFmpegEngine", converter), ("FFmpegCapabilityDiscovery", discovery),
    ):
        monkeypatch.setattr(conversion, name, Mock(return_value=instance))
    return probe_engine, converter, discovery


def assert_rejected(command, message):
    try:
        conversion.convert_media(command)
    except ValidationError as error:
        assert message.lower() in str(error).lower(), str(error)
    else:
        raise AssertionError("Expected conversion rejection")


def test_single_conversion_reuses_compatibility_and_profile(qt_app, tmp_path, monkeypatch):
    root, _, source, recover = configure(qt_app, tmp_path, monkeypatch)
    output = tmp_path / "こんにちは output.webm"
    probe, converter, discovery = fake_tools(monkeypatch)
    report = conversion.convert_media(ConversionCommand(
        (str(source),), output=str(output), preserve_metadata=False,
    ))
    assert not report.failed and not report.cancelled
    assert report.results[0].output_path == str(output.resolve())
    assert output.read_bytes() == b"converted"
    assert source.read_bytes() != output.read_bytes()
    request = converter.convert.call_args.args[0]
    assert request.video.mode is StreamMode.ENCODE and request.video.encoder == "libvpx-vp9"
    assert request.audio.encoder == "libopus"
    assert not request.preserve_metadata
    assert not request.overwrite
    probe.probe.assert_called_once()
    discovery.discover.assert_called_once()
    recover.assert_called_once()
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_atomic_preflight_rejects_collision_or_ambiguous_paths(qt_app, tmp_path, monkeypatch):
    root, _, source, recover = configure(qt_app, tmp_path, monkeypatch)
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    a, b = first / "clip.mp4", second / "CLIP.webm"
    a.write_bytes(b"first")
    b.write_bytes(b"second")
    _, converter, _ = fake_tools(monkeypatch)
    command = ConversionCommand((str(a), str(b)), output_directory=str(tmp_path), extension="mkv")
    assert_rejected(command, "duplicate")
    assert_rejected(replace(command, output=str(source)), "--output")
    assert_rejected(ConversionCommand((str(source),), output=str(source)), "already exists")
    existing = tmp_path / "existing.mkv"
    existing.write_bytes(b"do not replace")
    assert_rejected(ConversionCommand((str(source),), output=str(existing)), "already exists")
    assert existing.read_bytes() == b"do not replace"
    assert_rejected(ConversionCommand((str(source),), output=str(tmp_path / "missing" / "out.mkv")), "output directory")
    assert_rejected(ConversionCommand((str(source),), output=str(tmp_path / "out.exe")), "unsupported")
    assert not root.exists()
    converter.convert.assert_not_called()
    recover.assert_not_called()


def test_batch_policy_failure_prevents_all_conversion(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    second = tmp_path / "second.webm"
    second.write_bytes(b"second")
    _, converter, _ = fake_tools(monkeypatch)
    assert_rejected(ConversionCommand(
        (str(source), str(second)), output_directory=str(tmp_path), extension="mp4", video="copy",
    ), "Cannot copy video")
    converter.convert.assert_not_called()
    assert not tuple(tmp_path.glob("*.converted.mp4"))
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_output_changed_after_review_is_never_adopted(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    output = tmp_path / "destination.mkv"

    def probe(path, **kwargs):
        output.write_bytes(b"new external file")
        return MediaInfo(MediaFormat(str(path)), (VideoStream(0, "video", "h264"),))

    _, converter, _ = fake_tools(monkeypatch, probe=probe)
    assert_rejected(ConversionCommand((str(source),), output=str(output)), "changed")
    converter.convert.assert_not_called()
    assert output.read_bytes() == b"new external file"
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_batch_executes_all_valid_items_and_reports_partial_failure(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    second, third = tmp_path / "second.webm", tmp_path / "third.mp4"
    second.write_bytes(b"second")
    third.write_bytes(b"third")

    def convert(request, **kwargs):
        if request.input_path == second.resolve():
            raise OperationError("Conversion failed")
        request.output_path.write_bytes(b"converted")
        return ConversionResult(request.input_path, request.output_path, 9, 0.1)

    _, engine, _ = fake_tools(monkeypatch, convert=convert)
    report = conversion.convert_media(ConversionCommand(
        (str(source), str(second), str(third)), output_directory=str(tmp_path), extension="mkv",
    ))
    assert report.failed and not report.cancelled
    assert [item.status for item in report.results] == ["completed", "failed", "completed"]
    assert report.results[1].error == "Conversion failed"
    assert not (tmp_path / "second.converted.mkv").exists()
    assert (tmp_path / "third.converted.mkv").exists()
    assert engine.convert.call_count == 3
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_batch_cancel_releases_all_workers_without_admitting_queued_jobs(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    second, third = tmp_path / "second.mp4", tmp_path / "third.mp4"
    second.write_bytes(b"second")
    third.write_bytes(b"third")
    interrupt = runtime.InterruptFlag()
    monkeypatch.setattr(runtime, "InterruptFlag", lambda: interrupt)
    started, cleaned = Event(), Event()

    def convert(request, *, is_cancelled, **kwargs):
        started.set()
        deadline = monotonic() + 3
        try:
            while not is_cancelled() and monotonic() < deadline:
                sleep(0.01)
            if not is_cancelled():
                raise OperationError("Cancellation was not delivered")
            assert (root / PROFILE_LOCK_NAME).exists()
            sleep(0.03)
            raise OperationCancelledError("cancelled")
        finally:
            cleaned.set()

    _, engine, _ = fake_tools(monkeypatch, convert=convert)
    timer = QTimer()
    timer.setInterval(10)

    def cancel():
        if started.is_set():
            interrupt.request()
            timer.stop()

    timer.timeout.connect(cancel)
    timer.start()
    try:
        report = conversion.convert_media(ConversionCommand(
            (str(source), str(second), str(third)), output_directory=str(tmp_path), extension="mkv",
        ))
    finally:
        timer.stop()
    assert report.cancelled and cleaned.is_set()
    assert [item.status for item in report.results] == ["cancelled"] * 3
    engine.convert.assert_called_once()
    assert not (root / PROFILE_LOCK_NAME).exists()
    assert not tuple(tmp_path.glob("*.converted.mkv"))


def test_monitor_receives_worker_progress_without_polluting_stdout(qt_app, tmp_path, monkeypatch):
    from contextlib import redirect_stdout, redirect_stderr
    from io import StringIO
    from xenon.cli.progress import ConsoleProgress

    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    observed = Event()

    def convert(request, *, on_progress, **kwargs):
        on_progress(42.5)
        # Keep the worker active until the owner-thread monitor observes it.
        if not observed.wait(5):
            raise OperationError("Progress was not observed.")
        request.output_path.write_bytes(b"converted")
        return ConversionResult(request.input_path, request.output_path, 9, 0.2)

    fake_tools(monkeypatch, convert=convert)
    def reporter_factory(labels, stream):
        reporter = ConsoleProgress(labels, stream, interval=0)

        def observe(tasks):
            reporter(tasks)
            if any(task.progress == 42.5 for task in tasks):
                observed.set()

        return observe

    monkeypatch.setattr(conversion, "ConsoleProgress", reporter_factory)
    out, err = StringIO(), StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        report = conversion.convert_media(ConversionCommand(
            (str(source),), output=str(tmp_path / "out.mkv"),
        ))
    assert not report.failed
    assert "42.5%" in err.getvalue()
    assert "waiting for progress" in err.getvalue()
    assert out.getvalue() == ""
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_overwrite_batch_flags_only_reviewed_existing_outputs(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    second = tmp_path / "second.mp4"
    second.write_bytes(b"second")
    destination = tmp_path / (source.stem + ".converted.mkv")
    destination.write_bytes(b"previous export")
    _, converter, _ = fake_tools(monkeypatch)
    report = conversion.convert_media(ConversionCommand(
        (str(source), str(second)), output_directory=str(tmp_path), extension="mkv",
        overwrite=True, yes=True,
    ))
    assert not report.failed
    first, second_call = converter.convert.call_args_list
    assert first.args[0].overwrite
    reviewed = first.kwargs["reviewed_destination"]
    assert reviewed.requested == destination.resolve()
    assert reviewed.file_signature is not None
    assert not second_call.args[0].overwrite
    assert "reviewed_destination" not in second_call.kwargs
    assert destination.read_bytes() == b"converted"
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_overwrite_can_never_target_conversion_input(qt_app, tmp_path, monkeypatch):
    root, _, source, _ = configure(qt_app, tmp_path, monkeypatch)
    rejected = ConversionCommand((str(source),), output=str(source), overwrite=True, yes=True)
    assert_rejected(rejected, "conversion input")
    assert not root.exists()


def test_overwrite_decline_never_opens_profile(qt_app, tmp_path, monkeypatch):
    from tests.cli.test_cli_consent import Terminal
    import sys
    root, _, source, recover = configure(qt_app, tmp_path, monkeypatch)
    output = tmp_path / "existing.mkv"
    output.write_bytes(b"original")
    _, converter, _ = fake_tools(monkeypatch)
    monkeypatch.setattr(sys, "stdin", Terminal("n\n"))
    monkeypatch.setattr(sys, "stderr", Terminal())
    try:
        conversion.convert_media(ConversionCommand((str(source),), output=str(output), overwrite=True))
    except OperationCancelledError:
        pass
    else:
        raise AssertionError("Expected decline")
    converter.convert.assert_not_called()
    recover.assert_not_called()
    assert output.read_bytes() == b"original"
    assert not root.exists()
