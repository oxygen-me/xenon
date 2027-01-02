"""Exclusive headless profile and task execution using the existing services."""

from collections.abc import Callable, Iterator
from contextlib import contextmanager
import logging
from pathlib import Path
import signal
import sys

from PySide6.QtCore import QCoreApplication, QEventLoop, QTimer

from xenon.application.paths import legacy_user_data_directory, user_data_directory
from xenon.application.services.media_probe import MediaProbeService
from xenon.application.startup.profile import MigrationDeclined, acquire_profile
from xenon.cli.presentation import terminal_text
from xenon.features.settings.domain.models import ApplicationSettings
from xenon.features.settings.persistence.store import SettingsStore
from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegLocator
from xenon.infrastructure.dependencies.ytdlp.locator import YtDlpLocator
from xenon.infrastructure.dependencies.installer import recover_updates
from xenon.infrastructure.media.ffprobe.engine import FFprobeEngine
from xenon.infrastructure.tasks.qt_manager import TaskManager
from xenon.metadata import EXECUTABLE_NAME, ORGANIZATION_NAME, VERSION
from xenon.shared.errors import ConfigurationError, OperationCancelledError, OperationError, ValidationError
from xenon.shared.events.bus import EventBus
from xenon.shared.events.types import TaskWorkerReleased
from xenon.shared.files.validation import validate_absolute_local_path, validate_local_path
from xenon.shared.media.models import MediaInfo
from xenon.shared.tasks.batches import TaskBatch
from xenon.shared.tasks.destinations import SourceClaim
from xenon.shared.tasks.models import Task, TaskStatus


class InterruptFlag:
    def __init__(self):
        self.requested = False

    def request(self, *_):
        # Signal handler only sets a flag; Qt and the task manager stay on
        # their owning thread. Repeated Ctrl+C never skips worker cleanup.
        self.requested = True

    def check(self):
        if self.requested:
            raise OperationCancelledError("Operation cancelled.")


@contextmanager
def console_interrupts() -> Iterator[InterruptFlag]:
    interrupt = InterruptFlag()
    previous = signal.signal(signal.SIGINT, interrupt.request)
    try:
        yield interrupt
    finally:
        signal.signal(signal.SIGINT, previous)


def _review_source(value: str) -> SourceClaim:
    try:
        path = Path(value)
        validate_local_path(path)
        expanded = path.expanduser()
        validate_local_path(expanded)
        resolved = expanded.resolve(strict=True)
        validate_absolute_local_path(resolved)
        return SourceClaim.capture(resolved)
    except (OSError, RuntimeError, ValueError) as error:
        raise ValidationError(f"Unable to resolve input file: {value}") from error


class ConsoleRuntime:
    """One scheduler under the primary profile lock, with no GUI services."""

    def __init__(self, root: Path, settings: ApplicationSettings, interrupt: InterruptFlag):
        self._application = QCoreApplication.instance()
        self.root = root
        self.settings = settings
        self.interrupt = interrupt
        self.bus = EventBus()
        self.tasks = TaskManager(self.bus, preferences=settings.scheduling)

    def locator(self) -> FFmpegLocator:
        return FFmpegLocator(
            managed_directory=self.root / "tools" / "ffmpeg" / "bin",
            configured_directory=self.settings.ffmpeg_directory,
            freeze_missing_managed=True,
        )

    def ytdlp_locator(self) -> YtDlpLocator:
        return YtDlpLocator(
            managed_directory=self.root / "tools" / "yt-dlp",
            configured_path=self.settings.ytdlp_path,
            freeze_missing_managed=True,
        )

    def run_task(self, submit: Callable[[], Task]) -> Task:
        """Run one scheduler task through worker/resource release."""
        return self._wait_for_tasks(submit)[0]

    def run_batch(
        self, submit: Callable[[], TaskBatch], *,
        progress: Callable[[tuple[Task, ...]], None] | None = None,
    ) -> tuple[Task, ...]:
        """Run one atomic submission and collect results in input order."""
        return self._wait_for_tasks(submit, progress=progress)

    def _wait_for_tasks(
        self, submit: Callable[[], Task | TaskBatch], *,
        progress: Callable[[tuple[Task, ...]], None] | None = None,
    ) -> tuple[Task, ...]:
        self.interrupt.check()
        loop = QEventLoop()
        timer = QTimer()
        timer.setInterval(50)
        released = set()
        ids = set()
        tasks = ()
        batch = None

        def worker_released(event: TaskWorkerReleased):
            released.add(event.task_id)
            if ids and ids <= released:
                loop.quit()

        def poll():
            if self.interrupt.requested:
                if batch is not None:
                    # Cancel queued members atomically; cancelling one at a
                    # time could admit another member between cancellations.
                    self.tasks.cancel_batch(batch.id)
                else:
                    for task in tasks:
                        if task.status in (TaskStatus.QUEUED, TaskStatus.RUNNING):
                            self.tasks.request_cancellation(task.id)
            if ids and ids <= released:
                loop.quit()
            elif progress is not None and tasks:
                progress(tasks)

        subscription = self.bus.subscribe(TaskWorkerReleased, worker_released)
        timer.timeout.connect(poll)
        logger = logging.getLogger("xenon.infrastructure.tasks.qt_worker")
        previous_level = logger.level
        logger.setLevel(logging.CRITICAL)
        try:
            submission = submit()
            if isinstance(submission, TaskBatch):
                batch = submission
                tasks = tuple(self.tasks.get(task_id) for task_id in batch.task_ids)
            else:
                tasks = (submission,)
            if not tasks or any(task is None for task in tasks):
                raise OperationError("Submitted tasks could not be retrieved.")
            ids = {task.id for task in tasks}
            poll()
            if not ids <= released:
                timer.start()
                loop.exec()
            if not ids <= released or any(not task.is_finished for task in tasks):
                raise OperationError("Task execution ended before worker cleanup completed.")
            return tasks
        finally:
            logger.setLevel(previous_level)
            timer.stop()
            subscription.cancel()

    def close(self):
        # The profile must stay locked through actual worker termination.
        self.tasks.shutdown()


def _decline_migration(legacy: Path, canonical: Path) -> bool:
    return False


def _core_application() -> QCoreApplication:
    app = QCoreApplication.instance()
    if app is None:
        app = QCoreApplication([EXECUTABLE_NAME + "-cli"])
        app.setApplicationName(EXECUTABLE_NAME)
        app.setApplicationVersion(VERSION)
        app.setOrganizationName(ORGANIZATION_NAME)
    return app


@contextmanager
def open_console_runtime(interrupt: InterruptFlag) -> Iterator[ConsoleRuntime]:
    interrupt.check()
    # Keep a headless Qt application alive throughout the exclusive session.
    app = _core_application()
    root = user_data_directory()
    try:
        ownership = acquire_profile(
            legacy_user_data_directory(), root, perform_migration=_decline_migration,
        )
    except MigrationDeclined as error:
        raise ConfigurationError(
            "Profile migration is required. Open the Xenon GUI to review and complete migration first."
        ) from error
    if ownership.forward_only:
        ownership.unlock()
        raise ConfigurationError("The Xenon profile is in use. Close Xenon and other CLI jobs, then retry.")

    runtime = None
    try:
        interrupt.check()
        try:
            settings = SettingsStore(root / "settings.json").load()
        except ConfigurationError as error:
            raise ConfigurationError(
                f"Saved settings could not be loaded: {error} Recover them in Xenon Settings."
            ) from error
        # Recover only previously authorized managed operations, exactly as
        # the primary GUI does. Do not open the library, transfers or setup.
        for message in recover_updates(root / "tools"):
            print(f"Notice: {terminal_text(message)}", file=sys.stderr, flush=True)
        interrupt.check()
        runtime = ConsoleRuntime(root, settings, interrupt)
        yield runtime
    finally:
        if runtime is not None:
            runtime.close()
        ownership.unlock()


def inspect_media(value: str) -> MediaInfo:
    """Inspect a reviewed local file with the ordinary media probe service."""
    with console_interrupts() as interrupt:
        claim = _review_source(value)
        path = claim.requested
        with open_console_runtime(interrupt) as runtime:
            service = MediaProbeService(FFprobeEngine(runtime.locator()), runtime.tasks)
            task, = runtime.run_batch(
                lambda: service.submit_batch((path,), reviewed_sources=(claim,))
            )
            if task.status is TaskStatus.CANCELLED:
                raise OperationCancelledError("Inspection cancelled.")
            if task.status is not TaskStatus.COMPLETED or not isinstance(task.result, MediaInfo):
                raise OperationError(task.error or "Inspection did not produce media information.")
            return task.result
