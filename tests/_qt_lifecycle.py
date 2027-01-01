"""Event-loop cleanup shared by Qt tests with a session QApplication."""

from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication


def flush_deferred_deletes() -> None:
    """Deliver explicitly scheduled deletes without creating an application.

    A manually pumped Qt test loop does not reliably deliver DeferredDelete
    events. Closed widgets can otherwise survive until a nested event loop
    runs, including through application-wide stylesheet and palette changes.
    This does not close or delete live widgets or deliver ordinary queued work.
    """
    if isinstance(QApplication.instance(), QApplication):
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
