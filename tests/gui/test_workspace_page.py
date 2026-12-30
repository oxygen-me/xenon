"""Tests for the shared workspace presentation components."""

from PySide6.QtCore import Qt

from xenon.gui.components.workspace_page import ActionTile, WorkspacePage, WorkspaceSection


def test_workspace_page(qt_app):
    page = WorkspacePage("Example")
    section = WorkspaceSection("Actions", framed=True)
    page.body.addWidget(section)
    try:
        assert page.title_label.text() == "Example"
        assert page.scroll.widget() is page.content
        assert page.scroll.widgetResizable()
        assert section.property("workspacePanel") is True
    finally:
        page.close()
        page.deleteLater()


def test_action_tile(qt_app):
    button = ActionTile("Convert media", "Change a file format.", "convert")
    received = []
    button.clicked.connect(lambda: received.append(True))
    try:
        assert button.accessibleName() == button.title_label.text() == "Convert media"
        assert button.accessibleDescription() == button.description_label.text() == "Change a file format."
        assert button.focusPolicy() == Qt.FocusPolicy.StrongFocus
        assert button.title_label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        assert button.description_label.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        button.click()
        assert received == [True]
    finally:
        button.close()
        button.deleteLater()
