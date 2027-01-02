"""Configure a torrent before registration."""

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QStandardPaths
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout,
    QLineEdit, QPushButton, QVBoxLayout,
)

from xenon.shared.errors import XenonError, ValidationError
from xenon.features.torrents.domain.models import (
    TorrentMetadata, TorrentRequest, TorrentSource, TorrentSourceType,
)
from xenon.features.torrents.validation.request import validate_torrent_request, validate_magnet_uri
from xenon.features.torrents.validation.destination import resolve_torrent_destination
from xenon.features.torrents.presentation.file_selection import TorrentFileSelection
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Spacing


class TorrentImportDialog(QDialog):
    """Collect a request; the caller owns registration and native operations."""

    def __init__(self, inspect: Callable[[Path], TorrentMetadata], parent=None,
                 *, allow_magnets: bool = False, initial_source: Path | str | None = None,
                 default_directory: Path | None = None):
        super().__init__(parent)
        self._inspect = inspect
        self._allow_magnets = allow_magnets
        self._metadata = None
        self.request = None
        self.setWindowTitle("Add torrent")
        self.resize(680, 500)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([Spacing.LG] * 4))
        layout.setSpacing(Spacing.MD)
        source_section = WorkspaceSection("Torrent source", framed=True)
        self._source = QLineEdit()
        self._source.setAccessibleName("Torrent source")
        self._source.setPlaceholderText(".torrent file or magnet link" if allow_magnets else ".torrent file")
        browse = QPushButton("Choose file…")
        browse.clicked.connect(self._browse_source)
        self._preview_button = QPushButton("Preview files")
        self._preview_button.clicked.connect(self.inspect_source)
        row = QHBoxLayout()
        row.addWidget(self._source, 1)
        row.addWidget(browse)
        row.addWidget(self._preview_button)
        source_section.body.addLayout(row)
        self._source_hint = FeedbackLabel()
        self._source_hint.setWordWrap(True)
        source_section.body.addWidget(self._source_hint)
        layout.addWidget(source_section)

        self._selection = TorrentFileSelection(collapsible=True, parent=self)
        self._files = self._selection.tree
        self._size = self._selection.size_label
        layout.addWidget(self._selection, 1)
        self._selection.hide()

        destination_section = WorkspaceSection("Save to folder", framed=True)
        self._destination = QLineEdit(
            str(default_directory) if default_directory is not None else
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        self._destination.setAccessibleName("Save to folder")
        destination_browse = QPushButton("Choose folder…")
        destination_browse.clicked.connect(self._browse_destination)
        row = QHBoxLayout()
        row.addWidget(self._destination, 1)
        row.addWidget(destination_browse)
        destination_section.body.addLayout(row)
        layout.addWidget(destination_section)
        layout.addStretch(0)
        self._feedback = FeedbackLabel()
        self._feedback.setWordWrap(True)
        self._feedback.hide()
        layout.addWidget(self._feedback)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._confirm.setText("Add torrent")
        self._confirm.setProperty("primaryAction", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._source.textChanged.connect(self._clear_preview)
        self._selection.changed.connect(self._update_confirm)
        self._clear_preview()
        if initial_source is not None:
            self._source.setText(str(initial_source))
            self.inspect_source()

    def _browse_source(self):
        path, _ = QFileDialog.getOpenFileName(self, "Select torrent", "", "Torrent files (*.torrent)")
        if path:
            self._source.setText(path)
            self.inspect_source()

    def _browse_destination(self):
        path = QFileDialog.getExistingDirectory(self, "Select destination", self._destination.text())
        if path:
            self._destination.setText(path)

    def _set_feedback(self, message: str, tone: FeedbackTone = FeedbackTone.NEUTRAL):
        self._feedback.set_feedback(message, tone)
        self._feedback.setVisible(bool(message))

    def _clear_preview(self):
        self._metadata = None
        self._selection.set_files(None)
        self._selection.hide()
        self._set_feedback("")
        magnet = self._source.text().strip().lower().startswith("magnet:")
        self._preview_button.setVisible(not (magnet and self._allow_magnets))
        if magnet and self._allow_magnets:
            hint = "Add the torrent to find its files, then choose what to download before starting."
        elif self._source.text().strip():
            hint = "Preview files before adding the torrent."
        else:
            hint = ""
        self._source_hint.set_feedback(hint)
        self._source_hint.setVisible(bool(hint))
        self._update_confirm()

    def _get_source(self):
        value = self._source.text().strip()
        if not value:
            raise ValidationError("Select a torrent source.")
        if value.lower().startswith("magnet:"):
            if not self._allow_magnets:
                raise ValidationError("Magnet links are not enabled.")
            return TorrentSource(TorrentSourceType.MAGNET, value)
        return TorrentSource(TorrentSourceType.FILE, Path(value))

    def inspect_source(self):
        self._clear_preview()
        try:
            source = self._get_source()
            if source.source_type is TorrentSourceType.MAGNET:
                validate_magnet_uri(source.value)
                return
            self._metadata = self._inspect(source.value)
        except XenonError as error:
            self._set_feedback(str(error), FeedbackTone.ERROR)
            return
        self._source_hint.hide()
        self._selection.set_files(self._metadata)
        self._selection.show()
        self._update_confirm()

    def _selected_indices(self):
        return self._selection.indices

    def _update_confirm(self):
        magnet = (self._allow_magnets
                  and self._source.text().strip().lower().startswith("magnet:"))
        self._confirm.setEnabled(magnet or (self._metadata is not None and bool(self._selected_indices())))

    def accept(self):
        try:
            source = self._get_source()
            if source.source_type is TorrentSourceType.FILE and self._metadata is None:
                raise ValidationError("Preview the torrent files before adding it.")
            if not self._destination.text().strip():
                raise ValidationError("Select a destination.")
            request = TorrentRequest(source, Path(self._destination.text()),
                                     self._selected_indices() if self._metadata else None)
            validate_torrent_request(request)
            destination = resolve_torrent_destination(request.destination)
            self.request = TorrentRequest(source, destination, request.selected_file_indices)
        except XenonError as error:
            self._set_feedback(str(error), FeedbackTone.ERROR)
            return
        super().accept()


class TorrentSelectionDialog(QDialog):
    """Edit the selection of a queued transfer without activating it."""

    def __init__(self, transfer, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose torrent files")
        self.resize(640, 480)
        self.indices = None
        self._metadata = transfer.metadata
        layout = QVBoxLayout(self)
        layout.setContentsMargins(*([Spacing.LG] * 4))
        self._selection = TorrentFileSelection(parent=self)
        self._files = self._selection.tree
        self._size = self._selection.size_label
        layout.addWidget(self._selection, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._confirm = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._confirm.setText("Save selection")
        self._confirm.setProperty("primaryAction", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._selection.changed.connect(self._update_confirm)
        self._selection.set_files(self._metadata, transfer.request.selected_file_indices)

    def _selected_indices(self):
        return self._selection.indices

    def _update_confirm(self):
        self._confirm.setEnabled(bool(self._selected_indices()))

    def accept(self):
        indices = self._selected_indices()
        if indices:
            self.indices = indices
            super().accept()
