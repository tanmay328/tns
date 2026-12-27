"""Small in-memory runner for work that takes minutes per item.

An HTTP request starts a job and returns at once; the browser then polls it. One
job runs at a time, because its items write to devices and to the same config.
"""

from __future__ import annotations

import logging
import queue
import threading
import uuid
from collections import OrderedDict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

LOGGER = logging.getLogger(__name__)

_WORKERS = 4
_KEPT_JOBS = 20


class JobBusyError(Exception):
    """Another job is still running."""


class ItemError(Exception):
    """An item failed; the text is safe to show to the operator."""


class NeedsAttentionError(ItemError):
    """The item needs a person; not a failure of the work itself."""


class ItemJobs:
    """Runs one worker function over a list of items on background threads."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: OrderedDict[str, dict[str, Any]] = OrderedDict()

    def start(
        self,
        kind: str,
        items: list[dict[str, Any]],
        work: Callable[[dict[str, Any]], str],
    ) -> str:
        """Start a job and return its id.

        ``items`` become the public state, so they must not hold secrets. ``work``
        returns the success text; any exception marks only its own item. Only
        :class:`ItemError` text is shown, since others can quote a password.

        Raises:
            JobBusyError: When a job is already running.
        """
        job_id = uuid.uuid4().hex
        job: dict[str, Any] = {
            "id": job_id,
            "kind": kind,
            "done": False,
            "items": [{**item, "status": "pending", "message": ""} for item in items],
        }
        with self._lock:
            if any(not other["done"] for other in self._jobs.values()):
                raise JobBusyError
            self._jobs[job_id] = job
            while len(self._jobs) > _KEPT_JOBS:
                self._jobs.popitem(last=False)
        # Daemon threads: a camera that never answers must not hold up shutdown.
        threading.Thread(
            target=self._run, args=(job, work), name=f"job_{kind}", daemon=True
        ).start()
        return job_id

    def get(self, job_id: str) -> dict[str, Any] | None:
        """Return a copy of a job's state."""
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None:
                return None
            return {**job, "items": [dict(item) for item in job["items"]]}

    def _update(self, item: dict[str, Any], status: str, message: str = "") -> None:
        with self._lock:
            item["status"] = status
            item["message"] = message

    def _run_items(
        self, pending: queue.SimpleQueue, work: Callable[[dict[str, Any]], str]
    ) -> None:
        while True:
            try:
                item = pending.get_nowait()
            except queue.Empty:
                return
            self._update(item, "running")
            try:
                self._update(item, "ok", work(item))
            except NeedsAttentionError as err:
                self._update(item, "attention", str(err))
            except ItemError as err:
                self._update(item, "failed", str(err))
            except Exception as err:  # noqa: BLE001 - items are independent
                LOGGER.warning("Job item failed: %s", type(err).__name__)
                self._update(item, "failed", "Unexpected error; see the TNS log")

    def _run(self, job: dict[str, Any], work: Callable[[dict[str, Any]], str]) -> None:
        pending: queue.SimpleQueue = queue.SimpleQueue()
        for item in job["items"]:
            pending.put(item)
        threads = [
            threading.Thread(
                target=self._run_items,
                args=(pending, work),
                name=f"job_{job['kind']}_{index}",
                daemon=True,
            )
            for index in range(min(_WORKERS, len(job["items"])))
        ]
        try:
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        finally:
            with self._lock:
                job["done"] = True
