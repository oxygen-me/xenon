"""Validate trim requests and non-destructive local destinations."""

from pathlib import Path
import stat

from xenon.features.editing.domain.models import EditExportMode, EditRequest, EditSource, EditTrack, TrimRange
from xenon.features.editing.validation.source import (
    MAX_DURATION_MS, validate_timeline_origin, verify_source_identity,
)
from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import (
    inspect_ordinary_local_path, validate_absolute_local_path,
)


def validate_trim_range(trim: TrimRange, duration_ms: int) -> None:
    if not isinstance(trim, TrimRange):
        raise ValidationError("Invalid trim range.")
    if type(duration_ms) is not int or not 1 <= duration_ms <= MAX_DURATION_MS:
        raise ValidationError("Invalid source timeline duration.")
    if type(trim.start_ms) is not int or type(trim.end_ms) is not int:
        raise ValidationError("Trim positions must be whole milliseconds.")
    if not 0 <= trim.start_ms < trim.end_ms <= duration_ms:
        raise ValidationError("The trim range must be inside the source duration and nonempty.")


def validate_edit_request(request: EditRequest) -> None:
    """Validate the user-editable settings without starting any work."""
    if not isinstance(request, EditRequest) or not isinstance(request.source, EditSource):
        raise ValidationError("Invalid editor request or source.")
    if not isinstance(request.mode, EditExportMode):
        raise ValidationError("Unknown editor export mode.")
    if type(request.overwrite) is not bool or type(request.acknowledge_omitted_tracks) is not bool:
        raise ValidationError("Invalid export confirmation.")
    validate_trim_range(request.trim, request.source.duration_ms)

    _validate_source_tracks(request.source)
    validate_timeline_origin(request.source.start_time_seconds)
    if request.source.omitted_tracks and not request.acknowledge_omitted_tracks:
        raise ValidationError("Confirm that unsupported streams will be omitted from the export.")

    verify_source_identity(request.source.identity)
    validate_edit_destination(request.source, request.output_path, overwrite=request.overwrite)



def _validate_source_tracks(source: EditSource) -> None:
    if not isinstance(source.audio_tracks, tuple) or not isinstance(source.omitted_tracks, tuple):
        raise ValidationError("Invalid source track collection.")
    typed_tracks = (
        ((source.video_track, "video"),) if source.video_track is not None else ()
    ) + tuple((track, "audio") for track in source.audio_tracks)
    if not typed_tracks:
        raise ValidationError("At least one editable stream is required.")

    indices = set()
    for track, expected_kind in typed_tracks + tuple((track, None) for track in source.omitted_tracks):
        if not isinstance(track, EditTrack) or type(track.index) is not int or track.index < 0:
            raise ValidationError("Invalid source track.")
        if track.index in indices:
            raise ValidationError("Duplicate source track index.")
        indices.add(track.index)
        if not isinstance(track.kind, str) or not track.kind:
            raise ValidationError("Invalid source track type.")
        if expected_kind is not None and (
            track.kind != expected_kind or not isinstance(track.codec, str) or not track.codec
        ):
            raise ValidationError("Invalid retained source track.")
        if track.codec is not None and not isinstance(track.codec, str):
            raise ValidationError("Invalid source track codec.")


def validate_edit_destination(source: EditSource, destination: Path, *, overwrite: bool) -> None:
    """Reject input aliases, linked ancestors, incomplete paths and unsafe overwrites."""
    validate_absolute_local_path(destination)
    if source.path == destination:
        raise ValidationError("The original file cannot be overwritten.")
    try:
        parent = inspect_ordinary_local_path(destination.parent)
        if not stat.S_ISDIR(parent.st_mode):
            raise ValidationError("The output directory is invalid.")

        try:
            info = inspect_ordinary_local_path(destination)
        except FileNotFoundError:
            # A new filename in an ordinary existing directory is valid.
            return
        if not stat.S_ISREG(info.st_mode):
            raise ValidationError("The output destination is not a regular file.")
        if source.path.samefile(destination):
            raise ValidationError("The original file cannot be overwritten through an alias.")
        if not overwrite:
            raise ValidationError("The output already exists. Confirm replacement first.")
    except OSError as error:
        raise ValidationError("Unable to validate the output destination.") from error
