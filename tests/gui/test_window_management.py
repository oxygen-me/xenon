"""Tests for window resize region detection and Win32 hit testing."""

import ctypes
from ctypes import wintypes
from unittest.mock import Mock

import pytest

from PySide6.QtCore import QByteArray, QPoint, Qt

from xenon.gui.platform import windows
from xenon.gui.platform.windows import get_resize_edges
from xenon.gui.theme.tokens import Dimensions


@pytest.mark.parametrize(
    ("x", "y", "expected"),
    [
        (0, 300, Qt.Edge.LeftEdge),
        (799, 300, Qt.Edge.RightEdge),
        (400, 0, Qt.Edge.TopEdge),
        (400, 599, Qt.Edge.BottomEdge),
        (0, 0, Qt.Edge.TopEdge | Qt.Edge.LeftEdge),
        (799, 0, Qt.Edge.TopEdge | Qt.Edge.RightEdge),
        (0, 599, Qt.Edge.BottomEdge | Qt.Edge.LeftEdge),
        (799, 599, Qt.Edge.BottomEdge | Qt.Edge.RightEdge),
    ],
)
def test_resize_edges(
    x: int,
    y: int,
    expected: Qt.Edge,
) -> None:
    assert get_resize_edges(
        position=QPoint(x, y),
        width=800,
        height=600,
        margin=6,
    ) == expected


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (400, 300),
        (6, 300),
        (793, 300),
        (400, 6),
        (400, 593),
    ],
)
def test_non_resize_regions(x: int, y: int) -> None:
    assert get_resize_edges(
        position=QPoint(x, y),
        width=800,
        height=600,
        margin=6,
    ) == Qt.Edge(0)


@pytest.mark.parametrize(
    ("x", "y"),
    [
        (-1, 300),
        (800, 300),
        (400, -1),
        (400, 600),
    ],
)
def test_positions_outside_window(x: int, y: int) -> None:
    assert get_resize_edges(
        position=QPoint(x, y),
        width=800,
        height=600,
        margin=6,
    ) == Qt.Edge(0)

def _native_message(x, y, *, code=windows.WM_NCHITTEST):
    message = wintypes.MSG()
    message.hWnd = 123
    message.message = code
    packed = (x & 0xFFFF) | ((y & 0xFFFF) << 16)
    message.lParam = ctypes.c_int32(packed).value
    return message


@pytest.fixture
def native_window(monkeypatch):
    window = Mock()
    window.isFullScreen.return_value = False
    window.devicePixelRatioF.return_value = 1.5
    # Place the client on a monitor left of and above the primary monitor.
    origin = (-1600, -900)

    def convert_screen(hwnd, pointer):
        assert hwnd == 123
        point = ctypes.cast(pointer, ctypes.POINTER(wintypes.POINT)).contents
        point.x -= origin[0]
        point.y -= origin[1]
        return True

    def client_rect(hwnd, pointer):
        assert hwnd == 123
        rect = ctypes.cast(pointer, ctypes.POINTER(wintypes.RECT)).contents
        rect.left = rect.top = 0
        rect.right, rect.bottom = 1200, 900
        return True

    zoomed = Mock(return_value=False)
    monkeypatch.setattr(windows, "_screen_to_client", convert_screen)
    monkeypatch.setattr(windows, "_get_client_rect", client_rect)
    monkeypatch.setattr(windows, "_is_zoomed", zoomed)
    return window, zoomed, origin


@pytest.mark.parametrize(("x", "y", "expected"), [
    (0, 450, windows.HTLEFT),
    (5, 450, windows.HTLEFT),
    (6, 450, None),
    (1199, 450, windows.HTRIGHT),
    (1194, 450, windows.HTRIGHT),
    (1193, 450, None),
    (600, 0, windows.HTTOP),
    (600, 899, windows.HTBOTTOM),
    (0, 0, windows.HTTOPLEFT),
    (1199, 0, windows.HTTOPRIGHT),
    (0, 899, windows.HTBOTTOMLEFT),
    (1199, 899, windows.HTBOTTOMRIGHT),
    (600, 450, None),
    (-1, 450, None),
    (1200, 450, None),
])
def test_native_resize_edges_scaled_with_signed_monitor_coordinates(
        native_window, x, y, expected):
    window, _, origin = native_window
    message = _native_message(origin[0] + x, origin[1] + y)
    assert windows.native_resize_hit_test(
        window, QByteArray(b"windows_generic_MSG"), ctypes.addressof(message),
        margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
    ) == expected


def test_native_drag_restore_does_not_wait_for_qt_maximize_state(native_window):
    window, zoomed, origin = native_window
    message = _native_message(*origin)
    window.isMaximized.return_value = True
    zoomed.return_value = True
    assert windows.native_resize_hit_test(
        window, b"windows_generic_MSG", ctypes.addressof(message), margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
    ) is None
    zoomed.return_value = False
    assert windows.native_resize_hit_test(
        window, b"windows_generic_MSG", ctypes.addressof(message), margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
    ) == windows.HTTOPLEFT

    window.isFullScreen.return_value = True
    assert windows.native_resize_hit_test(
        window, b"windows_generic_MSG", ctypes.addressof(message), margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
    ) is None


def test_native_hit_testing_ignores_other_messages_and_failed_geometry(native_window, monkeypatch):
    window, _, origin = native_window
    message = _native_message(*origin, code=0x000F)
    assert windows.native_resize_hit_test(
        window, b"windows_generic_MSG", ctypes.addressof(message), margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
    ) is None
    assert windows.native_resize_hit_test(
        window, b"other", 0, margin=6,
    ) is None

    message.message = windows.WM_NCHITTEST
    monkeypatch.setattr(windows, "_screen_to_client", Mock(return_value=False))
    assert windows.native_resize_hit_test(
        window, b"windows_generic_MSG", ctypes.addressof(message), margin=Dimensions.WINDOW_RESIZE_HIT_WIDTH,
    ) is None
