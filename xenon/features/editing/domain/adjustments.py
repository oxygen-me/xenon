"""Immutable, source-relative spatial and per-stream audio adjustments."""

from dataclasses import dataclass
import math

from xenon.shared.errors import ValidationError


@dataclass(frozen=True)
class VideoGeometry:
    """Encoded dimensions and orthogonal display rotation from inspection."""

    width: int
    height: int
    rotation_degrees: int = 0

    def __post_init__(self):
        if (type(self.width) is not int or type(self.height) is not int
                or min(self.width, self.height) <= 0
                or type(self.rotation_degrees) is not int
                or self.rotation_degrees not in (0, 90, 180, 270)):
            raise ValidationError("Invalid source video geometry.")

    @classmethod
    def from_inspection(cls, width, height, rotation):
        if (type(width) is not int or type(height) is not int or min(width, height) <= 0
                or type(rotation) not in (int, float) or not math.isfinite(rotation)
                or rotation % 90 != 0):
            return None
        return cls(width, height, int(rotation % 360))

    @property
    def oriented_size(self) -> tuple[int, int]:
        if self.rotation_degrees in (90, 270):
            return self.height, self.width
        return self.width, self.height


@dataclass(frozen=True)
class CropRect:
    """Even pixel rectangle in the auto-oriented source, before user rotation."""

    left: int
    top: int
    width: int
    height: int

    def __post_init__(self):
        if (any(type(value) is not int or value % 2
                for value in (self.left, self.top, self.width, self.height))
                or min(self.left, self.top) < 0 or min(self.width, self.height) < 2):
            raise ValidationError("Crop coordinates and positive dimensions must be even pixels.")


@dataclass(frozen=True)
class VideoAdjustment:
    """Crop, clockwise rotation, then output-oriented horizontal/vertical flips."""

    crop: CropRect | None = None
    rotation: int = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False

    def __post_init__(self):
        if self.crop is not None and not isinstance(self.crop, CropRect):
            raise ValidationError("Invalid crop rectangle.")
        if type(self.rotation) is not int or self.rotation not in (0, 90, 180, 270):
            raise ValidationError("Rotation must be 0, 90, 180 or 270 degrees.")
        if type(self.flip_horizontal) is not bool or type(self.flip_vertical) is not bool:
            raise ValidationError("Invalid flip setting.")

    @property
    def active(self) -> bool:
        return bool(self.crop or self.rotation or self.flip_horizontal or self.flip_vertical)


@dataclass(frozen=True)
class AudioAdjustment:
    """Linear amplitude gain and mute for an inspected source stream index."""

    stream_index: int
    gain_percent: int = 100
    muted: bool = False

    def __post_init__(self):
        if type(self.stream_index) is not int or self.stream_index < 0:
            raise ValidationError("Invalid audio stream index.")
        if type(self.gain_percent) is not int or not 0 <= self.gain_percent <= 200:
            raise ValidationError("Audio gain must be between 0 and 200 percent.")
        if type(self.muted) is not bool:
            raise ValidationError("Invalid audio mute setting.")

    @property
    def active(self) -> bool:
        return self.muted or self.gain_percent != 100


@dataclass(frozen=True)
class EditAdjustments:
    """One retained video lane and zero or more retained audio stream settings."""

    video: VideoAdjustment = VideoAdjustment()
    audio: tuple[AudioAdjustment, ...] = ()

    def __post_init__(self):
        if not isinstance(self.video, VideoAdjustment):
            raise ValidationError("Invalid video adjustment.")
        if not isinstance(self.audio, tuple) or any(not isinstance(item, AudioAdjustment) for item in self.audio):
            raise ValidationError("Invalid audio adjustments.")
        if len({item.stream_index for item in self.audio}) != len(self.audio):
            raise ValidationError("Duplicate audio adjustment.")

    @property
    def active(self) -> bool:
        return self.video.active or any(item.active for item in self.audio)


def transformed_size(geometry: VideoGeometry | None, adjustment: VideoAdjustment) -> tuple[int, int]:
    if not isinstance(geometry, VideoGeometry):
        raise ValidationError("Spatial adjustments require known video dimensions and orientation.")
    width, height = geometry.oriented_size
    if adjustment.crop:
        crop = adjustment.crop
        if crop.left + crop.width > width or crop.top + crop.height > height:
            raise ValidationError("The crop extends outside the source frame.")
        width, height = crop.width, crop.height
    if adjustment.rotation in (90, 270):
        width, height = height, width
    return width, height


def validate_adjustments(source, adjustments: EditAdjustments, *, precise: bool) -> None:
    if not isinstance(adjustments, EditAdjustments):
        raise ValidationError("Invalid editor adjustments.")
    if adjustments.active and not precise:
        raise ValidationError("Media adjustments require precise export.")
    if adjustments.video.active:
        if source.video_track is None:
            raise ValidationError("Video adjustments require a retained video lane.")
        transformed_size(source.video_geometry, adjustments.video)
    known = {track.index for track in source.audio_tracks}
    if any(item.stream_index not in known for item in adjustments.audio):
        raise ValidationError("Audio adjustments must refer to retained source audio streams.")
