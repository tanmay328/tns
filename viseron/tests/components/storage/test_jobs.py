"""Tests for tns.components.storage.jobs."""

from __future__ import annotations

import logging
import os
import pickle
import tempfile
import time
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from apscheduler.triggers.cron import CronTrigger

from tns.components.storage.check_tier import delete_file
from tns.components.storage.jobs import (
    CleanupJobConfig,
    CleanupManager,
    EmptyFoldersCleanup,
    OrphanedDatabaseFilesCleanup,
    OrphanedEventClipsCleanup,
    OrphanedFilesCleanup,
    OrphanedThumbnailsCleanup,
)
from tns.exceptions import DomainNotRegisteredError
from tns.tns_types import SnapshotDomain

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from sqlalchemy.orm import Session

    from tns.components.storage.jobs import BaseCleanupJob

ALL_PATHS = [
    "/clips",
    "/segments",
    "/thumbnails",
    "/timelapse",
    *[f"/snapshots/{domain.value}" for domain in SnapshotDomain],
]


def _storage() -> MagicMock:
    """Return a storage that resolves one path per kind of file."""
    storage = MagicMock()
    storage.ignored_files = ["init.mp4"]
    storage.get_event_clips_path.return_value = ["/clips"]
    storage.get_segments_path.return_value = ["/segments"]
    storage.get_thumbnails_path.return_value = ["/thumbnails"]
    storage.get_timelapse_path.return_value = ["/timelapse"]
    storage.get_snapshots_path.side_effect = lambda _camera, domain, **_kwargs: [
        f"/snapshots/{domain.value}"
    ]
    return storage


def _vis() -> MagicMock:
    """Return a TNS instance with a single camera."""
    vis = MagicMock()
    vis.get_registered_identifiers.return_value = {"camera": MagicMock()}
    return vis


@pytest.fixture(name="storage_dir")
def fixture_storage_dir() -> Iterator[str]:
    """Return a temporary storage directory."""
    with tempfile.TemporaryDirectory() as storage_dir:
        yield storage_dir


def test_config_is_picklable() -> None:
    """The config crosses a forkserver boundary, so it must pickle."""
    config = CleanupJobConfig(
        name="cleanup_test",
        paths=["/clips"],
        ignored_files=frozenset({"init.mp4"}),
        sensitive_strings=("hunter2",),
        log_level=logging.INFO,
    )
    assert pickle.loads(pickle.dumps(config)) == config  # noqa: S301


@pytest.mark.parametrize(
    ("job_class", "expected_paths"),
    [
        pytest.param(OrphanedFilesCleanup, ALL_PATHS, id="orphaned_files"),
        pytest.param(EmptyFoldersCleanup, ALL_PATHS, id="empty_folders"),
        pytest.param(
            OrphanedThumbnailsCleanup, ["/thumbnails"], id="orphaned_thumbnails"
        ),
        pytest.param(OrphanedEventClipsCleanup, ["/clips"], id="orphaned_clips"),
        pytest.param(OrphanedDatabaseFilesCleanup, [], id="orphaned_db_files"),
    ],
)
def test_paths_are_resolved_in_the_parent(
    job_class: type[BaseCleanupJob], expected_paths: list[str]
) -> None:
    """The child can't reach the cameras, so the parent resolves their paths."""
    job = job_class(_vis(), _storage(), CronTrigger(hour=0))
    assert job._get_paths() == expected_paths


def test_no_paths_without_cameras() -> None:
    """Jobs must not fail before any camera has been registered."""
    vis = MagicMock()
    vis.get_registered_identifiers.side_effect = DomainNotRegisteredError("camera")
    job = OrphanedFilesCleanup(vis, _storage(), CronTrigger(hour=0))
    assert job._get_paths() == []


def test_run_executes_the_job_in_a_child_process(storage_dir: str) -> None:
    """The empty folders job needs no database, so the whole round trip can run."""
    empty_folder = os.path.join(storage_dir, "empty")
    os.makedirs(empty_folder)
    kept_folder = os.path.join(storage_dir, "kept")
    os.makedirs(kept_folder)
    with open(os.path.join(kept_folder, "file"), "w", encoding="utf-8") as file:
        file.write("content")
    storage = _storage()
    storage.get_event_clips_path.return_value = [storage_dir]
    storage.get_segments_path.return_value = []
    storage.get_thumbnails_path.return_value = []
    storage.get_timelapse_path.return_value = None
    storage.get_snapshots_path.side_effect = None
    storage.get_snapshots_path.return_value = []
    job = EmptyFoldersCleanup(_vis(), storage, CronTrigger(hour=0))

    job.run()

    assert not os.path.exists(empty_folder)
    assert os.path.exists(kept_folder)
    assert job.running is False


def test_new_files_are_left_alone(
    storage_dir: str, get_db_session: Callable[[], Session]
) -> None:
    """The row of a new piece is written a moment after the piece."""
    old, new = (os.path.join(storage_dir, name) for name in ("old.mp4", "new.mp4"))
    for path in (old, new):
        with open(path, "wb") as file:
            file.write(b"video")
    long_ago = time.time() - 7200
    os.utime(old, (long_ago, long_ago))
    runner = MagicMock(paths=[storage_dir], ignored_files=frozenset())
    runner.kill_event.is_set.return_value = False
    runner.get_session = get_db_session
    OrphanedFilesCleanup.work(runner)
    assert os.listdir(storage_dir) == ["new.mp4"]


def test_clean_up_also_runs_after_a_start() -> None:
    """A PC that is off at midnight would never clean up."""
    vis = _vis()
    manager = CleanupManager(vis, _storage())
    manager.start()
    calls = vis.background_scheduler.add_job.call_args_list
    after_start = [call for call in calls if call.args[0] == manager.run_all]
    assert len(after_start) == 1
    assert after_start[0].args[1] == "date"

    manager.jobs = [MagicMock(), MagicMock()]
    for job in manager.jobs:
        job.kill_event.is_set.return_value = False
    manager.jobs[1].kill_event.is_set.return_value = True
    manager.run_all()
    assert [job.run.called for job in manager.jobs] == [True, False]


@pytest.mark.parametrize("busy", [1, 99])
def test_a_file_in_use_is_tried_again(
    monkeypatch: pytest.MonkeyPatch,
    get_db_session: Callable[[], Session],
    storage_dir: str,
    busy: int,
) -> None:
    """Windows does not delete a file that is read, which must not stop the worker."""
    path = os.path.join(storage_dir, "piece.mp4")
    with open(path, "wb") as file:
        file.write(b"video")
    remove, tries = os.remove, []

    def in_use(victim: str) -> None:
        tries.append(victim)
        if len(tries) <= busy:
            raise PermissionError(32, "used by another process")
        remove(victim)

    module = "tns.components.storage.check_tier"
    monkeypatch.setattr(f"{module}.os.remove", in_use)
    monkeypatch.setattr(f"{module}.DELETE_PAUSE_SECONDS", 0)
    delete_file(get_db_session, path, logging.getLogger())
    monkeypatch.undo()
    assert os.path.exists(path) is (busy > 1)
    assert len(tries) == min(busy + 1, 3)
