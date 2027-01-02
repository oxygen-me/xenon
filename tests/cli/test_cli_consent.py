"""Replacement consent must be explicit, target-bound and stderr-only."""

from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from xenon.cli.consent import confirm_replacements
from xenon.shared.errors import OperationCancelledError, ValidationError
from xenon.shared.tasks.destinations import DestinationClaim


class Terminal(StringIO):
    def isatty(self):
        return True


class TestReplacementConsent(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name).resolve()
        self.existing = self.directory / "existing.bin"
        self.existing.write_bytes(b"original")
        self.new = self.directory / "new.bin"
        self.claims = (DestinationClaim.capture(self.existing), DestinationClaim.capture(self.new))

    def consent(self, response, *, overwrite=True, yes=False, interactive=True):
        stdout, stderr = StringIO(), Terminal() if interactive else StringIO()
        stdin = Terminal(response) if interactive else StringIO(response)
        with patch("sys.stdin", stdin), patch("sys.stderr", stderr), redirect_stdout(stdout):
            confirm_replacements(self.claims, overwrite=overwrite, yes=yes)
        self.assertEqual(stdout.getvalue(), "")
        return stderr.getvalue()

    def test_interactive_accept_lists_only_existing_files(self):
        out = self.consent("yes\n")
        self.assertIn(str(self.existing), out)
        self.assertNotIn(str(self.new), out)
        self.assertIn("Replace these files? [y/N]", out)
        self.assertEqual(self.existing.read_bytes(), b"original")

    def test_default_no_and_eof(self):
        for response in ("", "\n", "n\n", "maybe\n"):
            with self.subTest(response=response), self.assertRaises(OperationCancelledError):
                self.consent(response)
        self.assertEqual(self.existing.read_bytes(), b"original")

    def test_noninteractive_does_not_read_piped_yes(self):
        with self.assertRaisesRegex(ValidationError, "terminal"):
            self.consent("yes\n", interactive=False)

    def test_script_consent_requires_both_flags_and_does_not_prompt(self):
        out = self.consent("", interactive=False, yes=True)
        self.assertIn("--overwrite --yes", out)
        self.assertNotIn("Replace these files?", out)
        with self.assertRaisesRegex(ValidationError, "--yes requires --overwrite"):
            self.consent("", overwrite=False, yes=True)
        with self.assertRaisesRegex(ValidationError, "Output already exists"):
            self.consent("", overwrite=False)

    def test_no_existing_outputs_never_prompt(self):
        self.claims = (self.claims[1],)
        self.assertEqual(self.consent("", interactive=False), "")

    def test_changed_target_invalidates_review(self):
        self.existing.write_bytes(b"changed after review")
        with self.assertRaisesRegex(ValidationError, "changed"):
            self.consent("yes\n")
        self.assertEqual(self.existing.read_bytes(), b"changed after review")

    def test_new_destination_created_while_reviewing_is_not_approved(self):
        self.new.write_bytes(b"arrived later")
        with self.assertRaisesRegex(ValidationError, "changed"):
            self.consent("yes\n")
        self.assertEqual(self.new.read_bytes(), b"arrived later")
