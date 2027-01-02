"""Bounded, immutable still-image editing contracts (no Qt dependency)."""

from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from xenon.shared.errors import ValidationError
from xenon.shared.files.identity import SourceIdentity

MAX_IMAGE_EDGE = 16384
MAX_IMAGE_PIXELS = 24_000_000
MAX_ENCODED_BYTES = 128 * 1024 * 1024


class StillFormat(StrEnum):
    PNG = "png"
    JPEG = "jpeg"
    WEBP = "webp"
    BMP = "bmp"

    @property
    def preserves_alpha(self):
        return self in (StillFormat.PNG, StillFormat.WEBP)


STILL_FORMATS = MappingProxyType({
    ".png": StillFormat.PNG, ".jpg": StillFormat.JPEG, ".jpeg": StillFormat.JPEG,
    ".webp": StillFormat.WEBP, ".bmp": StillFormat.BMP,
})


def _integer(value, minimum, maximum, label):
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValidationError(f"{label} must be an integer between {minimum} and {maximum}.")


@dataclass(frozen=True)
class ImageSize:
    width: int
    height: int

    def __post_init__(self):
        _integer(self.width, 1, MAX_IMAGE_EDGE, "Image width")
        _integer(self.height, 1, MAX_IMAGE_EDGE, "Image height")
        if self.width * self.height > MAX_IMAGE_PIXELS:
            raise ValidationError("Images must contain no more than 24 million pixels.")

    @property
    def pixels(self):
        return self.width * self.height


@dataclass(frozen=True)
class ImageSource:
    identity: SourceIdentity
    format: StillFormat
    size: ImageSize  # Auto-oriented decoded source dimensions.
    has_alpha: bool

    def __post_init__(self):
        if (not isinstance(self.identity, SourceIdentity)
                or not isinstance(self.format, StillFormat)
                or not isinstance(self.size, ImageSize) or type(self.has_alpha) is not bool):
            raise ValidationError("Invalid inspected image source.")
        if (not isinstance(self.identity.path, Path)
                or STILL_FORMATS.get(self.identity.path.suffix.casefold()) is not self.format):
            raise ValidationError("Unsupported image source format.")
        _integer(self.identity.size, 1, MAX_ENCODED_BYTES, "Encoded image size")

    @property
    def path(self):
        return self.identity.path


@dataclass(frozen=True)
class ImageCrop:
    left: int
    top: int
    width: int
    height: int

    def __post_init__(self):
        _integer(self.left, 0, MAX_IMAGE_EDGE - 1, "Crop left")
        _integer(self.top, 0, MAX_IMAGE_EDGE - 1, "Crop top")
        ImageSize(self.width, self.height)


@dataclass(frozen=True)
class SpatialAdjustment:
    """Crop in oriented source coordinates, rotate clockwise, flip, resize."""

    crop: ImageCrop | None = None
    rotation: int = 0
    flip_horizontal: bool = False
    flip_vertical: bool = False
    resize: ImageSize | None = None

    def __post_init__(self):
        if self.crop is not None and not isinstance(self.crop, ImageCrop):
            raise ValidationError("Invalid image crop.")
        if type(self.rotation) is not int or self.rotation not in (0, 90, 180, 270):
            raise ValidationError("Image rotation must be a quarter turn.")
        if type(self.flip_horizontal) is not bool or type(self.flip_vertical) is not bool:
            raise ValidationError("Invalid image flip.")
        if self.resize is not None and not isinstance(self.resize, ImageSize):
            raise ValidationError("Invalid image resize.")


@dataclass(frozen=True)
class ColorAdjustment:
    """Exposure in hundredths of a stop; other values use integer display controls."""

    exposure: int = 0
    brightness: int = 0
    contrast: int = 100
    saturation: int = 100
    hue: int = 0
    red: int = 100
    green: int = 100
    blue: int = 100

    def __post_init__(self):
        _integer(self.exposure, -300, 300, "Exposure")
        _integer(self.brightness, -100, 100, "Brightness")
        _integer(self.contrast, 0, 200, "Contrast")
        _integer(self.saturation, 0, 200, "Saturation")
        _integer(self.hue, -180, 180, "Hue")
        for name in ("red", "green", "blue"):
            _integer(getattr(self, name), 0, 200, f"{name.capitalize()} balance")


@dataclass(frozen=True)
class ImageAdjustments:
    spatial: SpatialAdjustment = SpatialAdjustment()
    color: ColorAdjustment = ColorAdjustment()

    def __post_init__(self):
        if not isinstance(self.spatial, SpatialAdjustment) or not isinstance(self.color, ColorAdjustment):
            raise ValidationError("Invalid image adjustments.")


def adjusted_size(size: ImageSize, adjustment: SpatialAdjustment) -> ImageSize:
    if not isinstance(size, ImageSize) or not isinstance(adjustment, SpatialAdjustment):
        raise ValidationError("Invalid image geometry.")
    width, height = size.width, size.height
    crop = adjustment.crop
    if crop is not None:
        if crop.left + crop.width > width or crop.top + crop.height > height:
            raise ValidationError("The crop extends outside the image.")
        width, height = crop.width, crop.height
    if adjustment.rotation in (90, 270):
        width, height = height, width
    return adjustment.resize or ImageSize(width, height)


@dataclass(frozen=True)
class ImageExportRequest:
    source: ImageSource
    output_path: Path
    adjustments: ImageAdjustments = ImageAdjustments()
    quality: int = 90
    # Opaque formats require explicit RGB background for an alpha-bearing source.
    background: tuple[int, int, int] | None = None
    overwrite: bool = False
    expected_destination_identity: tuple[int, int, int, int, int] | None = None

    @property
    def output_format(self):
        return STILL_FORMATS.get(self.output_path.suffix.casefold()) if isinstance(self.output_path, Path) else None


@dataclass(frozen=True)
class ImageExportResult:
    source: ImageSource
    output_path: Path
    output_format: StillFormat
    output_size: ImageSize
    output_bytes: int
    adjustments: ImageAdjustments
    elapsed_time: float
