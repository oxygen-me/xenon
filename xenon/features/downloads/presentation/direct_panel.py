"""Direct file transfers inside the shared Downloads workspace."""

import os
from pathlib import Path
from urllib.parse import urlsplit

from PySide6.QtCore import QProcess, QSignalBlocker, QStandardPaths, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit,
    QMessageBox, QProgressBar, QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

from xenon.features.downloads.domain.direct import DirectDownloadRequest, DirectDownloadResult
from xenon.features.downloads.execution.direct_service import DirectDownloadService
from xenon.features.downloads.execution.direct_resume import RetainedDirectDownload
from xenon.features.downloads.presentation.formatting import format_bytes
from xenon.features.downloads.presentation.direct_batch_panel import DirectBatchPanel
from xenon.features.downloads.validation.direct import (
    suggest_direct_filename, validate_direct_filename, validate_direct_request,
)
from xenon.gui.components.feedback import FeedbackLabel
from xenon.gui.components.workspace_page import WorkspaceSection, workspace_label
from xenon.gui.presentation.feedback import FeedbackTone
from xenon.gui.theme.tokens import Dimensions, Spacing
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.shared.errors import ValidationError, XenonError
from xenon.shared.events.bus import EventBus
from xenon.shared.files.validation import validate_local_path
from xenon.shared.media.handoff import HandoffTarget, MediaHandoff, direct_media_targets, validate_handoff_file
from xenon.shared.events.types import (
    TaskDetailChanged, TaskFinished, TaskProgressChanged, TaskStateChanged,
)
from xenon.shared.tasks.models import Task, TaskStatus


class DirectDownloadPanel(QWidget):
    """Independent form and task lifecycle; switching modes never cancels work."""

    handoff_requested = Signal(object)

    def __init__(
        self, event_bus: EventBus, task_manager: TaskManager,
        service: DirectDownloadService, parent: QWidget | None = None, *,
        default_directory: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("directDownloadPanel")
        self._manager = task_manager
        self._service = service
        self._default_directory = default_directory
        self._task: Task | None = None
        self._result: DirectDownloadResult | None = None
        self._records: tuple[RetainedDirectDownload, ...] = ()
        self._recovery_error = False
        self._failed_discard: Path | None = None
        self._submitting = False
        self._disposed = False
        self._filename_edited = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(Spacing.XL)
        modes = QHBoxLayout()
        modes.setSpacing(Spacing.SM)
        self._single_mode_button = QPushButton("Single file")
        self._batch_mode_button = QPushButton("Batch")
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        for button in (self._single_mode_button, self._batch_mode_button):
            button.setCheckable(True)
            button.setFixedHeight(Dimensions.CONTROL_HEIGHT)
            self._mode_group.addButton(button)
            modes.addWidget(button)
        modes.addStretch()
        self._single_mode_button.setChecked(True)
        layout.addLayout(modes)

        self._single_workspace = QWidget()
        single = QVBoxLayout(self._single_workspace)
        single.setContentsMargins(0, 0, 0, 0)
        single.setSpacing(Spacing.XL)
        single.addWidget(self._build_recovery())
        single.addWidget(self._build_source())
        single.addWidget(self._build_destination())
        single.addWidget(self._build_transfer())
        single.addWidget(self._build_result())
        layout.addWidget(self._single_workspace)
        self._batch_panel = DirectBatchPanel(event_bus, task_manager, service, self, default_directory=default_directory)
        self._batch_panel.finished.connect(self.refresh_retained)
        self._batch_panel.hide()
        layout.addWidget(self._batch_panel)
        self._single_mode_button.toggled.connect(self._switch_mode)

        self._subscriptions = tuple(
            event_bus.subscribe(event_type, self._on_task_event)
            for event_type in (TaskDetailChanged, TaskProgressChanged, TaskStateChanged, TaskFinished)
        )
        self._url_field.textChanged.connect(self._url_changed)
        self._filename_field.textEdited.connect(self._filename_changed)
        self._filename_field.textChanged.connect(self._destination_changed)
        self._directory_field.textChanged.connect(self._destination_changed)
        self._overwrite_checkbox.toggled.connect(self._refresh_controls)
        self._http_checkbox.toggled.connect(self._refresh_controls)
        self._refresh_controls()
        self.refresh_retained()

    def _switch_mode(self, single: bool) -> None:
        self._single_workspace.setVisible(single)
        self._batch_panel.setVisible(not single)
        if single:
            self.refresh_retained()

    @staticmethod
    def _feedback() -> FeedbackLabel:
        label = FeedbackLabel()
        label.setWordWrap(True)
        label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.hide()
        return label

    @staticmethod
    def _message(label: FeedbackLabel, text: str, tone=FeedbackTone.NEUTRAL) -> None:
        label.set_feedback(text, tone)
        label.setVisible(bool(text))

    @staticmethod
    def _control_height(*widgets) -> None:
        for widget in widgets:
            widget.setFixedHeight(Dimensions.CONTROL_HEIGHT)

    @property
    def is_downloading(self) -> bool:
        return self._submitting or self._task is not None

    @property
    def download_result(self) -> DirectDownloadResult | None:
        return self._result

    def _build_recovery(self) -> WorkspaceSection:
        self._recovery = WorkspaceSection("Retained downloads", framed=True)
        self._retained_combo = QComboBox()
        self._retained_combo.setAccessibleName("Retained download")
        self._retained_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon,
        )
        self._retained_combo.setMinimumContentsLength(20)
        self._retained_combo.currentIndexChanged.connect(self._refresh_recovery_selection)
        self._use_retained_button = QPushButton("Select for resume")
        self._discard_button = QPushButton("Discard partial")
        self._forget_button = QPushButton("Forget record")
        self._refresh_button = QPushButton("Refresh")
        self._recovery.header.addWidget(self._refresh_button)
        self._use_retained_button.clicked.connect(self._use_retained)
        self._discard_button.clicked.connect(self._discard_retained)
        self._forget_button.clicked.connect(self._forget_retained)
        self._refresh_button.clicked.connect(self.refresh_retained)
        self._control_height(self._retained_combo, self._use_retained_button,
                             self._discard_button, self._forget_button, self._refresh_button)
        row = QHBoxLayout()
        row.setSpacing(Spacing.SM)
        row.addWidget(self._retained_combo, 1)
        row.addWidget(self._use_retained_button)
        row.addWidget(self._discard_button)
        row.addWidget(self._forget_button)
        self._recovery.body.addLayout(row)
        self._retained_path = workspace_label("", "secondary")
        self._retained_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._retained_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._recovery.body.addWidget(self._retained_path)
        self._recovery_status = self._feedback()
        self._recovery.body.addWidget(self._recovery_status)
        self._recovery.hide()
        return self._recovery

    def _build_source(self) -> WorkspaceSection:
        section = WorkspaceSection("Source", framed=True)
        self._url_field = QLineEdit()
        self._url_field.setAccessibleName("Direct file URL")
        self._url_field.setPlaceholderText("https://example.com/file")
        self._control_height(self._url_field)
        section.body.addWidget(self._url_field)
        self._http_checkbox = QCheckBox("Allow unencrypted HTTP for this URL")
        self._http_checkbox.hide()
        section.body.addWidget(self._http_checkbox)
        return section

    def _build_destination(self) -> WorkspaceSection:
        section = WorkspaceSection("Save as", framed=True)
        form = QFormLayout()
        form.setHorizontalSpacing(Spacing.LG)
        form.setVerticalSpacing(Spacing.SM)
        self._directory_field = QLineEdit(
            str(self._default_directory) if self._default_directory is not None else
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        self._directory_field.setAccessibleName("Direct download output directory")
        self._browse_button = QPushButton("Choose folder…")
        self._browse_button.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self._directory_field, 1)
        row.addWidget(self._browse_button)
        form.addRow("Folder", row)
        self._filename_field = QLineEdit()
        self._filename_field.setAccessibleName("Direct download filename")
        self._filename_field.setPlaceholderText("File name")
        form.addRow("File name", self._filename_field)
        self._control_height(self._directory_field, self._browse_button, self._filename_field)
        section.body.addLayout(form)
        self._overwrite_checkbox = QCheckBox("Replace existing file")
        section.body.addWidget(self._overwrite_checkbox)
        self._validation_status = self._feedback()
        section.body.addWidget(self._validation_status)
        return section

    def _build_transfer(self) -> WorkspaceSection:
        section = WorkspaceSection("Download", framed=True)
        self._start_button = QPushButton("Download file")
        self._start_button.setProperty("primaryAction", True)
        self._cancel_button = QPushButton("Cancel download")
        self._control_height(self._start_button, self._cancel_button)
        self._start_button.clicked.connect(self.start_download)
        self._cancel_button.clicked.connect(self.cancel_download)
        section.header.addWidget(self._start_button)
        section.header.addWidget(self._cancel_button)
        self._status = self._feedback()
        section.body.addWidget(self._status)
        self._progress = QProgressBar()
        self._progress.setAccessibleName("Direct download progress")
        self._progress.hide()
        section.body.addWidget(self._progress)
        self._detail = workspace_label("", "secondary")
        self._detail.hide()
        section.body.addWidget(self._detail)
        return section

    def _build_result(self) -> WorkspaceSection:
        self._result_section = WorkspaceSection("Saved file", framed=True)
        self._reveal_button = QPushButton("Show in Explorer")
        self._control_height(self._reveal_button)
        self._reveal_button.clicked.connect(self._reveal_output)
        self._inspect_button = QPushButton("Inspect")
        self._convert_button = QPushButton("Convert")
        self._edit_button = QPushButton("Edit")
        self._control_height(self._inspect_button, self._convert_button, self._edit_button)
        self._inspect_button.clicked.connect(lambda: self._request_handoff(HandoffTarget.INSPECT))
        self._convert_button.clicked.connect(lambda: self._request_handoff(HandoffTarget.CONVERT))
        self._edit_button.clicked.connect(lambda: self._request_handoff(HandoffTarget.EDIT))
        self._result_section.header.addWidget(self._inspect_button)
        self._result_section.header.addWidget(self._convert_button)
        self._result_section.header.addWidget(self._edit_button)
        self._result_section.header.addWidget(self._reveal_button)
        self._result_path = workspace_label("", "body")
        self._result_path.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._result_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._result_summary = workspace_label("", "secondary")
        self._result_section.body.addWidget(self._result_path)
        self._result_section.body.addWidget(self._result_summary)
        self._result_section.hide()
        return self._result_section

    def _url_changed(self) -> None:
        if not self._filename_edited or not self._filename_field.text():
            try:
                suggestion = suggest_direct_filename(self._url_field.text())
            except ValidationError:
                suggestion = ""
            with QSignalBlocker(self._filename_field):
                self._filename_field.setText(suggestion)
        with QSignalBlocker(self._http_checkbox), QSignalBlocker(self._overwrite_checkbox):
            self._http_checkbox.setChecked(False)
            self._overwrite_checkbox.setChecked(False)
        self._refresh_controls()

    def _filename_changed(self) -> None:
        self._filename_edited = bool(self._filename_field.text())

    def _destination_changed(self) -> None:
        with QSignalBlocker(self._overwrite_checkbox):
            self._overwrite_checkbox.setChecked(False)
        self._refresh_controls()

    def _browse(self) -> None:
        if self.is_downloading or self._disposed:
            return
        selected = QFileDialog.getExistingDirectory(
            self, "Select output directory", self._directory_field.text(),
        )
        if selected:
            self._directory_field.setText(selected)

    def _destination(self) -> Path:
        validate_direct_filename(self._filename_field.text())
        folder = Path(self._directory_field.text()).expanduser()
        if not folder.is_absolute() or ".." in folder.parts:
            raise ValidationError("Choose an existing absolute output directory.")
        destination = folder / self._filename_field.text()
        if os.name == "nt":
            validate_local_path(destination)
        if not folder.is_dir():
            raise ValidationError("Choose an existing absolute output directory.")
        if destination.is_symlink() or (destination.exists() and not destination.is_file()):
            raise ValidationError("The destination must be an ordinary file.")
        return destination

    def _record_for(self, destination: Path) -> RetainedDirectDownload | None:
        return next((item for item in self._records if item.destination == destination), None)

    def _request(self) -> DirectDownloadRequest:
        destination = self._destination()
        request = DirectDownloadRequest(
            self._url_field.text(), destination,
            overwrite=self._overwrite_checkbox.isChecked(),
            resume=self._record_for(destination) is not None,
            allow_insecure_http=self._http_checkbox.isChecked(),
        )
        validate_direct_request(request)
        if destination.exists() and not request.overwrite:
            raise ValidationError("Confirm replacement of the existing file.")
        return request

    def _refresh_controls(self) -> None:
        busy = self.is_downloading
        enabled = not self._disposed and not busy
        for control in (self._url_field, self._directory_field, self._filename_field,
                        self._browse_button, self._overwrite_checkbox, self._http_checkbox,
                        self._refresh_button):
            control.setEnabled(enabled)

        try:
            plain_http = urlsplit(self._url_field.text()).scheme == "http"
        except ValueError:
            plain_http = False
        self._http_checkbox.setVisible(plain_http)
        self._start_button.setEnabled(False)
        self._cancel_button.setVisible(busy)
        self._cancel_button.setEnabled(
            not self._disposed and self._task is not None
            and self._task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING),
        )
        if enabled:
            self._start_button.setText("Download file")
            try:
                destination = self._destination()
                if self._record_for(destination) is not None:
                    self._start_button.setText("Resume download")
            except (XenonError, OSError, ValueError, RuntimeError):
                pass
            try:
                request = self._request()
            except (XenonError, OSError, ValueError, RuntimeError) as error:
                self._message(self._validation_status, str(error) if self._url_field.text() else "",
                              FeedbackTone.WARNING)
            else:
                self._message(
                    self._validation_status,
                    "Enter the original URL to resume this retained download."
                    if request.resume else "",
                    FeedbackTone.INFO,
                )
                self._start_button.setEnabled(True)
        self._refresh_recovery_selection()
        targets = direct_media_targets(self._result.output_path) if enabled and self._result else ()
        for button, target in ((self._inspect_button, HandoffTarget.INSPECT),
                               (self._convert_button, HandoffTarget.CONVERT),
                               (self._edit_button, HandoffTarget.EDIT)):
            button.setVisible(target in targets)
            button.setEnabled(target in targets)

    def _selected_record(self) -> RetainedDirectDownload | None:
        data = self._retained_combo.currentData()
        return data if isinstance(data, RetainedDirectDownload) else None

    def refresh_retained(self) -> None:
        if self._disposed or self.is_downloading:
            return
        selected = self._selected_record()
        self._recovery_error = False
        try:
            self._records = self._service.list_retained()
        except (XenonError, OSError) as error:
            self._records = ()
            self._recovery_error = True
            self._message(self._recovery_status, str(error), FeedbackTone.ERROR)
        else:
            self._message(self._recovery_status, "")
        with QSignalBlocker(self._retained_combo):
            self._retained_combo.clear()
            for record in self._records:
                self._retained_combo.addItem(
                    f"{record.destination.name} · {format_bytes(record.condition.offset)}",
                    record,
                )
            if selected is not None:
                for index, record in enumerate(self._records):
                    if record.destination == selected.destination:
                        self._retained_combo.setCurrentIndex(index)
                        break
        self._recovery.setVisible(bool(self._records) or self._recovery_error)
        self._refresh_controls()

    def _refresh_recovery_selection(self) -> None:
        record = self._selected_record()
        available = not self.is_downloading and not self._disposed
        self._retained_combo.setEnabled(available and record is not None)
        self._retained_combo.setVisible(record is not None)
        self._use_retained_button.setVisible(record is not None)
        self._use_retained_button.setEnabled(available and record is not None)
        self._discard_button.setVisible(record is not None)
        self._discard_button.setEnabled(available and record is not None)
        self._retained_path.setText(str(record.destination) if record else "")
        self._retained_path.setVisible(record is not None)
        forget = self._recovery_error or (
            record is not None and record.destination == self._failed_discard
        )
        self._forget_button.setVisible(forget)
        self._forget_button.setEnabled(available and forget)

    def _use_retained(self) -> None:
        record = self._selected_record()
        if record is None or self.is_downloading or self._disposed:
            return
        with QSignalBlocker(self._directory_field), QSignalBlocker(self._filename_field), \
                QSignalBlocker(self._overwrite_checkbox):
            self._directory_field.setText(str(record.destination.parent))
            self._filename_field.setText(record.destination.name)
            self._overwrite_checkbox.setChecked(False)
        self._filename_edited = True
        self._refresh_controls()
        self._url_field.setFocus(Qt.FocusReason.OtherFocusReason)

    def _confirm(self, title: str, message: str) -> bool:
        return QMessageBox.question(
            self, title, message,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes

    def _discard_retained(self) -> None:
        record = self._selected_record()
        if record is None or self.is_downloading or self._disposed:
            return
        if not self._confirm("Discard partial download", "Delete the selected incomplete download?"):
            return
        try:
            self._service.discard_retained(record.destination)
        except (XenonError, OSError) as error:
            self._failed_discard = record.destination
            self._message(self._recovery_status, str(error), FeedbackTone.ERROR)
            self._refresh_recovery_selection()
        else:
            self._failed_discard = None
            self.refresh_retained()

    def _forget_retained(self) -> None:
        if self.is_downloading or self._disposed:
            return
        record = self._selected_record()
        try:
            destination = record.destination if record else self._destination()
        except (XenonError, OSError, ValueError, RuntimeError):
            self._message(self._recovery_status, "Enter the affected folder and file name first.",
                          FeedbackTone.WARNING)
            return
        if not self._confirm(
            "Forget recovery record",
            "Remove the recovery information for this destination? Incomplete file data will be left untouched.",
        ):
            return
        try:
            self._service.forget_retained(destination)
        except (XenonError, OSError) as error:
            self._message(self._recovery_status, str(error), FeedbackTone.ERROR)
        else:
            self._failed_discard = None
            self.refresh_retained()

    def start_download(self) -> None:
        if self.is_downloading or self._disposed:
            return
        try:
            request = self._request()
            # If recovery state changed since the form was drawn, require
            # another explicit click rather than silently switching actions.
            current = self._service.retained(request.output_path)
            if request.resume != (current is not None):
                self.refresh_retained()
                if current is not None and self._record_for(request.output_path) is None:
                    self._records += (current,)
                    self._retained_combo.addItem(
                        f"{current.destination.name} · {format_bytes(current.condition.offset)}",
                        current,
                    )
                    self._recovery.show()
                    self._refresh_controls()
                self._message(self._status, "Recovery state changed. Review the destination and try again.",
                              FeedbackTone.WARNING)
                return
        except (XenonError, OSError, ValueError, RuntimeError) as error:
            self._message(self._status, str(error), FeedbackTone.ERROR)
            return

        self._result = None
        self._result_section.hide()
        self._detail.hide()
        self._progress.setRange(0, 0)
        self._progress.show()
        self._message(self._status, "Starting download…", FeedbackTone.INFO)
        self._submitting = True
        self._refresh_controls()
        try:
            task = self._service.submit(request)
            if self._disposed:
                if task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                    self._manager.request_cancellation(task.id)
                return
            self._task = task
        except Exception as error:
            self._message(self._status, str(error) or type(error).__name__, FeedbackTone.ERROR)
            self._progress.hide()
        finally:
            self._submitting = False
            self._refresh_controls()
        self._sync_task()

    def cancel_download(self) -> None:
        if self._task is not None and self._task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
            self._manager.request_cancellation(self._task.id)

    def _on_task_event(self, event) -> None:
        if self._disposed or self._task is None or event.task_id != self._task.id:
            return
        if isinstance(event, TaskDetailChanged):
            self._detail.setText(event.detail)
            self._detail.show()
            return
        if isinstance(event, TaskStateChanged) and self._task.is_finished:
            return
        self._sync_task()

    def _sync_task(self) -> None:
        task = self._task
        if self._disposed or task is None:
            return
        if task.progress is not None:
            self._progress.setRange(0, 100)
            self._progress.setValue(int(task.progress))
        if task.status == TaskStatus.CANCELLING:
            self._message(self._status, "Cancelling download…", FeedbackTone.INFO)
        elif task.status == TaskStatus.QUEUED:
            self._message(self._status, "Download queued.", FeedbackTone.INFO)
        elif task.status == TaskStatus.RUNNING:
            self._message(self._status, "Downloading…", FeedbackTone.INFO)
        elif task.is_finished:
            self._task = None
            self._progress.hide()
            self._detail.hide()
            if task.status == TaskStatus.COMPLETED and isinstance(task.result, DirectDownloadResult):
                self._result = task.result
                self._result_path.setText(str(self._result.output_path))
                self._result_summary.setText(
                    f"{format_bytes(self._result.output_size)} · {self._result.elapsed_time:.2f} seconds",
                )
                self._result_section.show()
                self._message(self._status, "Download complete.", FeedbackTone.SUCCESS)
            elif task.status == TaskStatus.CANCELLED:
                self._message(self._status, "Download cancelled.")
            else:
                self._message(self._status, task.error or "Invalid download result.", FeedbackTone.ERROR)
            self.refresh_retained()
        self._refresh_controls()

    def _request_handoff(self, target: HandoffTarget) -> None:
        if self._disposed or self.is_downloading or self._result is None:
            return
        path = self._result.output_path
        if target not in direct_media_targets(path):
            return
        try:
            validate_handoff_file(path)
        except (OSError, XenonError) as error:
            self.set_handoff_error(f"Downloaded file is unavailable: {error}")
            return
        self.handoff_requested.emit(MediaHandoff(path, target))

    def set_handoff_error(self, message: str) -> None:
        self._message(self._status, message, FeedbackTone.ERROR)

    def _reveal_output(self) -> None:
        if self._disposed or self._result is None:
            return
        path = self._result.output_path
        try:
            if path.is_symlink() or not path.is_file():
                raise OSError("The downloaded file is no longer available.")
            started, _ = QProcess.startDetached("explorer.exe", ["/select,", str(path)])
            if not started:
                raise OSError("Unable to show the downloaded file.")
        except OSError as error:
            self._message(self._status, str(error), FeedbackTone.ERROR)

    def dispose(self) -> None:
        if self._disposed:
            return
        self._disposed = True
        self._batch_panel.dispose()
        self.cancel_download()
        for subscription in self._subscriptions:
            subscription.cancel()
        self._task = None
        self._refresh_controls()
