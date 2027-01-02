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
        for args in (["--help"], ["--version"], ["inspect", "--help"]):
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
