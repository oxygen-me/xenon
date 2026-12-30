"""Translate optional, human-readable Library filter bounds into domain values."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, localcontext
import re

from xenon.features.library.domain.models import (
    MAX_LIBRARY_VALUE, LibraryFilters, codec_filter_key, extension_filter_key,
    validate_library_filters,
)
from xenon.shared.errors import ValidationError


_SIZE_UNITS = {"b": 1, "kb": 1000, "mb": 1000**2, "gb": 1000**3, "tb": 1000**4,
               "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4}
_NUMBER = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"


def parse_size(text: str, *, upper: bool) -> int | None:
    text = text.strip()
    if not text:
        return None
    match = re.fullmatch(rf"({_NUMBER})\s*([A-Za-z]+)?", text) if len(text) <= 64 else None
    if match is None or (unit := (match[2] or "MiB").casefold()) not in _SIZE_UNITS:
        raise ValidationError("Enter a size such as 10 MiB, 2 GB or 500 B.")
    with localcontext() as context:
        context.prec = 100
        value = Decimal(match[1]) * _SIZE_UNITS[unit]
        return int(value.to_integral_value(rounding=ROUND_FLOOR if upper else ROUND_CEILING))


def parse_duration(text: str) -> float | None:
    text = text.strip()
    if not text:
        return None
    if len(text) <= 64:
        parts = text.split(":")
        if len(parts) == 1 and re.fullmatch(_NUMBER, parts[0]):
            return float(Decimal(parts[0]))
        if (len(parts) in (2, 3) and all(re.fullmatch(r"[0-9]+", part) for part in parts[:-1])
                and re.fullmatch(_NUMBER, parts[-1])):
            seconds = Decimal(parts[-1])
            minutes = int(parts[-2])
            if seconds < 60 and (len(parts) == 2 or minutes < 60):
                hours = int(parts[0]) if len(parts) == 3 else 0
                return float(hours * 3600 + minutes * 60 + seconds)
    raise ValidationError("Enter duration in seconds, m:ss or h:mm:ss.")


def parse_modified(text: str, *, upper: bool) -> int | None:
    text = text.strip()
    if not text:
        return None
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
            raise ValueError
        day = date.fromisoformat(text)
        first = datetime.fromtimestamp(0).date()
        last = datetime.fromtimestamp(MAX_LIBRARY_VALUE // 1_000_000_000).date()
        if not first <= day <= last:
            raise ValueError
        if not upper and day == first:
            return 0
        if upper and day == last:
            return MAX_LIBRARY_VALUE
        boundary = datetime.combine(day + timedelta(days=int(upper)), time.min)
        # Local calendar days can be 23 or 25 hours. Calculate the next local
        # midnight rather than adding 86400 seconds to the first midnight.
        ns = int(boundary.timestamp()) * 1_000_000_000 - int(upper)
        return min(MAX_LIBRARY_VALUE, max(0, ns))
    except (ValueError, OSError, OverflowError) as error:
        raise ValidationError("Enter a valid modification date in YYYY-MM-DD format.") from error


def parse_filter_fields(*, extensions="", location="", codecs="", min_size="", max_size="",
                        min_duration="", max_duration="", min_modified="", max_modified=""):
    def tokens(text, key):
        if not text.strip():
            return ()
        return tuple(dict.fromkeys(key(value) for value in text.split(",")))

    filters = LibraryFilters(
        extensions=tokens(extensions, extension_filter_key),
        location=location.strip(),
        codecs=tokens(codecs, codec_filter_key),
        min_size=parse_size(min_size, upper=False),
        max_size=parse_size(max_size, upper=True),
        min_duration=parse_duration(min_duration),
        max_duration=parse_duration(max_duration),
        min_modified_ns=parse_modified(min_modified, upper=False),
        max_modified_ns=parse_modified(max_modified, upper=True),
    )
    validate_library_filters(filters)
    return filters


def size_bound_text(value):
    if value is None:
        return ""
    for unit in ("TiB", "GiB", "MiB", "KiB"):
        scale = _SIZE_UNITS[unit.casefold()]
        if value and value % scale == 0:
            return f"{value // scale} {unit}"
    return f"{value} B"


def duration_bound_text(value):
    return "" if value is None else format(Decimal(str(value)), "f")


def modified_bound_text(value):
    return "" if value is None else datetime.fromtimestamp(value // 1_000_000_000).date().isoformat()
