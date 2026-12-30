"""Launch a fresh process after the primary application's orderly shutdown."""

import os
import subprocess
import sys

from xenon.shared.errors import OperationError


def launch_restart() -> None:
    frozen = getattr(sys, "frozen", False)
    command = [sys.executable] if frozen else [sys.executable, "-m", "xenon"]
    environment = os.environ.copy()
    if frozen:
        # A PyInstaller restart is an independent instance, not a worker
        # belonging to the existing bootloader.
        environment["PYINSTALLER_RESET_ENVIRONMENT"] = "1"

    try:
        subprocess.Popen(
            command,
            env=environment,
            # Windows GUI processes should not allocate a new console.
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
        )
    except OSError as error:
        raise OperationError(f"Unable to restart Xenon: {error}") from error
