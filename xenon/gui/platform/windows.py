"""Windows-specific window management."""

import ctypes

from ctypes import wintypes

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QWidget

GWL_STYLE = -16
WM_NCHITTEST = 0x0084

HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17

WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020


_user32 = ctypes.WinDLL("user32", use_last_error=True)

_get_window_long = _user32.GetWindowLongW
_get_window_long.argtypes = (
    wintypes.HWND,
    ctypes.c_int,
)
_get_window_long.restype = wintypes.LONG

_set_window_long = _user32.SetWindowLongW
_set_window_long.argtypes = (
    wintypes.HWND,
    ctypes.c_int,
    wintypes.LONG,
)
_set_window_long.restype = wintypes.LONG

_set_window_pos = _user32.SetWindowPos
_set_window_pos.argtypes = (
    wintypes.HWND,
    wintypes.HWND,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
)
_set_window_pos.restype = wintypes.BOOL

_get_client_rect = _user32.GetClientRect
_get_client_rect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_get_client_rect.restype = wintypes.BOOL

_screen_to_client = _user32.ScreenToClient
_screen_to_client.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
_screen_to_client.restype = wintypes.BOOL

_is_zoomed = _user32.IsZoomed
_is_zoomed.argtypes = (wintypes.HWND,)
_is_zoomed.restype = wintypes.BOOL


def start_window_move(window: QWidget) -> bool:
    """Begin a native system-managed window move."""

    handle = window.windowHandle()

    if handle is None:
        return False

    return handle.startSystemMove()


def get_resize_edges(
    position: QPoint,
    width: int,
    height: int,
    margin: int,
) -> Qt.Edge:
    """Determine resize edges from a window-local position."""

    edges = Qt.Edge(0)

    x = position.x()
    y = position.y()

    if not (0 <= x < width and 0 <= y < height):
        return edges

    if x < margin:
        edges |= Qt.Edge.LeftEdge
    elif x >= width - margin:
        edges |= Qt.Edge.RightEdge

    if y < margin:
        edges |= Qt.Edge.TopEdge
    elif y >= height - margin:
        edges |= Qt.Edge.BottomEdge

    return edges


_RESIZE_HIT_CODES = {
    Qt.Edge.LeftEdge: HTLEFT,
    Qt.Edge.RightEdge: HTRIGHT,
    Qt.Edge.TopEdge: HTTOP,
    Qt.Edge.BottomEdge: HTBOTTOM,
    Qt.Edge.TopEdge | Qt.Edge.LeftEdge: HTTOPLEFT,
    Qt.Edge.TopEdge | Qt.Edge.RightEdge: HTTOPRIGHT,
    Qt.Edge.BottomEdge | Qt.Edge.LeftEdge: HTBOTTOMLEFT,
    Qt.Edge.BottomEdge | Qt.Edge.RightEdge: HTBOTTOMRIGHT,
}


def native_resize_hit_test(
    window: QWidget,
    event_type,
    message,
    *,
    margin: int,
) -> int | None:
    """Return a native resize edge without reserving visible layout space.

    ScreenToClient and GetClientRect use native client coordinates. Scale
    only the logical resize margin, not the message coordinates.
    """
    if event_type != b"windows_generic_MSG":
        return None
    address = int(message)
    if not address:
        return None
    msg = wintypes.MSG.from_address(address)
    if msg.message != WM_NCHITTEST or not msg.hWnd:
        return None

    # Use the real native maximize state: Qt can report the previous state
    # briefly while Windows drag-restores a maximized window.
    if window.isFullScreen() or _is_zoomed(msg.hWnd):
        return None

    # WM_NCHITTEST packs signed screen coordinates; secondary displays
    # can be left of or above the primary monitor.
    point = wintypes.POINT(
        ctypes.c_short(msg.lParam & 0xFFFF).value,
        ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value,
    )
    rect = wintypes.RECT()
    if (not _screen_to_client(msg.hWnd, ctypes.byref(point))
            or not _get_client_rect(msg.hWnd, ctypes.byref(rect))):
        return None

    edges = get_resize_edges(
        position=QPoint(point.x, point.y),
        width=rect.right,
        height=rect.bottom,
        margin=max(1, round(margin * window.devicePixelRatioF())),
    )
    return _RESIZE_HIT_CODES.get(edges)


def toggle_maximized(window: QWidget) -> None:
    """Toggle between maximized and normal window states."""

    if window.isMaximized():
        window.showNormal()
    else:
        window.showMaximized()


def enable_native_window_styles(window: QWidget) -> None:
    """Restore native window management styles."""

    hwnd = int(window.winId())

    ctypes.set_last_error(0)

    style = _get_window_long(hwnd, GWL_STYLE)

    if style == 0 and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())

    updated_style = (
        style
        | WS_THICKFRAME
        | WS_MINIMIZEBOX
        | WS_MAXIMIZEBOX
        | WS_SYSMENU
    )

    if updated_style == style:
        return

    ctypes.set_last_error(0)

    previous_style = _set_window_long(
        hwnd,
        GWL_STYLE,
        updated_style,
    )

    if previous_style == 0 and ctypes.get_last_error():
        raise ctypes.WinError(ctypes.get_last_error())

    success = _set_window_pos(
        hwnd,
        None,
        0,
        0,
        0,
        0,
        SWP_NOMOVE
        | SWP_NOSIZE
        | SWP_NOZORDER
        | SWP_NOACTIVATE
        | SWP_FRAMECHANGED,
    )

    if not success:
        raise ctypes.WinError(ctypes.get_last_error())