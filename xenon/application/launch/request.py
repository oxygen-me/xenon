"""Bounded, data-only launch requests shared by command-line and local IPC."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_local_path
from xenon.features.torrents.validation.request import validate_magnet_uri
from xenon.metadata import EXECUTABLE_NAME, LAUNCH_SERVER_NAMESPACE


MAX_FRAME = 32768
MAX_SOURCE = 8192
MAX_PENDING = 8


@dataclass(frozen=True)
class LaunchRequest:
    source: Path | str | None = None


def _source(value, *, allow_relative):
    if (not isinstance(value, str) or not value or len(value) > MAX_SOURCE
            or any(ord(character) < 32 or ord(character) == 127 for character in value)):
        raise ValidationError("Invalid external launch target.")
    if value.lower().startswith("magnet:"):
        validate_magnet_uri(value)
        return value
    # Do not accept switches, URLs, device names or other file types.
    if value.startswith("-") or "://" in value:
        raise ValidationError("Only a local .torrent file or magnet URI can be opened.")
    path = Path(value)
    validate_local_path(path)
    if path.suffix.lower() != ".torrent":
        raise ValidationError("Only a local .torrent file or magnet URI can be opened.")
    if not path.is_absolute():
        if not allow_relative:
            raise ValidationError("A forwarded torrent path must be absolute.")
        path = path.absolute()
    validate_local_path(path)
    if len(str(path)) > MAX_SOURCE:
        raise ValidationError("External launch target is too long.")
    # Do not inspect or register a transfer during IPC. The import dialog
    # performs the existing file/metadata validation after the user sees it.
    return path


def parse_launch_arguments(arguments):
    """Parse argv excluding executable name; refuse arbitrary options."""
    if not arguments:
        return LaunchRequest()
    if len(arguments) == 2 and arguments[0] == "--open":
        return LaunchRequest(_source(arguments[1], allow_relative=True))
    if len(arguments) == 1 and not arguments[0].startswith("-"):
        return LaunchRequest(_source(arguments[0], allow_relative=True))
    raise ValidationError(f"Usage: {EXECUTABLE_NAME} [--open] <.torrent file or magnet URI>.")


def encode_request(request):
    if not isinstance(request, LaunchRequest):
        raise ValidationError("Invalid launch request.")
    if request.source is None:
        value = None
    elif isinstance(request.source, (str, Path)):
        value = str(request.source)
        _source(value, allow_relative=False)
    else:
        raise ValidationError("Invalid launch request.")
    try:
        frame = json.dumps({"version": 1, "source": value}, ensure_ascii=False,
                           separators=(",", ":")).encode("utf-8") + b"\n"
    except (UnicodeError, ValueError) as error:
        raise ValidationError("Invalid launch request encoding.") from error
    if len(frame) > MAX_FRAME:
        raise ValidationError("External launch request is too large.")
    return frame


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate launch field.")
        result[key] = value
    return result


def decode_request(frame):
    if (not isinstance(frame, bytes) or not frame.endswith(b"\n")
            or frame.count(b"\n") != 1 or len(frame) > MAX_FRAME):
        raise ValidationError("Invalid external launch framing.")
    try:
        record = json.loads(frame.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, ValueError, RecursionError) as error:
        raise ValidationError("Invalid external launch data.") from error
    if (not isinstance(record, dict) or set(record) != {"version", "source"}
            or type(record["version"]) is not int or record["version"] != 1):
        raise ValidationError("Unsupported external launch request.")
    value = record["source"]
    return LaunchRequest(None if value is None else _source(value, allow_relative=False))


def server_name(data_directory):
    # A different per-user data directory means a different single instance.
    identity = os.path.normcase(str(Path(data_directory).resolve()))
    digest = hashlib.sha256(os.fsencode(identity)).hexdigest()[:32]
    return f"{LAUNCH_SERVER_NAMESPACE}-{digest}"
