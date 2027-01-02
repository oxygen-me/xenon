"""Qt 6 frame presentation metadata and spatial edits share one order."""

from PySide6.QtGui import QColor, QImage
from PySide6.QtMultimedia import QVideoFrame, QVideoSink

from xenon.features.editing.domain.adjustments import CropRect, VideoAdjustment, VideoGeometry
from xenon.features.editing.presentation.adjusted_video import oriented_frame_image, transform_image


def test_qt_frame_orientation_before_user_crop_and_rotation(qapp):
    image = QImage(8, 6, QImage.Format.Format_RGB32)
    for x in range(8):
        for y in range(6):
            image.setPixelColor(x, y, QColor(x * 20, y * 30, 0))

    # This test uses a genuine Qt frame (not the mocked media player).
    frame = QVideoFrame(image)
    frame.setRotation(type(frame.rotation())(90))
    frame.setMirrored(True)
    sink = QVideoSink()
    sink.setVideoFrame(frame)
    oriented = oriented_frame_image(sink.videoFrame())
    assert (oriented.width(), oriented.height()) == (6, 8)
    for x, y in ((0, 0), (5, 7), (2, 3)):
        assert oriented.pixelColor(x, y) == image.pixelColor(y, x)

    # Crop after native presentation orientation; rotate the result.
    geometry = VideoGeometry(8, 6, 270)
    adjustment = VideoAdjustment(CropRect(2, 2, 4, 6), 90)
    transformed = transform_image(oriented, geometry, adjustment)
    assert (transformed.width(), transformed.height()) == (6, 4)
    for x, y in ((0, 0), (5, 3), (2, 2)):
        assert transformed.pixelColor(x, y) == image.pixelColor(7 - x, 2 + y)

def test_user_flip_directions_preserve_source_pixels(qapp):
    image = QImage(8, 6, QImage.Format.Format_RGB32)
    for x in range(8):
        for y in range(6):
            image.setPixelColor(x, y, QColor(x * 20, y * 30, 0))

    geometry = VideoGeometry(8, 6)
    for horizontal, vertical in ((False, False), (True, False), (False, True), (True, True)):
        adjustment = VideoAdjustment(flip_horizontal=horizontal, flip_vertical=vertical)
        output = transform_image(image, geometry, adjustment)
        assert (output.width(), output.height()) == (8, 6)
        for x in range(8):
            for y in range(6):
                source_x = 7 - x if horizontal else x
                source_y = 5 - y if vertical else y
                assert output.pixelColor(x, y) == QColor(source_x * 20, source_y * 30, 0)
                assert image.pixelColor(x, y) == QColor(x * 20, y * 30, 0)
