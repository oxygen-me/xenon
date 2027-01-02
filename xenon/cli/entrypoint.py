"""Parse console commands without importing Qt or opening a user profile."""

import argparse
from dataclasses import asdict
import json
import re
from enum import IntEnum
import sys

from xenon.cli.contracts import ConversionCommand
from xenon.cli.presentation import format_conversion, format_inspection, terminal_text
from xenon.metadata import APPLICATION_NAME, VERSION
from xenon.shared.errors import (
    ConfigurationError, OperationCancelledError, OperationError, ValidationError,
)
from xenon.shared.media.serialization import serialize_media_info
from xenon.shared.media.compatibility import CONTAINER_COMPATIBILITY


class ExitCode(IntEnum):
    SUCCESS = 0
    OPERATION_FAILED = 1
    INVALID_REQUEST = 2
    PROFILE_UNAVAILABLE = 3
    CANCELLED = 130


def _stream_policy(value: str) -> str:
    if value in {"auto", "copy", "discard"} or re.fullmatch(r"encode:[A-Za-z0-9_][A-Za-z0-9_.-]*", value):
        return value
    raise argparse.ArgumentTypeError("Choose auto, copy, discard, or encode:ENCODER.")


def _format(value: str) -> str:
    value = value.removeprefix(".").casefold()
    if "." + value not in CONTAINER_COMPATIBILITY:
        raise argparse.ArgumentTypeError("Unsupported output format.")
    return value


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
    convert = commands.add_parser(
        "convert", help="Convert one or more local media files.", allow_abbrev=False,
        description="Convert using Xenon's supported containers and stream policies. Existing outputs are never replaced.",
        epilog="Use --output with one input, or --output-dir and --format for a batch. "
               "Batch outputs use NAME.converted.EXT. Explicitly discard stream categories unsupported by your target format.",
    )
    convert.add_argument("paths", nargs="+", metavar="INPUT", help="One or more local input files.")
    destination = convert.add_mutually_exclusive_group(required=True)
    destination.add_argument("-o", "--output", help="Explicit output filename for one input.")
    destination.add_argument("--output-dir", help="Existing directory for batch output.")
    convert.add_argument("--format", type=_format, metavar="EXT",
                         help="Batch output extension: " + ", ".join(ext[1:] for ext in CONTAINER_COMPATIBILITY))
    for category in ("video", "audio", "subtitles"):
        convert.add_argument(f"--{category}", type=_stream_policy, default="auto",
                             metavar="POLICY", help="auto (default), copy, discard, or encode:ENCODER")
    convert.add_argument("--strip-metadata", action="store_true", help="Do not preserve source metadata.")
    convert.add_argument("--json", action="store_true", help="Write the conversion report as JSON.")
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
    parser = build_parser()
    arguments = parser.parse_args(argv)
    if arguments.command == "convert":
        if arguments.output is not None and (len(arguments.paths) != 1 or arguments.format is not None):
            parser.error("--output requires exactly one input and cannot be combined with --format")
        if arguments.output_dir is not None and arguments.format is None:
            parser.error("--output-dir requires --format")
    try:
        # Help, version and syntax errors never import the runtime or Qt.
        if arguments.command == "inspect":
            from xenon.cli.runtime import inspect_media

            media = inspect_media(arguments.path)
            result = serialize_media_info(media) if arguments.json else format_inspection(media)
            print(result, flush=True)
            return int(ExitCode.SUCCESS)

        from xenon.cli.conversion import convert_media

        report = convert_media(ConversionCommand(
            tuple(arguments.paths), output=arguments.output, output_directory=arguments.output_dir,
            extension=arguments.format, video=arguments.video, audio=arguments.audio,
            subtitles=arguments.subtitles, preserve_metadata=not arguments.strip_metadata,
        ))
        print(json.dumps(asdict(report), ensure_ascii=False, indent=2) if arguments.json
              else format_conversion(report), flush=True)
        for item in report.results:
            if item.error:
                print(f"Error: {terminal_text(item.input_path)}: {terminal_text(item.error)}", file=sys.stderr, flush=True)
        if report.cancelled:
            return _diagnostic("Conversion cancelled; completed outputs are retained.", ExitCode.CANCELLED)
        return int(ExitCode.OPERATION_FAILED if report.failed else ExitCode.SUCCESS)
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
