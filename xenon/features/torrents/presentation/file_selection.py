"""Reusable selection of the existing selectable files from torrent metadata."""

from html import escape

from PySide6.QtCore import Qt, QSignalBlocker, Signal
from PySide6.QtWidgets import (
    QHeaderView, QHBoxLayout, QPushButton, QSizePolicy, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from xenon.features.torrents.domain.models import TorrentMetadata
from xenon.features.torrents.presentation.formatting import format_bytes, selection_text
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Spacing


class TorrentFileSelection(WorkspaceSection):
    """Keep a readable selection summary even when the file list is collapsed."""

    changed = Signal()

    def __init__(self, *, collapsible: bool = False, parent: QWidget | None = None):
        super().__init__("Files to download", parent, framed=True)
        self._metadata: TorrentMetadata | None = None
        self._collapsible = collapsible
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._name = workspace_label("", "subheading")
        self._name.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.body.addWidget(self._name)
        self.size_label = workspace_label("", "secondary")
        self.body.addWidget(self.size_label)
        self._warning = FeedbackLabel()
        self._warning.setWordWrap(True)
        self.body.addWidget(self._warning)
        self._details = QWidget()
        details = QVBoxLayout(self._details)
        details.setContentsMargins(0, 0, 0, 0)
        details.setSpacing(Spacing.SM)
        actions = QHBoxLayout()
        self._all_button = QPushButton("Select all")
        self._clear_button = QPushButton("Clear selection")
        self._all_button.clicked.connect(lambda: self._set_all(Qt.CheckState.Checked))
        self._clear_button.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        actions.addWidget(self._all_button)
        actions.addWidget(self._clear_button)
        actions.addStretch()
        details.addLayout(actions)

        self.tree = QTreeWidget()
        self.tree.setAccessibleName("Files to download")
        self.tree.setHeaderLabels(["File", "Size"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setMinimumHeight(144)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.itemChanged.connect(self._refresh)
        details.addWidget(self.tree, 1)
        self.body.addWidget(self._details, 1)
        self._toggle_button = QPushButton("Choose files", self)
        self._toggle_button.setCheckable(True)
        self._toggle_button.toggled.connect(self._set_expanded)
        if collapsible:
            self.header.addWidget(self._toggle_button)
        else:
            self._toggle_button.hide()
        self._set_expanded(not collapsible)
        self._refresh()

    def _set_expanded(self, expanded: bool) -> None:
        self._toggle_button.setText("Hide file list" if expanded else "Choose files")
        self._details.setVisible(expanded)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding if expanded else QSizePolicy.Policy.Maximum,
        )

    def set_files(
        self, metadata: TorrentMetadata | None, selected: tuple[int, ...] | None = None,
    ) -> None:
        self._metadata = metadata
        with QSignalBlocker(self.tree):
            self.tree.clear()
            if metadata is not None:
                for file in metadata.selectable_files:
                    item = QTreeWidgetItem([str(file.path), format_bytes(file.size)])
                    item.setToolTip(0, f"<qt>{escape(str(file.path))}</qt>")
                    item.setToolTip(1, f"{file.size:,} bytes")
                    item.setData(0, Qt.ItemDataRole.UserRole, file.index)
                    item.setCheckState(
                        0, Qt.CheckState.Checked if selected is None or file.index in selected
                        else Qt.CheckState.Unchecked,
                    )
                    self.tree.addTopLevelItem(item)
        self._name.setText(metadata.name if metadata is not None else "")
        self._name.setVisible(metadata is not None)
        if self._collapsible:
            self._toggle_button.setChecked(False)
        self._refresh()

    @property
    def indices(self) -> tuple[int, ...]:
        return tuple(
            item.data(0, Qt.ItemDataRole.UserRole)
            for i in range(self.tree.topLevelItemCount())
            if (item := self.tree.topLevelItem(i)).checkState(0) == Qt.CheckState.Checked
        )

    def _set_all(self, state: Qt.CheckState) -> None:
        with QSignalBlocker(self.tree):
            for i in range(self.tree.topLevelItemCount()):
                self.tree.topLevelItem(i).setCheckState(0, state)
        self._refresh()

    def _refresh(self) -> None:
        indices = set(self.indices)
        files = self._metadata.selectable_files if self._metadata is not None else ()
        size = sum(file.size for file in files if file.index in indices)
        self.size_label.setText(selection_text(len(indices), len(files), size))
        self.size_label.setToolTip(f"{size:,} bytes selected")
        warning = "Select at least one file." if self._metadata is not None and not indices else ""
        self._warning.set_feedback(warning, FeedbackTone.WARNING)
        self._warning.setVisible(bool(warning))
        self._all_button.setEnabled(bool(files) and len(indices) < len(files))
        self._clear_button.setEnabled(bool(indices))
        self.changed.emit()
