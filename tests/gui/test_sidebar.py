"""Tests for sidebar navigation."""

import pytest

from PySide6.QtCore import Qt

from xenon.gui.shell.sidebar import Sidebar
from xenon.gui.shell.navigation import PageId
from xenon.gui.theme.tokens import Dimensions


@pytest.fixture
def sidebar(qt_app):
    widget = Sidebar()

    yield widget

    widget.close()
    widget.deleteLater()


def test_initially_collapsed(sidebar):
    assert sidebar.collapsed
    assert sidebar.width() == Dimensions.SIDEBAR_COLLAPSED
    assert sidebar._toggle_button.toolTip() == "Expand sidebar"
    assert all(item._text_label.isHidden() for item in sidebar._items.values())
    assert all(item.height() == Dimensions.NAVIGATION_ITEM_HEIGHT
               for item in sidebar._items.values())


def test_initially_no_selected_page(sidebar):
    assert sidebar.current_page is None


def test_initially_unavailable_pages(sidebar):
    assert all(
        not item.isEnabled()
        for item in sidebar._items.values()
    )


def test_collapse(sidebar):
    sidebar.set_collapsed(False)
    sidebar.set_collapsed(True)

    assert sidebar.collapsed

    assert (
        sidebar.width()
        == Dimensions.SIDEBAR_COLLAPSED
    )


def test_expand(sidebar):
    sidebar.set_collapsed(False)

    assert not sidebar.collapsed

    assert (
        sidebar.width()
        == Dimensions.SIDEBAR_EXPANDED
    )


def test_toggle_collapsed(sidebar):
    sidebar.toggle_collapsed()

    assert not sidebar.collapsed

    sidebar.toggle_collapsed()

    assert sidebar.collapsed


def test_collapsed_changed_signal(sidebar):
    received = []

    sidebar.collapsed_changed.connect(
        received.append
    )

    sidebar.set_collapsed(False)
    sidebar.set_collapsed(True)

    assert received == [False, True]


def test_repeated_collapse_does_not_emit(sidebar):
    sidebar.set_collapsed(True)

    received = []

    sidebar.collapsed_changed.connect(
        received.append
    )

    sidebar.set_collapsed(True)

    assert received == []


def test_enable_page(sidebar):
    sidebar.set_page_available(
        PageId.INSPECT,
        True,
    )

    assert sidebar._items[PageId.INSPECT].isEnabled()


def test_page_selection(sidebar):
    sidebar.set_page_available(PageId.HOME, True)
    sidebar.set_current_page(PageId.HOME)

    assert sidebar.current_page == PageId.HOME


def test_exclusive_selection(sidebar):
    sidebar.set_page_available(PageId.HOME, True)
    sidebar.set_page_available(PageId.INSPECT, True)

    sidebar.set_current_page(PageId.HOME)
    sidebar.set_current_page(PageId.INSPECT)

    assert sidebar.current_page == PageId.INSPECT

    assert not sidebar._items[PageId.HOME].isChecked()


def test_page_requested_signal(sidebar):
    received = []

    sidebar.page_requested.connect(received.append)

    sidebar.set_page_available(PageId.INSPECT, True)
    sidebar._items[PageId.INSPECT].click()

    assert received == [PageId.INSPECT]


def test_disabled_page_cannot_be_requested(sidebar):
    received = []

    sidebar.page_requested.connect(received.append)

    sidebar._items[PageId.INSPECT].click()

    assert received == []


def test_collapse_preserves_selection(sidebar):
    sidebar.set_collapsed(False)
    sidebar.set_page_available(PageId.HOME, True)
    sidebar.set_current_page(PageId.HOME)

    sidebar.set_collapsed(True)

    assert sidebar.current_page == PageId.HOME


def test_collapsed_labels_are_hidden(sidebar):
    sidebar.set_collapsed(False)
    sidebar.set_collapsed(True)

    assert all(
        item._text_label.isHidden()
        for item in sidebar._items.values()
    )


def test_expanded_labels_are_visible(sidebar):
    sidebar.set_collapsed(False)

    assert all(
        not item._text_label.isHidden()
        for item in sidebar._items.values()
    )

def test_selected_indicator_tracks_selection_and_availability(sidebar):
    sidebar.set_collapsed(False)
    for page_id in (PageId.HOME, PageId.DOWNLOAD):
        sidebar.set_page_available(page_id, True)
    home = sidebar._items[PageId.HOME]
    downloads = sidebar._items[PageId.DOWNLOAD]
    sidebar.set_current_page(PageId.HOME)
    assert not home._selection_indicator.isHidden()
    assert downloads._selection_indicator.isHidden()

    sidebar.set_collapsed(True)
    assert not home._selection_indicator.isHidden()
    assert home._text_label.isHidden()

    sidebar.set_current_page(PageId.DOWNLOAD)
    assert home._selection_indicator.isHidden()
    assert not downloads._selection_indicator.isHidden()

    sidebar.set_page_available(PageId.DOWNLOAD, False)
    assert downloads._selection_indicator.isHidden()


def test_display_labels_and_accessible_names_are_independent_of_ids(sidebar):
    downloads = sidebar._items[PageId.DOWNLOAD]
    assert downloads.page_id.value == "download"
    assert downloads._text_label.text() == "Downloads"
    assert downloads.accessibleName() == "Downloads"
    assert sidebar._toggle_button.toolTip() == "Expand sidebar"
    assert downloads.toolTip() == "Downloads"

    sidebar.set_collapsed(False)
    assert downloads.toolTip() == ""
    assert sidebar._toggle_button.toolTip() == "Collapse sidebar"
    sidebar.set_collapsed(True)
    assert downloads.toolTip() == "Downloads"


def test_toggle_button_is_keyboard_accessible(sidebar):
    assert sidebar._toggle_button.focusPolicy() == Qt.FocusPolicy.StrongFocus
