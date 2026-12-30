"""Action-first home workspace and recent background activity."""

from html import escape

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QGridLayout, QHeaderView, QHBoxLayout, QPushButton,
    QSizePolicy, QTreeWidget, QTreeWidgetItem, QWidget,
)

from xenon.application.dependencies.ffmpeg_availability import FFmpegAvailabilityService
from xenon.application.dependencies.ytdlp_availability import YtDlpAvailabilityService
from xenon.features.tasks.presentation.formatting import format_task_progress, format_task_status
from xenon.gui.components.dependency_status import DependencyReadinessPanel
from xenon.gui.components.metric_card import MetricCard
from xenon.gui.components.workspace_page import (
    ActionTile, WorkspacePage, WorkspaceSection, workspace_label,
)
from xenon.gui.shell.navigation import PageId
from xenon.gui.theme.tokens import Spacing
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import (
    TaskProgressChanged, TaskRegistered, TaskRemoved, TaskStateChanged,
)
from xenon.shared.tasks.models import TaskStatus


class HomePage(WorkspacePage):
    """Help users start media workflows and see their recent work."""

    page_requested = Signal(object)
    RECENT_TASK_LIMIT = 5

    def __init__(
        self,
        event_bus: EventBus,
        task_manager: TaskManager,
        ffmpeg_availability_service: FFmpegAvailabilityService,
        parent: QWidget | None = None,
        *,
        ytdlp_availability_service: YtDlpAvailabilityService | None = None,
        torrent_available: bool = False,
        settings_available: bool = False,
    ) -> None:
        super().__init__("Home", parent)
        self._task_manager = task_manager
        self._recent_items: dict[str, QTreeWidgetItem] = {}
        self.setObjectName("homePage")

        self._build_actions(torrent_available)
        self._build_activity()
        self._readiness = DependencyReadinessPanel(
            event_bus, ffmpeg_availability_service, ytdlp_availability_service,
            settings_available=settings_available,
        )
        self._readiness.settings_requested.connect(
            lambda: self.page_requested.emit(PageId.SETTINGS)
        )
        self.body.addWidget(self._readiness)
        self.body.addStretch()

        self._subscriptions = (
            event_bus.subscribe(TaskRegistered, self._on_task_event),
            event_bus.subscribe(TaskRemoved, self._on_task_event),
            event_bus.subscribe(TaskStateChanged, self._on_task_event),
            event_bus.subscribe(TaskProgressChanged, self._on_progress_changed),
        )
        self.refresh()

    def _build_actions(self, torrent_available: bool) -> None:
        section = WorkspaceSection("Start a task")
        self._convert_button = self._create_action(
            "Convert media", "Change the format of a video or audio file.", "convert", PageId.CONVERT,
        )
        self._download_button = self._create_action(
            "Download media", "Save media from a supported link.", "download", PageId.DOWNLOAD,
        )
        self._inspect_button = self._create_action(
            "Inspect a file", "See file details, including audio and video tracks.", "inspect", PageId.INSPECT,
        )
        actions = [self._convert_button, self._download_button, self._inspect_button]
        if torrent_available:
            self._torrent_button = self._create_action(
                "Manage torrents", "Add transfers and keep track of their progress.", "torrent", PageId.TORRENT,
            )
            actions.append(self._torrent_button)
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(Spacing.MD)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        for index, button in enumerate(actions):
            span = 2 if index == 2 and len(actions) == 3 else 1
            grid.addWidget(button, index // 2, index % 2, 1, span)
        section.body.addLayout(grid)
        self.body.addWidget(section)

    def _create_action(self, text, description, icon, page_id: PageId) -> ActionTile:
        button = ActionTile(text, description, icon)
        button.clicked.connect(lambda: self.page_requested.emit(page_id))
        return button

    def _build_activity(self) -> None:
        section = WorkspaceSection("Task activity", framed=True)
        self._view_all_button = QPushButton("View all tasks")
        self._view_all_button.clicked.connect(lambda: self.page_requested.emit(PageId.TASKS))
        section.header.addWidget(self._view_all_button)

        self._active_card = MetricCard("Active")
        self._completed_card = MetricCard("Completed")
        self._failed_card = MetricCard("Failed")
        self._metrics = QWidget()
        metrics = QHBoxLayout(self._metrics)
        metrics.setContentsMargins(0, 0, 0, 0)
        metrics.setSpacing(Spacing.LG)
        for card in (self._active_card, self._completed_card, self._failed_card):
            metrics.addWidget(card, 1)
        section.body.addWidget(self._metrics)

        self._recent_tree = QTreeWidget()
        self._recent_tree.setObjectName("recentTaskList")
        self._recent_tree.setAccessibleName("Recent tasks")
        self._recent_tree.setColumnCount(3)
        self._recent_tree.setHeaderLabels(["Task", "Status", "Progress"])
        self._recent_tree.setRootIsDecorated(False)
        self._recent_tree.setItemsExpandable(False)
        self._recent_tree.setAlternatingRowColors(True)
        self._recent_tree.setUniformRowHeights(True)
        self._recent_tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self._recent_tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._recent_tree.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        header = self._recent_tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        section.body.addWidget(self._recent_tree)

        self._empty_label = workspace_label(
            "No tasks yet. Choose an action above to get started.", "secondary",
        )
        section.body.addWidget(self._empty_label)
        self.body.addWidget(section)

    def refresh(self) -> None:
        tasks = self._task_manager.get_all()
        self._active_card.set_value(str(sum(not task.is_finished for task in tasks)))
        self._completed_card.set_value(str(sum(task.status == TaskStatus.COMPLETED for task in tasks)))
        self._failed_card.set_value(str(sum(task.status == TaskStatus.FAILED for task in tasks)))

        recent = sorted(tasks, key=lambda task: task.created_at, reverse=True)[:self.RECENT_TASK_LIMIT]
        self._recent_tree.clear()
        self._recent_items.clear()
        for task in recent:
            item = QTreeWidgetItem([
                task.name, format_task_status(task.status), format_task_progress(task),
            ])
            item.setToolTip(0, f"<qt>{escape(task.name)}</qt>")
            self._recent_tree.addTopLevelItem(item)
            self._recent_items[task.id] = item

        self._metrics.setVisible(bool(tasks))
        self._recent_tree.setVisible(bool(recent))
        self._empty_label.setVisible(not recent)
        if recent:
            # Fit the actual rows instead of leaving a large empty table.
            height = self._recent_tree.header().sizeHint().height() + sum(
                max(36, self._recent_tree.sizeHintForRow(row)) for row in range(len(recent))
            ) + 2 * self._recent_tree.frameWidth() + 4
            self._recent_tree.setFixedHeight(height)

    def _on_task_event(self, event) -> None:
        self.refresh()

    def _on_progress_changed(self, event: TaskProgressChanged) -> None:
        item = self._recent_items.get(event.task_id)
        task = self._task_manager.get(event.task_id)
        if item is not None and task is not None:
            item.setText(2, format_task_progress(task))

    def dispose(self) -> None:
        self._readiness.dispose()
        for subscription in self._subscriptions:
            subscription.cancel()
