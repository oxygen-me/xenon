"""Regression coverage for the shared Qt test cleanup."""

from PySide6.QtWidgets import QLabel, QWidget

from tests._qt_lifecycle import flush_deferred_deletes


def test_flush_deferred_deletes_releases_retired_widget_tree_only(qt_app):
    retired = QWidget()
    child = QLabel("Retired child", retired)
    live = QWidget()
    live.setObjectName("liveWidget")
    destroyed = []
    retired.destroyed.connect(lambda *_: destroyed.append("retired"))
    child.destroyed.connect(lambda *_: destroyed.append("child"))
    live.destroyed.connect(lambda *_: destroyed.append("live"))

    try:
        retired.close()
        retired.deleteLater()
        flush_deferred_deletes()
        assert sorted(destroyed) == ["child", "retired"]
        assert live.objectName() == "liveWidget"
        assert live in qt_app.allWidgets()
        # Repeated drains are safe and do not affect widgets with no
        # pending deletion request.
        flush_deferred_deletes()
        assert "live" not in destroyed
    finally:
        live.deleteLater()
        flush_deferred_deletes()
