"""Torrent transfer inventory and action dispatch."""

from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QHBoxLayout, QMessageBox, QProgressBar, QPushButton,
    QSizePolicy, QTreeWidget, QTreeWidgetItem, QWidget,
)

from xenon.shared.errors import ValidationError
from xenon.shared.files.validation import validate_local_path
from xenon.features.torrents.validation.request import validate_magnet_uri
from xenon.gui.components.drop_overlay import DropOverlay
from xenon.features.torrents.domain.models import TorrentStatus, TorrentTransfer
from xenon.features.torrents.presentation.import_dialog import TorrentImportDialog, TorrentSelectionDialog
from xenon.gui.components.workspace_page import WorkspacePage, WorkspaceSection, workspace_label
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.features.torrents.presentation.formatting import (
    actions_for_status, format_bytes, requires_file_selection,
    selected_progress_text, status_text,
)


class TorrentPage(WorkspacePage):
    """Present immutable snapshots supplied by the application."""

    registration_requested = Signal(object)
    action_requested = Signal(str, str)
    selection_requested = Signal(str, object)

    TRANSFER_ID_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self, parent: QWidget | None = None, *, inspect=None, allow_magnets=False, default_directory: Path | None = None) -> None:
        super().__init__("Torrents", parent)
        self._disposed = False
        self._pending_ids: frozenset[str] = frozenset()
        self._dispatching = False
        self._importing = False
        self._selecting = False
        self._inspect = inspect
        self._allow_magnets = allow_magnets
        self._default_directory = default_directory
        self._items: dict[str, QTreeWidgetItem] = {}
        self._transfers: dict[str, TorrentTransfer] = {}
        self.setObjectName("torrentPage")
        self._build_ui()
        self._drop_overlay = DropOverlay(
            self, title="Add torrent",
            description=("Drop a .torrent file or magnet link." if allow_magnets
                         else "Drop a .torrent file to configure its transfer."),
        )
        self.setAcceptDrops(self._inspect is not None)
        self.set_transfers(())

    def _build_ui(self) -> None:
        # Keep the transfer inventory as the main workspace; its own scrollbars
        # handle large lists while the page can scroll at smaller window sizes.
        self.body.removeWidget(self.title_label)
        heading = QHBoxLayout()
        heading.addWidget(self.title_label, 1)
        self._add_button = QPushButton("Add torrent")
        self._add_button.setProperty("primaryAction", True)
        self._add_button.setEnabled(self._inspect is not None)
        self._add_button.clicked.connect(lambda: self.open_import())
        heading.addWidget(self._add_button)
        self.body.insertLayout(0, heading)

        inventory = WorkspaceSection("Transfers", framed=True)
        inventory.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._summary = workspace_label("", "secondary")
        inventory.header.addWidget(self._summary)
        self._columns_button = QPushButton("Show details")
        self._columns_button.setCheckable(True)
        self._columns_button.toggled.connect(self._toggle_columns)
        inventory.header.addWidget(self._columns_button)
        self._tree = QTreeWidget()
        self._tree.setObjectName("torrentList")
        self._tree.setAccessibleName("Torrent transfers")
        self._tree.setHeaderLabels([
            "Name", "Status", "Progress", "Size", "Download", "Upload",
            "Peers", "Seeds",
        ])
        self._tree.setRootIsDecorated(False)
        self._tree.setItemsExpandable(False)
        self._tree.setAlternatingRowColors(True)
        self._tree.setUniformRowHeights(True)
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._tree.setMinimumHeight(144)
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column, width in enumerate((120, 76, 85, 90, 90, 60, 60), 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Interactive)
            self._tree.setColumnWidth(column, width)
        self._toggle_columns(False)
        self._tree.itemSelectionChanged.connect(self._update_details)
        self._empty_state = workspace_label(
            ("No transfers yet. Add a torrent using a .torrent file or magnet link."
             if self._allow_magnets else "No transfers yet. Add or drop a .torrent file.")
            if self._inspect is not None else "No transfers.",
            "secondary",
        )
        self._empty_state.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inventory.body.addWidget(self._empty_state, 1)
        inventory.body.addWidget(self._tree, 1)
        self.body.addWidget(inventory, 1)

        self._selected_section = WorkspaceSection("Selected transfer", framed=True)
        layout = self._selected_section.body
        self._selected_name = workspace_label("", "subheading")
        self._selected_name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._selected_name.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._selected_name)
        self._detail = workspace_label("", "secondary")
        self._detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._detail)
        self._progress_label = workspace_label("", "secondary")
        self._progress_label.setWordWrap(True)
        layout.addWidget(self._progress_label)
        self._progress = QProgressBar()
        self._progress.setAccessibleName("Selected transfer progress")
        self._progress.setRange(0, 100)
        self._progress.setTextVisible(False)
        layout.addWidget(self._progress)

        self._status_notice = FeedbackLabel()
        self._status_notice.setWordWrap(True)
        layout.addWidget(self._status_notice)
        self._error_label = FeedbackLabel()
        self._error_label.setWordWrap(True)
        self._error_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self._error_label)
        toolbar = QHBoxLayout()
        self._action_buttons = {}
        for action, label in (("start", "Start"), ("pause", "Pause"), ("resume", "Resume"),
                              ("cancel", "Cancel transfer"), ("remove", "Remove")):
            button = QPushButton(label)
            button.setProperty("primaryAction", action in ("start", "pause", "resume"))
            button.clicked.connect(lambda checked=False, action=action: self.request_action(action))
            self._action_buttons[action] = button
            toolbar.addWidget(button)
        self._select_button = QPushButton("Choose files")
        self._select_button.clicked.connect(self.open_selection)
        toolbar.insertWidget(3, self._select_button)
        toolbar.addStretch()
        layout.addLayout(toolbar)
        self.body.addWidget(self._selected_section)
        self._operation_error = FeedbackLabel()
        self._operation_error.setWordWrap(True)
        self._operation_error.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._operation_error.hide()
        self.body.addWidget(self._operation_error)

    def _toggle_columns(self, expanded: bool) -> None:
        for column in (3, 6, 7):
            self._tree.setColumnHidden(column, not expanded)
        self._columns_button.setText("Hide details" if expanded else "Show details")

    def _can_import(self) -> bool:
        return (not self._disposed and not self._importing
                and self._inspect is not None and self.isEnabled())

    @property
    def can_import(self) -> bool:
        """Whether an external launch may open the import dialog."""
        return self._can_import() and not self._selecting

    def _get_dropped_file(self, event) -> Path | str | None:
        mime = event.mimeData()
        urls = mime.urls()
        if self._allow_magnets:
            value = (urls[0].toString() if len(urls) == 1 else
                     mime.text().strip() if not urls else "")
            if value.lower().startswith("magnet:"):
                try:
                    validate_magnet_uri(value)
                except ValidationError:
                    return None
                return value
        if len(urls) != 1 or not urls[0].isLocalFile():
            return None
        path = Path(urls[0].toLocalFile())
        try:
            validate_local_path(path)
            if path.suffix.lower() != ".torrent" or not path.is_file():
                return None
        except (ValidationError, OSError):
            return None
        return path

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if not self._can_import() or self._get_dropped_file(event) is None:
            self._drop_overlay.deactivate()
            event.ignore()
            return
        self._drop_overlay.activate()
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()

    def dragMoveEvent(self, event: QDragMoveEvent) -> None:
        self.dragEnterEvent(event)

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:
        self._drop_overlay.deactivate()
        event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        self._drop_overlay.deactivate()
        path = self._get_dropped_file(event) if self._can_import() else None
        if path is None:
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        self.open_import(path)

    def open_import(self, source: Path | str | None = None) -> None:
        if not self._can_import():
            return
        self._importing = True
        self._drop_overlay.deactivate()
        self.setAcceptDrops(False)
        self._add_button.setEnabled(False)
        dialog = None
        try:
            dialog = TorrentImportDialog(self._inspect, self, allow_magnets=self._allow_magnets,
                                         initial_source=source, default_directory=self._default_directory)
            if dialog.exec() and dialog.request is not None and not self._disposed and self.isEnabled():
                self.registration_requested.emit(dialog.request)
        finally:
            if dialog is not None:
                dialog.deleteLater()
            self._importing = False
            self.setAcceptDrops(self._can_import())
            self._add_button.setEnabled(self._can_import())

    @property
    def selected_transfer(self) -> TorrentTransfer | None:
        item = self._tree.currentItem()
        if item is None or not item.isSelected():
            return None
        return self._transfers.get(item.data(0, self.TRANSFER_ID_ROLE))

    def set_transfers(self, transfers: tuple[TorrentTransfer, ...]) -> None:
        """Reconcile the inventory without replacing surviving rows."""
        if self._disposed:
            return
        incoming = {transfer.id: transfer for transfer in transfers}
        selected = self.selected_transfer
        self._transfers = incoming
        with QSignalBlocker(self._tree):
            for transfer_id in tuple(self._items):
                if transfer_id not in incoming:
                    item = self._items.pop(transfer_id)
                    self._tree.takeTopLevelItem(self._tree.indexOfTopLevelItem(item))
            for transfer in transfers:
                self._upsert(transfer)
            if selected is not None and selected.id in self._items:
                self._tree.setCurrentItem(self._items[selected.id])
            elif selected is not None:
                self._tree.clearSelection()
                self._tree.setCurrentItem(None)
        count = len(incoming)
        self._summary.setText(f"{count} {'transfer' if count == 1 else 'transfers'}")
        self._tree.setVisible(bool(count))
        self._empty_state.setVisible(not count)
        self._columns_button.setVisible(bool(count))
        self._update_details()

    def _upsert(self, transfer: TorrentTransfer) -> None:
        item = self._items.get(transfer.id)
        if item is None:
            item = QTreeWidgetItem()
            item.setData(0, self.TRANSFER_ID_ROLE, transfer.id)
            self._items[transfer.id] = item
            self._tree.addTopLevelItem(item)
        progress = transfer.progress
        name = transfer.metadata.name if transfer.metadata else "Magnet transfer"
        live = transfer.status in (
            TorrentStatus.DOWNLOADING, TorrentStatus.SEEDING,
            TorrentStatus.COMPLETED, TorrentStatus.CHECKING_FILES,
        )
        values = (
            name, status_text(transfer),
            f"{progress.percentage:.1f}%" if transfer.metadata else "—",
            format_bytes(progress.total_bytes) if transfer.metadata else "—",
            format_bytes(progress.download_rate if live else 0) + "/s",
            format_bytes(progress.upload_rate if live else 0) + "/s",
            str(progress.peer_count) if live else "—",
            str(progress.seed_count) if live else "—",
        )
        for column, value in enumerate(values):
            if item.text(column) != value:
                item.setText(column, value)

    def _update_details(self) -> None:
        transfer = self.selected_transfer
        self._selected_section.setVisible(transfer is not None)
        self._detail.setVisible(transfer is not None)
        self._detail.setText(f"Save to: {transfer.request.destination}" if transfer else "")
        self._selected_name.setText(
            transfer.metadata.name if transfer and transfer.metadata else "Magnet transfer" if transfer else ""
        )
        if transfer is not None:
            self._progress_label.setText(f"{status_text(transfer)} · {selected_progress_text(transfer)}")
            self._progress.setValue(int(transfer.progress.percentage))
        else:
            self._progress_label.clear()
            self._progress.setValue(0)
        self._progress.setVisible(transfer is not None and transfer.metadata is not None)
        error = (transfer.error or "") if transfer else ""
        self._error_label.set_feedback(error, FeedbackTone.ERROR)
        self._error_label.setVisible(bool(error))
        self._update_actions()

    def set_pending_actions(self, transfer_ids: frozenset[str]) -> None:
        if not self._disposed:
            self._pending_ids = frozenset(transfer_ids)
            self._update_actions()

    def set_operation_error(self, message: str) -> None:
        if not self._disposed:
            self._operation_error.set_feedback(message, FeedbackTone.ERROR)
            self._operation_error.setVisible(bool(message))

    def _can_request(self, action: str, transfer: TorrentTransfer | None) -> bool:
        if (self._disposed or self._dispatching or self._selecting or not self.isEnabled() or transfer is None
                or transfer.id in self._pending_ids):
            return False
        return action in actions_for_status(transfer.status) and not (
            action == "start" and requires_file_selection(transfer)
        )

    def _update_actions(self) -> None:
        transfer = self.selected_transfer
        applicable = actions_for_status(transfer.status) if transfer else frozenset()
        self._select_button.setVisible(
            transfer is not None and transfer.status is TorrentStatus.QUEUED
            and transfer.metadata is not None
        )
        self._select_button.setEnabled(self._can_select(transfer))
        for action, button in self._action_buttons.items():
            button.setVisible(action in applicable)
            button.setEnabled(self._can_request(action, transfer))
        notice = ""
        tone = FeedbackTone.INFO
        if transfer is not None:
            if transfer.id in self._pending_ids:
                notice = "Applying transfer action…"
            elif transfer.status is TorrentStatus.FETCHING_METADATA:
                notice = "Waiting for file information. Once available, choose files before starting."
            elif requires_file_selection(transfer):
                notice = "Choose at least one file before starting the transfer."
                tone = FeedbackTone.WARNING
            elif transfer.status is TorrentStatus.SEEDING:
                notice = "Sharing downloaded files with peers."
        self._status_notice.set_feedback(notice, tone)
        self._status_notice.setVisible(bool(notice))

    def _can_select(self, transfer):
        return (not self._disposed and not self._selecting and not self._dispatching
                and self.isEnabled() and transfer is not None
                and transfer.id not in self._pending_ids
                and transfer.status is TorrentStatus.QUEUED and transfer.metadata is not None)

    def open_selection(self):
        transfer = self.selected_transfer
        if not self._can_select(transfer):
            return
        self._selecting = True
        self._update_actions()
        dialog = None
        try:
            dialog = TorrentSelectionDialog(transfer, self)
            accepted = dialog.exec()
        finally:
            self._selecting = False
            if dialog is not None:
                dialog.deleteLater()
            self._update_actions()
        current = self.selected_transfer
        if accepted and dialog.indices and current == transfer and self._can_select(current):
            self.selection_requested.emit(current.id, dialog.indices)

    def request_action(self, action: str) -> None:
        transfer = self.selected_transfer
        if not self._can_request(action, transfer):
            return
        if action in ("cancel", "remove"):
            answer = QMessageBox.question(
                self, f"{action.capitalize()} torrent",
                f"{action.capitalize()} the selected transfer? Downloaded files will be kept.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        current = self.selected_transfer
        if current is None or current.id != transfer.id or not self._can_request(action, current):
            return
        self.set_operation_error("")
        self._dispatching = True
        self._update_actions()
        try:
            self.action_requested.emit(action, current.id)
        finally:
            self._dispatching = False
            self._update_actions()

    def dispose(self) -> None:
        self._disposed = True
        self.setAcceptDrops(False)
        self._drop_overlay.deactivate()
        self._add_button.setEnabled(False)
        self._update_actions()
