"""Remember who did what. Entries are only ever added, and removed by age.

Writing happens in a thread of its own. A slow or missing database must never delay or
break what somebody does, so what can not be saved for long goes to the log file.
"""

from __future__ import annotations

import datetime
import logging
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from sqlalchemy import delete, insert

from tns.components.storage.models import AuditLogEntries
from tns.helpers import utcnow

if TYPE_CHECKING:
    from collections.abc import Callable

    from sqlalchemy.orm import Session

    from tns import TNS

LOGGER = logging.getLogger(__name__)

DATA_AUDIT_LOG: Final = "audit_log"
RESULT_OK: Final = "ok"
RESULT_REFUSED: Final = "refused"
RESULT_FAILED: Final = "failed"
# Watching for an hour asks for hundreds of files
WATCHED_AGAIN_SECONDS: Final = 600.0
MAX_WAITING: Final = 5000
_BATCH: Final = 200
_RETRY_SECONDS: Final = 5.0
_STOP_SECONDS: Final = 5.0
_FORGET_EVERY_SECONDS: Final = 24 * 3600.0
_MAX_TEXT: Final = 500


@dataclass(frozen=True)
class AuditEntry:
    """One thing that somebody did. Only holds names, never what was sent."""

    action: str
    description: str
    user_name: str | None = None
    user_role: str | None = None
    address: str | None = None
    # What a proxy says. Anybody can claim that, so it is not the address
    forwarded_for: str | None = None
    target: str = ""
    cameras: dict[str, str] = field(default_factory=dict)
    result: str = RESULT_OK
    created_at: datetime.datetime = field(default_factory=utcnow)

    def as_row(self) -> dict[str, Any]:
        """Return the values of the database row."""
        row = dict(self.__dict__)
        for name in ("user_name", "address", "forwarded_for", "target"):
            if row[name] is not None:
                row[name] = str(row[name])[:_MAX_TEXT]
        return row


class AuditLog:
    """Take entries from any thread, and save them one after the other."""

    def __init__(
        self,
        get_session: Callable[[], Session],
        keep_days: Callable[[], int],
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._get_session = get_session
        self._keep_days = keep_days
        self._clock = clock
        self._waiting: queue.Queue[AuditEntry | None] = queue.Queue(MAX_WAITING)
        self._watched: dict[tuple[str, str], float] = {}
        self._watched_lock = threading.Lock()
        self._stopping = threading.Event()
        self._forgot_at: float | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Begin to save entries."""
        self._thread = threading.Thread(target=self._run, name="tns.audit", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Save what is left, for a few seconds at most."""
        self._stopping.set()
        try:
            self._waiting.put_nowait(None)
        except queue.Full:
            pass
        if self._thread is not None:
            self._thread.join(_STOP_SECONDS)

    def record(self, entry: AuditEntry) -> None:
        """Remember an entry. Returns at once and never raises."""
        try:
            self._waiting.put_nowait(entry)
        except queue.Full:
            _write_to_log_file([entry])

    def record_watching(self, entry: AuditEntry) -> None:
        """Remember that somebody watches a camera, but not again every second."""
        now = self._clock()
        person = entry.user_name or entry.address or ""
        with self._watched_lock:
            self._watched = {
                key: at
                for key, at in self._watched.items()
                if now - at < WATCHED_AGAIN_SECONDS
            }
            new = [
                identifier
                for identifier in entry.cameras
                if (person, identifier) not in self._watched
            ]
            self._watched.update(dict.fromkeys(((person, name) for name in new), now))
        if new:
            self.record(entry)

    def _run(self) -> None:
        batch: list[AuditEntry] = []
        while True:
            self._forget_old()
            if not batch:
                try:
                    entry = self._waiting.get(timeout=60)
                except queue.Empty:
                    continue
                if entry is not None:
                    batch.append(entry)
            while len(batch) < _BATCH:
                try:
                    entry = self._waiting.get_nowait()
                except queue.Empty:
                    break
                if entry is not None:
                    batch.append(entry)
            if batch and self._save(batch):
                batch = []
            if self._stopping.is_set() and (batch or self._waiting.empty()):
                self._give_up(batch)
                return
            if batch:
                self._stopping.wait(_RETRY_SECONDS)

    def _give_up(self, batch: list[AuditEntry]) -> None:
        while True:
            try:
                entry = self._waiting.get_nowait()
            except queue.Empty:
                break
            if entry is not None:
                batch.append(entry)
        _write_to_log_file(batch)

    def _save(self, batch: list[AuditEntry]) -> bool:
        try:
            with self._get_session() as session:
                session.execute(insert(AuditLogEntries), [e.as_row() for e in batch])
                session.commit()
        except Exception as error:  # pylint: disable=broad-except
            LOGGER.warning("Could not save who did what yet: %s", type(error).__name__)
            LOGGER.debug("Saving %d entries failed", len(batch), exc_info=True)
            return False
        return True

    def _forget_old(self) -> None:
        now = self._clock()
        if self._forgot_at is not None and now - self._forgot_at < (
            _FORGET_EVERY_SECONDS
        ):
            return
        self._forgot_at = now
        try:
            days = self._keep_days()
            if days <= 0:
                return
            oldest = utcnow() - datetime.timedelta(days=days)
            with self._get_session() as session:
                session.execute(
                    delete(AuditLogEntries).where(AuditLogEntries.created_at < oldest)
                )
                session.commit()
        except Exception:  # pylint: disable=broad-except
            LOGGER.debug("Could not remove old entries", exc_info=True)

    def forget_soon(self) -> None:
        """Look for old entries again, because the setting has changed."""
        self._forgot_at = None


def _write_to_log_file(entries: list[AuditEntry]) -> None:
    for entry in entries:
        LOGGER.warning(
            "Not saved in the activity log: %s | %s (%s) | %s %s %s | %s",
            entry.created_at.isoformat(timespec="seconds"),
            entry.user_name,
            entry.address,
            entry.description,
            entry.target,
            ", ".join(entry.cameras.values()),
            entry.result,
        )


def get_audit_log(vis: TNS) -> AuditLog | None:
    """Return the log, None while there is no place to store it."""
    log = vis.data.get(DATA_AUDIT_LOG)
    return log if isinstance(log, AuditLog) else None


def start_audit_log(vis: TNS) -> AuditLog | None:
    """Start to remember who did what, when there is a place to store it."""
    if vis.storage is None:
        return None
    # Imports components, and those import this
    # pylint: disable-next=import-outside-toplevel
    from tns.helpers.recording_config import get_audit_settings  # noqa: PLC0415

    log = AuditLog(
        vis.storage.get_session, lambda: int(get_audit_settings(vis)["keep_days"])
    )
    vis.data[DATA_AUDIT_LOG] = log
    log.start()
    return log
