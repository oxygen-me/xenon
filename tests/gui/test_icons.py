"""Tests for bundled GUI icon assets."""

import pytest

from PySide6.QtCore import QByteArray
from PySide6.QtSvg import QSvgRenderer

from xenon.gui.icons import BRAND_LETTERMARK, _load_svg, application_icon, get_icon


@pytest.mark.parametrize(
    "name",
    [
        "add",
        "close",
        "collapse",
        "convert",
        "download",
        "edit",
        "play",
        "pause",
        "insert",
        "free-placement",
        "reset",
        "move-left",
        "move-right",
        "expand",
        "home",
        "inspect",
        "library",
        "maximize",
        "minimize",
        "more",
        "restore",
        "search",
        "settings",
        "tasks",
        "audio",
        "video",
        "image",
        "subtitle",
        "document",
        "code",
        "archive",
        "binary",
        "file",
        "view-list",
        "view-details",
        "view-grid",
        "copy",
        "filter",
        "sort",
        "delete",
        BRAND_LETTERMARK,
    ],
)
def test_bundled_icon_is_valid(name: str) -> None:
    svg = _load_svg(name)

    renderer = QSvgRenderer(
        QByteArray(svg.encode("utf-8"))
    )

    assert renderer.isValid()
    assert "currentColor" in svg


def test_missing_icon() -> None:
    with pytest.raises(FileNotFoundError):
        _load_svg("nonexistent-icon")


@pytest.mark.parametrize(
    "name",
    [
        "",
        "../settings",
        "settings.svg",
        "folder/settings",
        "folder\\settings",
    ],
)
def test_invalid_icon_name(name: str) -> None:
    with pytest.raises(ValueError):
        _load_svg(name)


@pytest.mark.parametrize("size", [0, -1])
def test_invalid_icon_size(size: int) -> None:
    with pytest.raises(ValueError):
        get_icon("settings", size=size)


def test_category_icon_color_is_preserved_on_selection(qapp):
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QIcon

    icon = get_icon("video", color="#BDA4F0", preserve_selection_color=True)
    normal = icon.pixmap(QSize(18, 18), QIcon.Mode.Normal).toImage()
    selected = icon.pixmap(QSize(18, 18), QIcon.Mode.Selected).toImage()
    assert normal == selected


def test_application_icon_renders_black_backing_and_white_lettermark(qapp):
    icon = application_icon()
    assert not icon.isNull()
    image = icon.pixmap(64, 64).toImage()
    assert not image.isNull()
    colors = {image.pixelColor(x, y).name()
              for x in range(image.width()) for y in range(image.height())
              if image.pixelColor(x, y).alpha() == 255}
    assert {"#000000", "#ffffff"}.issubset(colors)
    assert image.pixelColor(0, 0).alpha() == 0
