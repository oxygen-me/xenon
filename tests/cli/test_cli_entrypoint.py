"""CLI parsing, stable stdout/stderr and exit status without native operations."""

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import subprocess
import sys
import types
import unittest
from unittest.mock import Mock, patch

from tests._paths import REPOSITORY_ROOT
from xenon.cli.entrypoint import ExitCode, main
from xenon.cli.contracts import ConversionCommand, ConversionOutcome, ConversionReport, DownloadCommand, DownloadOutcome, DownloadReport
from xenon.metadata import APPLICATION_NAME, VERSION
from xenon.shared.errors import ConfigurationError, OperationCancelledError, OperationError, ValidationError
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, VideoStream

MEDIA = MediaInfo(
    MediaFormat(filename="C:\\Media\\こんにちは clip.mp4", format_name="mov,mp4", duration=3.5, size=1234),
    (
        VideoStream(index=0, codec_type="video", codec_name="h264", width=320, height=240, frame_rate=25),
        AudioStream(index=1, codec_type="audio", codec_name="aac", sample_rate=48000, channels=2),
    ),
)


class TestCliEntrypoint(unittest.TestCase):
    def test_help_and_version_work_in_headless_subprocess(self):
        for args, expected in ((("--help",), "inspect"), (("--version",), f"{APPLICATION_NAME} {VERSION}")):
            with self.subTest(args=args):
                result = subprocess.run(
                    [sys.executable, "-m", "xenon.cli", *args],
                    cwd=REPOSITORY_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=10,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, result.stdout)
                self.assertEqual(result.stderr, "")

    def test_information_commands_do_not_import_runtime(self):
        for args in (["--help"], ["--version"], ["inspect", "--help"], ["convert", "--help"], ["download", "--help"], ["inspect-url", "--help"], ["download-media", "--help"]):
            with self.subTest(args=args), patch.dict(sys.modules, {"xenon.cli.runtime": None}), \
                    redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(args)
            self.assertEqual(error.exception.code, 0)

    def test_argument_error_does_not_call_runtime(self):
        for arguments in ([], ["inspect"], ["unsupported"], ["inspect", "clip.mp4", "--js"]):
            with self.subTest(arguments=arguments):
                stderr, stdout = io.StringIO(), io.StringIO()
                mock_runtime = types.ModuleType("xenon.cli.runtime")
                mock_runtime.inspect_media = Mock()
                with patch.dict(sys.modules, {"xenon.cli.runtime": mock_runtime}), \
                        redirect_stderr(stderr), redirect_stdout(stdout), self.assertRaises(SystemExit) as error:
                    main(arguments)
                self.assertEqual(error.exception.code, 2)
                self.assertIn("error:", stderr.getvalue())
                self.assertEqual(stdout.getvalue(), "")
                mock_runtime.inspect_media.assert_not_called()

    def call(self, arguments, *, result=MEDIA, error=None):
        runtime = types.ModuleType("xenon.cli.runtime")
        runtime.inspect_media = Mock(return_value=result, side_effect=error)
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(sys.modules, {"xenon.cli.runtime": runtime}), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue(), runtime.inspect_media

    def test_inspect_json_reuses_media_schema(self):
        code, out, err, inspect = self.call(["inspect", "こんにちは clip.mp4", "--json"])
        self.assertEqual(code, ExitCode.SUCCESS)
        self.assertEqual(err, "")
        document = json.loads(out)
        self.assertEqual(set(document), {"format", "streams"})
        self.assertEqual(document["format"]["filename"], MEDIA.format.filename)
        self.assertEqual(document["streams"][0]["width"], 320)
        self.assertEqual(document["streams"][1]["sample_rate"], 48000)
        inspect.assert_called_once_with("こんにちは clip.mp4")

    def test_inspect_human_readable(self):
        code, out, err, _ = self.call(["inspect", "clip.mp4"])
        self.assertEqual(code, 0)
        self.assertEqual(err, "")
        self.assertIn("3.500 s", out)
        self.assertIn("#0 video | h264 | 320x240 | 25 fps", out)
        self.assertIn("#1 audio | aac | 48,000 Hz | 2 channels", out)

    def test_errors_are_stderr_only_and_distinct(self):
        for error, expected in (
            (ValidationError("invalid file"), ExitCode.INVALID_REQUEST),
            (ConfigurationError("profile busy"), ExitCode.PROFILE_UNAVAILABLE),
            (OperationError("probe failed"), ExitCode.OPERATION_FAILED),
            (OperationCancelledError("cancelled"), ExitCode.CANCELLED),
        ):
            with self.subTest(error=error):
                code, out, err, _ = self.call(["inspect", "clip.mp4", "--json"], error=error)
                self.assertEqual(code, expected)
                self.assertEqual(out, "")
                self.assertIn("Error:", err)
                self.assertIn(str(error).split()[0].lower(), err.lower())

    def test_diagnostics_strip_terminal_controls(self):
        code, out, err, _ = self.call(["inspect", "clip.mp4"], error=OperationError("\x1b[31m\nfailed"))
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertNotIn("\x1b", err)
        self.assertEqual(err.count("\n"), 1)


class TestConversionEntrypoint(unittest.TestCase):
    def test_ambiguous_or_invalid_command_never_imports_runtime(self):
        for arguments in (
            ["convert", "clip.mp4"],
            ["convert", "a.mp4", "b.mp4", "-o", "out.mkv"],
            ["convert", "a.mp4", "-o", "out.mkv", "--format", "mkv"],
            ["convert", "a.mp4", "--output-dir", "."],
            ["convert", "a.mp4", "--output-dir", ".", "--format", "exe"],
            ["convert", "a.mp4", "-o", "out.mkv", "--video", "encode:-i"],
            ["convert", "a.mp4", "-o", "out.mkv", "--audio", "invalid"],
            ["convert", "a.mp4", "-o", "out.mkv", "--yes"],
        ):
            with self.subTest(arguments=arguments), \
                    patch.dict(sys.modules, {"xenon.cli.conversion": None}), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit) as error:
                main(arguments)
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(out.getvalue(), "")

    def call(self, arguments, report):
        conversion = types.ModuleType("xenon.cli.conversion")
        conversion.convert_media = Mock(return_value=report)
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(sys.modules, {"xenon.cli.conversion": conversion}), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(arguments)
        return code, stdout.getvalue(), stderr.getvalue(), conversion.convert_media

    def test_batch_json_and_argument_mapping(self):
        report = ConversionReport((
            ConversionOutcome("こんにちは.mp4", "out.mkv", "completed", 123, 0.5),
            ConversionOutcome("failed.mp4", "failed.mkv", "failed", error="encoding failed"),
        ))
        code, out, err, convert = self.call([
            "convert", "こんにちは.mp4", "failed.mp4", "--output-dir", "My output", "--format", ".MKV",
            "--video", "encode:libx264", "--audio", "copy", "--subtitles", "discard",
            "--strip-metadata", "--json", "--overwrite", "--yes",
        ], report)
        self.assertEqual(code, ExitCode.OPERATION_FAILED)
        self.assertEqual([item["status"] for item in json.loads(out)["results"]], ["completed", "failed"])
        self.assertIn("encoding failed", err)
        convert.assert_called_once_with(ConversionCommand(
            ("こんにちは.mp4", "failed.mp4"), output_directory="My output", extension="mkv",
            video="encode:libx264", audio="copy", subtitles="discard", preserve_metadata=False,
            overwrite=True, yes=True,
        ))

    def test_conversion_human_output_and_cancellation(self):
        completed = ConversionOutcome("clip.mp4", "out.mkv", "completed", 123, 0.5)
        cancelled = ConversionOutcome("other.mp4", "other.mkv", "cancelled")
        code, out, err, _ = self.call(["convert", "clip.mp4", "-o", "out.mkv"], ConversionReport((completed,)))
        self.assertEqual(code, ExitCode.SUCCESS)
        self.assertIn("123 bytes", out)
        self.assertIn("1/1 conversion(s) completed", out)
        self.assertEqual(err, "")
        code, out, err, _ = self.call(
            ["convert", "clip.mp4", "other.mp4", "--output-dir", ".", "--format", "mkv", "--json"],
            ConversionReport((completed, cancelled), interrupted=True),
        )
        self.assertEqual(code, ExitCode.CANCELLED)
        self.assertTrue(json.loads(out)["interrupted"])
        self.assertIn("completed outputs are retained", err)


class TestDownloadEntrypoint(unittest.TestCase):
    def test_invalid_arguments_do_not_import_download_runtime(self):
        for arguments in (
            ["download", "-o", "out.bin"],
            ["download", "https://example.invalid/file", "--urls-file", "urls.txt", "-o", "out.bin"],
            ["download", "https://example.invalid/a", "https://example.invalid/b", "-o", "out.bin"],
            ["download", "https://example.invalid/file", "--output-dir", ".", "--resume"],
            ["download", "https://example.invalid/file", "-o", "out.bin", "--yes"],
        ):
            with self.subTest(arguments=arguments), patch.dict(sys.modules, {"xenon.cli.download": None}), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(arguments)
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(out.getvalue(), "")

    def test_download_report_and_argument_mapping(self):
        download = types.ModuleType("xenon.cli.download")
        report = DownloadReport((
            DownloadOutcome(1, "first.bin", "completed", 123, .5),
            DownloadOutcome(2, "second.bin", "cancelled", retained=True),
        ), interrupted=True)
        download.download_files = Mock(return_value=report)
        stdout, stderr = io.StringIO(), io.StringIO()
        with patch.dict(sys.modules, {"xenon.cli.download": download}), redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["download", "--urls-file", "links.txt", "--output-dir", "My folder", "--allow-http", "--json",
                         "--overwrite", "--yes"])
        self.assertEqual(code, ExitCode.CANCELLED)
        self.assertEqual([item["status"] for item in json.loads(stdout.getvalue())["results"]], ["completed", "cancelled"])
        self.assertIn("retained partial", stderr.getvalue())
        download.download_files.assert_called_once_with(DownloadCommand(
            urls_file="links.txt", output_directory="My folder", allow_http=True, overwrite=True, yes=True,
        ))


class TestMediaDownloadEntrypoint(unittest.TestCase):
    def test_invalid_media_download_arguments(self):
        for args in (
            ["download-media", "-o", "out.mp4"],
            ["download-media", "https://example.invalid/a", "--output-dir", "."],
            ["download-media", "https://example.invalid/a", "-o", "out.mp4", "--format", "mp4"],
            ["download-media", "https://example.invalid/a", "-o", "out.mp4", "--yes"],
            ["download-media", "https://example.invalid/a", "https://example.invalid/b",
             "--output-dir", ".", "--format", "mp4", "--format-id", "123"],
        ):
            with self.subTest(args=args), patch.dict(sys.modules, {"xenon.cli.media_download": None}), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                main(args)
            self.assertEqual(error.exception.code, 2)

    def test_inspect_remote_report(self):
        from xenon.cli.contracts import RemoteInspection, RemoteFormatSummary
        remote = types.ModuleType("xenon.cli.media_download")
        remote.inspect_url = Mock(return_value=RemoteInspection("Example", 2.0, False, (
            RemoteFormatSummary("123", "mp4", "video_audio", "h264", "aac", 640, 480, 30, None, False, True),
        )))
        for json_output in (False, True):
            with patch.dict(sys.modules, {"xenon.cli.media_download": remote}), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                code = main(["inspect-url", "https://example.invalid/a"] + (["--json"] if json_output else []))
            self.assertEqual(code, 0)
            self.assertEqual(err.getvalue(), "")
            if json_output:
                self.assertEqual(json.loads(out.getvalue())["formats"][0]["format_id"], "123")
            else:
                self.assertIn("123 | video_audio | mp4 | 640x480", out.getvalue())
        remote.inspect_url.assert_called_with("https://example.invalid/a", allow_http=False)

    def test_media_command_matches_contract(self):
        from xenon.cli.contracts import MediaDownloadCommand
        remote = types.ModuleType("xenon.cli.media_download")
        remote.download_media = Mock(return_value=DownloadReport((
            DownloadOutcome(1, "out.mp4", "completed", 100, 1),
        )))
        with patch.dict(sys.modules, {"xenon.cli.media_download": remote}), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = main(["download-media", "https://example.invalid/a", "-o", "out.mp4",
                         "--format-id", "v1", "--format-id", "a1", "--overwrite", "--yes", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["results"][0]["status"], "completed")
        self.assertEqual(err.getvalue(), "")
        remote.download_media.assert_called_once_with(MediaDownloadCommand(
            ("https://example.invalid/a",), output="out.mp4", format_ids=("v1", "a1"),
            overwrite=True, yes=True,
        ))
