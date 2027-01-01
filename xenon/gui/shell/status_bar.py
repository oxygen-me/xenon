"""Persistent application status bar."""

from PySide6.QtCore import Signal, QSize, Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QToolButton,
    QWidget,
)

from xenon.shared.events.types import (
    TaskRegistered,
    TaskRemoved,
    TaskStateChanged,
)
from xenon.shared.events.bus import EventBus
from xenon.shared.tasks.models import TaskStatus
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.icons import set_themed_icon
from xenon.gui.theme.tokens import Dimensions, Spacing


class StatusBar(QWidget):
    """Displays application and background task status."""

    tasks_requested = Signal()

    def __init__(
        self,
        event_bus: EventBus,
        task_manager: TaskManager,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)

        self._task_manager = task_manager

        self.setObjectName("statusBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(Dimensions.STATUS_BAR_HEIGHT)

        self._build_ui()

        self._subscriptions = (
            event_bus.subscribe(
                TaskRegistered,
                self._on_task_registry_changed,
            ),
            event_bus.subscribe(
                TaskRemoved,
                self._on_task_registry_changed,
            ),
            event_bus.subscribe(
                TaskStateChanged,
                self._on_task_registry_changed,
            ),
        )

        self._refresh_task_count()

    def _build_ui(self) -> None:
        self._status_label = FeedbackLabel("Ready", elide=True)

        self._tasks_button = QToolButton(self)
        self._tasks_button.setObjectName("statusTasksButton")

        self._tasks_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )

        self._tasks_button.setIconSize(
            QSize(
                Dimensions.ICON_SMALL,
                Dimensions.ICON_SMALL,
            )
        )

        self._tasks_button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._tasks_button.clicked.connect(
            self.tasks_requested.emit
        )

        layout = QHBoxLayout(self)

        layout.setContentsMargins(
            Spacing.MD,
            0,
            Spacing.SM,
            0,
        )

        layout.setSpacing(Spacing.SM)

        layout.addWidget(self._status_label, 1)
        layout.addWidget(self._tasks_button)

    @property
    def message(self) -> str:
        return self._status_label.message

    @property
    def active_task_count(self) -> int:
        active_statuses = (
            TaskStatus.PENDING,
            TaskStatus.QUEUED,
            TaskStatus.RUNNING,
            TaskStatus.CANCELLING,
        )

        return sum(
            task.status in active_statuses
            for task in self._task_manager.get_all()
        )

    def set_message(
        self, message: str, tone: FeedbackTone = FeedbackTone.NEUTRAL,
    ) -> None:
        self._status_label.set_feedback(message, tone)

    def clear_message(self) -> None:
        self.set_message("Ready")

    def set_tasks_available(self, available: bool) -> None:
        self._tasks_button.setEnabled(available)

    def _on_task_registry_changed(
            self,
            event: (
                    TaskRegistered
                    | TaskRemoved
                    | TaskStateChanged
            ),
    ) -> None:
        self._refresh_task_count()

    def _refresh_task_count(self) -> None:
        count = self.active_task_count

        label = "task" if count == 1 else "tasks"
        text = f"{count} active {label}" if count else "No active tasks"
        self._tasks_button.setText(text)
        self._tasks_button.setToolTip("Open background tasks")
        self._tasks_button.setAccessibleName(f"Open tasks: {text}")

        active = count > 0
        if self._tasks_button.property("hasActiveTasks") != active:
            self._tasks_button.setProperty("hasActiveTasks", active)
            style = self._tasks_button.style()
            style.unpolish(self._tasks_button)
            style.polish(self._tasks_button)
            self._tasks_button.update()
            set_themed_icon(
                self._tasks_button, "tasks", size=Dimensions.ICON_SMALL,
                role="ACCENT" if active else "TEXT_SECONDARY",
            )

    def dispose(self) -> None:
        """Release external event subscriptions."""

        for subscription in self._subscriptions:
            subscription.cancel()
