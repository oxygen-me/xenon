"""Local-only conversion batch review and source/destination safety."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from xenon.features.conversion.domain.models import StreamMode
from xenon.features.conversion.validation.batch import (
    ConversionBatchEntry, ConversionBatchPolicy, capture_batch_source,
    review_conversion_batch, suggest_batch_filename,
)
from xenon.shared.media.capabilities import CodecCapability, CodecType, FFmpegCapabilities, FormatCapability
from xenon.shared.media.models import AudioStream, MediaFormat, MediaInfo, SubtitleStream, VideoStream
from xenon.shared.tasks.destinations import DestinationClaim, DestinationReservations


def capabilities():
    return FFmpegCapabilities(
        encoders=tuple(CodecCapability(name, kind, name, "") for kind, name in (
            (CodecType.VIDEO, "libx264"), (CodecType.VIDEO, "libvpx-vp9"),
            (CodecType.AUDIO, "aac"), (CodecType.AUDIO, "libopus"),
            (CodecType.AUDIO, "libmp3lame"), (CodecType.SUBTITLE, "mov_text"),
        )),
        muxers=tuple(FormatCapability((name,), name) for name in ("mp4", "matroska", "webm", "mp3")),
    )


def media(path, *, video="h264", audio="aac", subtitle=None):
    streams = []
    if video:
        streams.append(VideoStream(len(streams), "video", video))
    if audio:
        streams.append(AudioStream(len(streams), "audio", audio))
    if subtitle:
        streams.append(SubtitleStream(len(streams), "subtitle", subtitle))
    return MediaInfo(MediaFormat(str(path), duration=2), tuple(streams))


class TestConversionBatch(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name).resolve()
        self.capabilities = capabilities()
        self.policy = ConversionBatchPolicy()

    def entry(self, name="source.mkv", **kwargs):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"source data")
        return ConversionBatchEntry(
            path, suggest_batch_filename(path, ".mp4"),
            media=media(path, **kwargs), source=capture_batch_source(path),
            inspection_status="Inspected",
        )

    def review(self, entries, policy=None, directory=None, **kwargs):
        return review_conversion_batch(tuple(entries), directory, policy or self.policy,
                                       self.capabilities, **kwargs)

    def test_per_source_automatic_policy(self):
        first = self.entry("first.mkv")
        second = self.entry("second.webm", video="vp9", audio="opus", subtitle="subrip")
        first_row, second_row = self.review((first, second))
        self.assertEqual(first_row.request.video.mode, StreamMode.COPY)
        self.assertEqual(first_row.request.audio.mode, StreamMode.COPY)
        self.assertEqual(second_row.request.video.encoder, "libx264")
        self.assertEqual(second_row.request.audio.encoder, "aac")
        self.assertEqual(second_row.request.subtitles.encoder, "mov_text")

    def test_copy_only_and_explicit_encoder(self):
        entry = self.entry(video="vp9")
        (review,) = self.review((entry,), replace(self.policy, video="copy"))
        self.assertIsNone(review.request)
        self.assertIn("Cannot copy video", review.status)
        (review,) = self.review((entry,), replace(self.policy, video="encode:libx264"))
        self.assertEqual(review.request.video.encoder, "libx264")
        (review,) = self.review((entry,), replace(self.policy, video="encode:libvpx-vp9"))
        self.assertIsNone(review.request)

    def test_audio_only_explicit_discard_and_missing_tracks(self):
        first = replace(self.entry("video.mkv"), filename="video.converted.mp3")
        policy = ConversionBatchPolicy(".mp3", video="discard", subtitles="discard")
        (review,) = self.review((first,), policy)
        self.assertEqual(review.request.video.mode, StreamMode.DISCARD)
        self.assertEqual(review.request.audio.encoder, "libmp3lame")
        silent = replace(self.entry("silent.mkv", audio=None), filename="silent.converted.mp3")
        (review,) = self.review((silent,), policy)
        self.assertIsNone(review.request)

    def test_container_requires_explicit_discard(self):
        entry = replace(self.entry(), filename="source.mp3")
        (review,) = self.review((entry,), ConversionBatchPolicy(".mp3"))
        self.assertIsNone(review.request)
        self.assertIn("Discard", review.status)

    def test_absent_stream_does_not_require_encoder(self):
        entry = self.entry(video=None)
        (review,) = self.review((entry,), replace(self.policy, video="encode:libx264"))
        self.assertEqual(review.request.video.mode, StreamMode.DISCARD)
        self.assertEqual(review.request.audio.mode, StreamMode.COPY)

    def test_shared_folder_duplicates_and_exclusion(self):
        first = self.entry("a/clip.mkv")
        second = self.entry("b/CLIP.mov")
        self.assertTrue(all(r.request for r in self.review((first, second))))
        reviews = self.review((first, second), directory=self.folder)
        self.assertTrue(all("Duplicate" in r.status and r.request is None for r in reviews))
        reviews = self.review((first, replace(second, included=False)), directory=self.folder)
        self.assertIsNotNone(reviews[0].request)

    def test_output_cannot_target_any_input_even_excluded(self):
        first = self.entry("first.mkv")
        second = self.entry("second.mp4")
        first = replace(first, filename=second.path.name)
        (review, _) = self.review((first, replace(second, included=False)))
        self.assertIn("batch input", review.status)
        self.assertIsNone(review.request)

    def test_stale_source_invalidates_inspection(self):
        entry = self.entry()
        entry.path.write_bytes(b"changed after inspection")
        (review,) = self.review((entry,))
        self.assertIsNone(review.request)
        self.assertIsNone(review.entry.media)
        self.assertIsNone(review.entry.source)
        self.assertIn("Input changed", review.status)

    def test_overwrite_requires_matching_file_snapshot(self):
        entry = self.entry()
        output = entry.path.with_name(entry.filename)
        output.write_bytes(b"existing")
        (review,) = self.review((entry,))
        self.assertTrue(review.needs_replace)
        self.assertIsNone(review.request)
        entry = replace(entry, replacement=review.claim)
        (review,) = self.review((entry,))
        self.assertTrue(review.request.overwrite)
        output.write_bytes(b"changed externally")
        (review,) = self.review((entry,))
        self.assertIsNone(review.entry.replacement)
        self.assertIsNone(review.request)

    def test_reserved_source_and_output(self):
        entry = self.entry()
        reservations = DestinationReservations()
        reservations.reserve_many({"writer": entry.source.file})
        (review,) = self.review((entry,), source_reserved=reservations.conflicts_with_source)
        self.assertIn("Input reserved", review.status)
        reservations.release("writer")
        reservations.reserve_many({"other": DestinationClaim.capture(entry.path.with_name(entry.filename))})
        (review,) = self.review((entry,), is_reserved=reservations.conflicts_with_output)
        self.assertIn("Output reserved", review.status)

    def test_invalid_name_or_wrong_extension(self):
        entry = self.entry()
        for name in ("../escape.mp4", "CON.mp4", "output.mkv", "output.mp4:stream"):
            (review,) = self.review((replace(entry, filename=name),))
            self.assertIsNone(review.request)
