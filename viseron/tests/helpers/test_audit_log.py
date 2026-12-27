"""Tests for remembering who did what, with the real database."""

from __future__ import annotations

import datetime
import logging
import time
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select

from tns.components.storage.models import AuditLogEntries
from tns.helpers import audit_log, utcnow
from tns.helpers.audit_log import (
    MAX_WAITING,
    WATCHED_AGAIN_SECONDS,
    AuditEntry,
    AuditLog,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from sqlalchemy.orm import Session


def _entry(description: str = "Deleted recordings", **values: Any) -> AuditEntry:
    return AuditEntry("delete", description, "anna", **values)


def _rows(get_session: Callable[[], Session]) -> list[AuditLogEntries]:
    with get_session() as session:
        stmt = select(AuditLogEntries).order_by(AuditLogEntries.id)
        return list(session.scalars(stmt))


class _Database:
    """The real one, which can be switched off."""

    def __init__(self, get_session: Callable[[], Session]) -> None:
        self.get_session = get_session
        self.works = True

    def __call__(self) -> Session:
        if not self.works:
            raise ConnectionError("the database is gone")
        return self.get_session()


@pytest.fixture
def database(get_db_session: Callable[[], Session]) -> _Database:
    """A database that can be switched off."""
    return _Database(get_db_session)


@pytest.fixture
def log(database: _Database, monkeypatch: pytest.MonkeyPatch) -> Iterator[AuditLog]:
    """A log that does not wait long."""
    monkeypatch.setattr(audit_log, "_RETRY_SECONDS", 0.05)
    monkeypatch.setattr(audit_log, "_STOP_SECONDS", 5.0)
    result = AuditLog(database, lambda: 365)
    yield result
    result.stop()


def test_entries_are_saved_in_order(log: AuditLog, database: _Database) -> None:
    """With everything that is known, and as text."""
    log.start()
    for number in range(300):
        log.record(
            _entry(f"number {number}", cameras={"gate": "Gate"}, address="192.0.2.7")
        )
    log.stop()
    rows = _rows(database.get_session)
    assert [row.description for row in rows] == [f"number {n}" for n in range(300)]
    assert rows[0].cameras == {"gate": "Gate"}
    assert rows[0].address == "192.0.2.7"
    assert utcnow() - rows[0].created_at < datetime.timedelta(minutes=1)


def test_nothing_waits_for_a_database_that_is_gone(
    log: AuditLog, database: _Database
) -> None:
    """The entries are saved as soon as it is back."""
    database.works = False
    log.start()
    started = time.monotonic()
    for _ in range(50):
        log.record(_entry())
    assert time.monotonic() - started < 0.5
    time.sleep(0.3)
    database.works = True
    log.stop()
    assert len(_rows(database.get_session)) == 50


def test_what_can_not_be_saved_goes_to_the_log_file(
    log: AuditLog, database: _Database, caplog: pytest.LogCaptureFixture
) -> None:
    """Also when so much waits that there is no room for more."""
    database.works = False
    for _ in range(MAX_WAITING + 2):
        log.record(_entry("waits"))
    assert caplog.text.count("Not saved in the activity log") == 2
    caplog.clear()
    log.start()
    log.stop()
    messages = [r.message for r in caplog.records if r.levelno == logging.WARNING]
    assert sum("anna" in message for message in messages) == MAX_WAITING


@pytest.mark.parametrize(("keep_days", "left"), [(365, 2), (90, 1), (0, 3)])
def test_old_entries_are_removed(
    database: _Database, keep_days: int, left: int
) -> None:
    """By age only, and never when they are kept forever."""
    log = AuditLog(database, lambda: keep_days)
    for days in (400, 200, 1):
        at = utcnow() - datetime.timedelta(days=days)
        with database.get_session() as session:
            session.add(AuditLogEntries(**_entry(created_at=at).as_row()))
            session.commit()
    log._forget_old()
    assert len(_rows(database.get_session)) == left


def test_watching_is_one_entry_for_a_while(database: _Database) -> None:
    """Per person and camera."""
    now = [0.0]
    log = AuditLog(database, lambda: 0, clock=lambda: now[0])

    def watch(user: str, camera: str) -> int:
        before = log._waiting.qsize()
        log.record_watching(
            AuditEntry("watch", "Watched", user, cameras={camera: camera})
        )
        return log._waiting.qsize() - before

    assert watch("anna", "gate") == 1
    assert watch("anna", "gate") == 0
    assert watch("anna", "yard") == 1
    assert watch("ben", "gate") == 1
    now[0] = WATCHED_AGAIN_SECONDS
    assert watch("anna", "gate") == 1
