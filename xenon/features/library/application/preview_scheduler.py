"""Small cancellable preview queue; no Qt or catalog interaction."""

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from threading import Event
import logging

from xenon.features.library.domain.previews import MAX_VISIBLE_PREVIEWS, preview_key
from xenon.shared.errors import OperationCancelledError


logger = logging.getLogger(__name__)
MAX_WORKERS = 2
MAX_FAILURES = 512


class PreviewScheduler:
    """Own at most two submitted jobs and only retain currently wanted images."""

    def __init__(self, generate, *, workers=MAX_WORKERS):
        if not 1 <= workers <= MAX_WORKERS:
            raise ValueError("Invalid preview worker count.")
        self._generate = generate
        self._workers = workers
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="library-preview")
        self._wanted = {}
        self._running = {}
        self._results = {}
        self._failed = OrderedDict()
        self._closed = False
        self._tools = None

    @property
    def results(self):
        return self._results

    @property
    def pending(self):
        return len(self._running)

    def set_visible(self, entries, tools):
        if self._closed:
            return
        if tools != self._tools:
            self.invalidate()
            self._tools = tools
        wanted = {}
        for entry in entries:
            key = preview_key(entry)
            if key is not None:
                wanted[key] = entry
                if len(wanted) == MAX_VISIBLE_PREVIEWS:
                    break
        self._wanted = wanted
        for key, (_, cancel) in self._running.items():
            if key not in wanted:
                cancel.set()
        for key in tuple(self._results):
            if key not in wanted:
                del self._results[key]

    def invalidate(self):
        self._wanted.clear()
        self._results.clear()
        self._failed.clear()
        for _, cancel in self._running.values():
            cancel.set()

    def _remember_failure(self, key):
        self._failed[key] = None
        self._failed.move_to_end(key)
        while len(self._failed) > MAX_FAILURES:
            self._failed.popitem(last=False)

    def pump(self):
        """Collect completed work and fill free worker slots; never wait."""
        for key, (future, cancel) in tuple(self._running.items()):
            if not future.done():
                continue
            del self._running[key]
            try:
                result = future.result()
            except OperationCancelledError:
                continue
            except Exception:
                logger.debug("Library preview failed.", exc_info=True)
                result = None
            if self._closed or cancel.is_set() or key not in self._wanted:
                continue
            if result is None:
                self._remember_failure(key)
            else:
                self._results[key] = result
        if self._closed:
            return
        for key, entry in self._wanted.items():
            if len(self._running) >= self._workers:
                break
            if key in self._running or key in self._results or key in self._failed:
                continue
            cancel = Event()
            future = self._pool.submit(self._generate, entry, key, self._tools, cancel.is_set)
            self._running[key] = future, cancel

    def shutdown(self):
        """Cancel immediately and let the shell poll until cleanup is complete."""
        if not self._closed:
            self._closed = True
            self.invalidate()
            self._pool.shutdown(wait=False, cancel_futures=True)
        self.pump()
        return not self._running
