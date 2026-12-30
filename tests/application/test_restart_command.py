"""Restart process construction without launching a process."""

import os
import sys
import unittest
from unittest.mock import patch

from xenon.application.launch import restart
from xenon.shared.errors import OperationError


class RestartCommandTests(unittest.TestCase):
    def test_source_restart_does_not_replay_launch_arguments(self):
        with (patch.object(sys, "frozen", False, create=True),
              patch.object(sys, "argv", ["xenon", "--open", "original.torrent"]),
              patch.object(restart.subprocess, "Popen") as popen):
            restart.launch_restart()
        self.assertEqual(popen.call_args.args[0], [sys.executable, "-m", "xenon"])
        self.assertEqual(popen.call_args.kwargs["env"], os.environ)

    def test_frozen_restart_resets_bootloader_environment(self):
        with (patch.object(sys, "frozen", True, create=True),
              patch.dict(os.environ, {"PYINSTALLER_RESET_ENVIRONMENT": "0"}),
              patch.object(restart.subprocess, "Popen") as popen):
            restart.launch_restart()
            self.assertEqual(os.environ["PYINSTALLER_RESET_ENVIRONMENT"], "0")
        self.assertEqual(popen.call_args.args[0], [sys.executable])
        self.assertEqual(popen.call_args.kwargs["env"]["PYINSTALLER_RESET_ENVIRONMENT"], "1")

    def test_launch_failure_is_reported(self):
        with patch.object(restart.subprocess, "Popen", side_effect=OSError("denied")):
            with self.assertRaisesRegex(OperationError, "Unable to restart Xenon: denied"):
                restart.launch_restart()


if __name__ == "__main__":
    unittest.main()
