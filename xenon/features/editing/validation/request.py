"""Validate edit requests and non-destructive local destinations."""

from pathlib import Path
import stat

from xenon.features.editing.domain.adjustments import validate_adjustments
from xenon.features.editing.domain.export import output_source
from xenon.features.editing.domain.models import (
    EditExportMode, EditRequest, EditSource, EditTrack, ExportRequest, SequenceEditRequest, TimelineEditRequest, MAX_DURATION_MS,
)
from xenon.features.editing.validation.source import (
    validate_timeline_origin, verify_source_identity,
)
from xenon.features.editing.domain.multitrack import EditTimeline
from xenon.features.editing.domain.timeline import ClipTrack, validate_trim_range
from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import (
    inspect_ordinary_local_path, validate_absolute_local_path,
)


def validate_edit_request(request: ExportRequest) -> None:
    """Validate the user-editable settings without starting any work."""
    if not isinstance(request, (EditRequest, SequenceEditRequest, TimelineEditRequest)) or not isinstance(request.source, EditSource):
        raise ValidationError("Invalid editor request or source.")
    if not isinstance(request.mode, EditExportMode):
        raise ValidationError("Unknown editor export mode.")
    if type(request.overwrite) is not bool or type(request.acknowledge_omitted_tracks) is not bool:
        raise ValidationError("Invalid export confirmation.")
    if isinstance(request, TimelineEditRequest):
        timeline = request.timeline
        if not isinstance(timeline, EditTimeline) or len(timeline.sources) != 1:
            raise ValidationError("Independent export currently accepts one inspected source.")
        if timeline.sources[0].media != request.source:
            raise ValidationError("The timeline does not match the inspected source.")
        if request.mode is not EditExportMode.PRECISE:
            raise ValidationError("Independent timelines require precise export.")
        if not timeline.duration_ms:
            raise ValidationError("Add or retain at least one clip before exporting.")
        if timeline.duration_ms > MAX_DURATION_MS // 1000:
            raise ValidationError("The arranged timeline exceeds FFmpeg's supported duration.")
    elif isinstance(request, SequenceEditRequest):
        if (not isinstance(request.track, ClipTrack)
                or request.track.source_duration_ms != request.source.duration_ms):
            raise ValidationError("The clip timeline does not match the inspected source.")
        if not request.track.clips:
            raise ValidationError("Add or retain at least one clip before exporting.")
        if request.mode is not EditExportMode.PRECISE:
            raise ValidationError("Arranged timelines require precise export.")
        # FFmpeg duration options use signed 64-bit microseconds.
        if request.duration_ms > MAX_DURATION_MS // 1000:
            raise ValidationError("The arranged timeline exceeds FFmpeg's supported duration.")
    else:
        validate_trim_range(request.trim, request.source.duration_ms)

    _validate_source_tracks(request.source)
    validate_adjustments(output_source(request), request.adjustments,
                         precise=request.mode is EditExportMode.PRECISE)
    validate_timeline_origin(request.source.start_time_seconds)
    if request.source.omitted_tracks and not request.acknowledge_omitted_tracks:
        raise ValidationError("Confirm that unsupported streams will be omitted from the export.")

    verify_source_identity(request.source.identity)
    expected = request.expected_destination_identity
    if expected is not None and (not request.overwrite or not isinstance(expected, tuple)
                                 or len(expected) != 5 or any(type(value) is not int for value in expected)):
        raise ValidationError("Invalid export replacement confirmation.")
    validate_edit_destination(request.source, request.output_path, overwrite=request.overwrite,
                              expected_identity=expected)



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


def validate_edit_destination(source: EditSource, destination: Path, *, overwrite: bool,
                              expected_identity: tuple[int, int, int, int, int] | None = None) -> None:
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
            if expected_identity is not None:
                raise ValidationError("The confirmed export destination changed. Configure export again.")
            # A new filename in an ordinary existing directory is valid.
            return
        if not stat.S_ISREG(info.st_mode):
            raise ValidationError("The output destination is not a regular file.")
        if source.path.samefile(destination):
            raise ValidationError("The original file cannot be overwritten through an alias.")
        if expected_identity is not None and expected_identity != (
            info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns
        ):
            raise ValidationError("The confirmed export destination changed. Configure export again.")
        if not overwrite:
            raise ValidationError("The output already exists. Confirm replacement first.")
    except OSError as error:
        raise ValidationError("Unable to validate the output destination.") from error
