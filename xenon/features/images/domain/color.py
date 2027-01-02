"""Bounded sRGB tone tables and display-referred chroma adjustment."""

import math

from xenon.features.images.domain.models import ColorAdjustment
from xenon.shared.errors import ValidationError

_LUMA = (0.2126, 0.7152, 0.0722)
_SCALE = 1024


def _linear(value):
    value /= 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _srgb(value):
    value = min(1.0, max(0.0, value))
    return 12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055


def tone_tables(adjustment: ColorAdjustment) -> tuple[bytes, bytes, bytes]:
    """Exposure and RGB gains in linear light; brightness/contrast in sRGB."""
    exposure = 2 ** (adjustment.exposure / 100)
    contrast = adjustment.contrast / 100
    brightness = adjustment.brightness / 100
    tables = []
    for gain in (adjustment.red, adjustment.green, adjustment.blue):
        tables.append(bytes(max(0, min(255, round(255 * (
            (_srgb(_linear(value) * exposure * gain / 100) - 0.5) * contrast + 0.5 + brightness
        )))) for value in range(256)))
    return tuple(tables)


def chroma_tables(adjustment: ColorAdjustment):
    """Rec.709 luma-preserving chroma rotation and saturation.

    Derive the RGB matrix from basis vectors, then precompute three
    contribution lookups for each output channel. No per-pixel trig.
    """
    if adjustment.hue == 0 and adjustment.saturation == 100:
        return None
    angle = math.radians(adjustment.hue)
    cosine, sine = math.cos(angle), math.sin(angle)
    saturation = adjustment.saturation / 100
    kr, kg, kb = _LUMA
    basis = []
    for r, g, b in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
        y = kr*r + kg*g + kb*b
        u, v = (b-y)/(2*(1-kb)), (r-y)/(2*(1-kr))
        u, v = saturation*(u*cosine-v*sine), saturation*(u*sine+v*cosine)
        red, blue = y + 2*(1-kr)*v, y + 2*(1-kb)*u
        green = (y - kr*red - kb*blue)/kg
        basis.append((red, green, blue))
    return tuple(tuple(tuple(round(coefficient * _SCALE * value)
                             for value in range(256)) for coefficient in row)
                 for row in zip(*basis))


class ColorProcessor:
    """Process bounded straight-RGBA byte blocks, preserving alpha exactly."""

    def __init__(self, adjustment: ColorAdjustment):
        if not isinstance(adjustment, ColorAdjustment):
            raise ValidationError("Invalid image color adjustment.")
        self._tone = tone_tables(adjustment)
        self._chroma = chroma_tables(adjustment)
        self._identity = adjustment == ColorAdjustment()

    def apply(self, rgba: bytes) -> bytes:
        if len(rgba) % 4:
            raise ValidationError("The image pixel block is not RGBA.")
        if self._identity:
            return rgba
        red, green, blue = (rgba[index::4].translate(table) for index, table in enumerate(self._tone))
        result = bytearray(len(rgba))
        if self._chroma is None:
            result[0::4], result[1::4], result[2::4] = red, green, blue
        else:
            for index, (r, g, b) in enumerate(self._chroma):
                # The matrix extrema bound every sum. An indexed clipping
                # table avoids two Python function calls for every channel.
                lower = (min(r) + min(g) + min(b) + _SCALE // 2) // _SCALE
                upper = (max(r) + max(g) + max(b) + _SCALE // 2) // _SCALE
                offset = max(0, -lower)
                clip = bytes(offset) + bytes(range(256)) + bytes([255]) * max(0, upper - 255)
                result[index::4] = bytes(
                    clip[(r[rv] + g[gv] + b[bv] + _SCALE // 2) // _SCALE + offset]
                    for rv, gv, bv in zip(red, green, blue)
                )
        result[3::4] = rgba[3::4]
        return bytes(result)
