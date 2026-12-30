"""Tests for shared semantic feedback and compact presentation."""

from PySide6.QtCore import Qt

from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone


def test_feedback_label_role_and_plain_text(qtbot):
    label = FeedbackLabel("Ready")
    qtbot.addWidget(label)
    label.set_feedback("<b>File failed</b>", FeedbackTone.ERROR)
    assert label.message == "<b>File failed</b>"
    assert label.text() == label.message
    assert label.textFormat() == Qt.TextFormat.PlainText
    assert label.property("textRole") == "error"
    label.set_feedback("Ready")
    assert label.property("textRole") == "secondary"


def test_elided_feedback_preserves_full_message_and_tooltip(qt_app, qtbot):
    message = "A long status message containing <file> and additional details"
    label = FeedbackLabel(message, FeedbackTone.WARNING, elide=True)
    qtbot.addWidget(label)
    label.show()
    label.resize(90, 30)
    qt_app.processEvents()
    assert label.text() != message
    assert label.message == message
    assert label.accessibleName() == message
    assert "&lt;file&gt;" in label.toolTip()

    label.resize(label.fontMetrics().horizontalAdvance(message) + 60, 30)
    qt_app.processEvents()
    assert label.text() == message
    assert label.toolTip() == ""
