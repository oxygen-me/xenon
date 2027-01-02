"""Parse console commands without importing Qt or opening a user profile."""

import argparse
from enum import IntEnum
import sys

from xenon.cli.presentation import format_inspection, terminal_text
from xenon.metadata import APPLICATION_NAME, VERSION
from xenon.shared.errors import (
    ConfigurationError, OperationCancelledError, OperationError, ValidationError,
)
from xenon.shared.media.serialization import serialize_media_info


class ExitCode(IntEnum):
    SUCCESS = 0
    OPERATION_FAILED = 1
    INVALID_REQUEST = 2
    PROFILE_UNAVAILABLE = 3
    CANCELLED = 130


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xenon-cli",
        description="Local media operations without the Xenon GUI.",
        epilog="Close the Xenon GUI and other Xenon CLI jobs before executing a media operation.",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="version", version=f"{APPLICATION_NAME} {VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser(
        "inspect", help="Inspect a local media file.", allow_abbrev=False,
        description="Inspect one local media file using the configured, managed or PATH FFprobe.",
    )
    inspect.add_argument("path", help="Local input file (quote paths containing spaces).")
    inspect.add_argument("--json", action="store_true", help="Write structured media information as JSON.")
    return parser


def _configure_streams() -> None:
    # A Windows console and redirected output should use the same encoding.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            try:
                reconfigure(encoding="utf-8", errors="backslashreplace")
            except (OSError, ValueError):
                pass


def _diagnostic(message: object, code: ExitCode) -> int:
    print(f"Error: {terminal_text(message)}", file=sys.stderr, flush=True)
    return int(code)


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        _configure_streams()
    arguments = build_parser().parse_args(argv)
    try:
        # Help, version and syntax errors never import the runtime or Qt.
        from xenon.cli.runtime import inspect_media

        media = inspect_media(arguments.path)
        result = serialize_media_info(media) if arguments.json else format_inspection(media)
        print(result, flush=True)
        return int(ExitCode.SUCCESS)
    except (KeyboardInterrupt, OperationCancelledError):
        return _diagnostic("Operation cancelled.", ExitCode.CANCELLED)
    except ValidationError as error:
        return _diagnostic(error, ExitCode.INVALID_REQUEST)
    except ConfigurationError as error:
        return _diagnostic(error, ExitCode.PROFILE_UNAVAILABLE)
    except ImportError as error:
        return _diagnostic(f"Required Xenon runtime is unavailable: {error}", ExitCode.PROFILE_UNAVAILABLE)
    except (OperationError, OSError, ValueError) as error:
        return _diagnostic(error, ExitCode.OPERATION_FAILED)
