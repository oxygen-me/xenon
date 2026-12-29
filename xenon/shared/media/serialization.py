"""Serialization of structured media information."""

import json

from dataclasses import asdict

from xenon.shared.media.models import MediaInfo


def serialize_media_info(media: MediaInfo) -> str:
    """Serialize media information as formatted JSON."""

    return json.dumps(
        asdict(media),
        ensure_ascii=False,
        allow_nan=False,
        indent=4,
    )