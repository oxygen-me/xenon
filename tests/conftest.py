"""Shared test fixtures."""

import pytest

from PySide6.QtWidgets import QApplication

from tests._qt_lifecycle import flush_deferred_deletes


@pytest.fixture(scope="session")
def qt_app() -> QApplication:
    application = QApplication.instance()

    if application is None:
        application = QApplication([])

    if not isinstance(application, QApplication):
        raise RuntimeError(
            "An incompatible Qt application already exists."
        )

    return application


@pytest.fixture(autouse=True)
def _flush_qt_deferred_deletes():
    # Autouse function fixtures are established before ordinary function
    # fixtures, so this runs after their cleanup and pytest-qt's widget
    # close/deleteLater requests. Do not instantiate Qt for non-GUI tests.
    yield
    flush_deferred_deletes()
