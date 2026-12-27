"""Every way of deleting recordings, with a locked and an unlocked one side by side."""

from __future__ import annotations

import datetime
import logging
import os
import threading
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import numpy as np
import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import ProgrammingError

from tns.components.storage import check_tier, low_space
from tns.components.storage.jobs import (
    OrphanedDatabaseFilesCleanup,
    OrphanedEventClipsCleanup,
    OrphanedFilesCleanup,
    OrphanedRecordingsCleanup,
    OrphanedThumbnailsCleanup,
    ZeroSizeFilesCleanup,
)
from tns.components.storage.locks import (
    LockedFiles,
    active_locks,
    file_is_locked,
    is_path_locked,
    locked_size,
)
from tns.components.storage.models import (
    Files,
    Objects,
    RecordingLocks,
    Recordings,
    TripwireEvents,
)
from tns.components.storage.orphaned_cameras import (
    OrphanedCameraError,
    delete_orphaned_camera,
)
from tns.components.storage.storage_subprocess import DataItem, DataItemDeleteFile
from tns.domains.camera import recorder
from tns.helpers import utcnow

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import Session

LOGGER = logging.getLogger(__name__)
HOUR = datetime.timedelta(hours=1)
NO_AGE = datetime.timedelta(0)


class Site:
    """Recordings on disk and in the database, by the hours since they began."""

    def __init__(self, get_session: Callable[[], Session], tier: str) -> None:
        self.get_session = get_session
        self.tier = tier
        self.now = utcnow()

    def at(self, hours_ago: float) -> datetime.datetime:
        """Return a moment."""
        return self.now - hours_ago * HOUR

    def path(self, name: str, kind: str = "segments", camera: str = "gate") -> str:
        """Return where a file is."""
        return os.path.join(self.tier, kind, camera, name)

    def write(self, path: str, at: datetime.datetime, size: int = 100) -> None:
        """Write a file as if that was then."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as file:
            file.write(b"x" * size)
        os.utime(path, (at.timestamp(), at.timestamp()))

    def file(  # noqa: PLR0913
        self,
        name: str,
        hours_ago: float,
        *,
        camera: str = "gate",
        kind: str = "segments",
        category: str = "recorder",
        duration: float | None = 3600,
        size: int = 100,
        row: bool = True,
    ) -> str:
        """Add a file."""
        path = self.path(name, kind, camera)
        self.write(path, self.at(hours_ago), size)
        if row:
            with self.get_session() as session:
                session.execute(
                    insert(Files).values(
                        tier_id=0,
                        tier_path=self.tier,
                        camera_identifier=camera,
                        category=category,
                        subcategory=os.path.basename(kind),
                        path=path,
                        directory=os.path.dirname(path),
                        filename=name,
                        size=size,
                        duration=duration,
                        orig_ctime=self.at(hours_ago),
                        created_at=self.at(hours_ago),
                    )
                )
                session.commit()
        return path

    def event(self, hours_ago: float, camera: str = "gate") -> tuple[int, str, str]:
        """Add an event of a minute, whose clip is written later."""
        name = str(hours_ago)
        clip = self.file(
            f"{name}.mp4",
            hours_ago - 0.5,
            camera=camera,
            kind="event_clips",
            duration=None,
        )
        thumbnail = self.file(
            f"{name}.jpg",
            hours_ago - 0.5,
            camera=camera,
            kind="thumbnails",
            duration=None,
        )
        start = self.at(hours_ago)
        with self.get_session() as session:
            row = Recordings(
                camera_identifier=camera,
                start_time=start,
                adjusted_start_time=start,
                end_time=start + HOUR / 60,
                created_at=start,
                clip_path=clip,
                thumbnail_path=thumbnail,
            )
            session.add(row)
            session.commit()
            return row.id, clip, thumbnail

    def lock(
        self,
        hours_ago: float,
        hours: float = 0.1,
        *,
        camera: str = "gate",
        expires_in: float | None = None,
    ) -> int:
        """Lock a period."""
        with self.get_session() as session:
            row = RecordingLocks(
                camera_identifier=camera,
                camera_name=camera.title(),
                start_time=self.at(hours_ago),
                end_time=self.at(hours_ago - hours),
                reason="Police",
                locked_by="anna",
                created_at=self.now,
                expires_at=None if expires_in is None else self.at(-expires_in),
            )
            session.add(row)
            session.commit()
            return row.id

    def rows(self) -> set[str]:
        """Return the names of the files in the database."""
        with self.get_session() as session:
            return set(session.scalars(select(Files.filename)))

    def on_disk(self) -> set[str]:
        """Return the names of the files on disk."""
        return {name for _, _, names in os.walk(self.tier) for name in names}

    def worker(self) -> check_tier.Worker:
        """Return the worker that deletes files."""
        with patch.object(check_tier, "get_worker_engine"):
            worker = check_tier.Worker()
        worker._get_session = self.get_session
        return worker

    def item(self, **values: Any) -> DataItem:
        """Return a check of the tier with the recordings."""
        return DataItem(
            **{
                "cmd": "check_tier",
                "camera_identifier": "gate",
                "tier_id": 0,
                "category": "recorder",
                "subcategories": ["segments", "thumbnails", "event_clips"],
                "throttle_period": NO_AGE,
                "max_bytes": 0,
                "min_age": NO_AGE,
                "max_age": NO_AGE,
                "min_bytes": 0,
                "drain": False,
                **values,
            }
        )

    def to_delete(self, **values: Any) -> set[str]:
        """Return the names of the files that a check of the tier finds."""
        item = self.item(**values)
        self.worker().work_input(item)
        assert item.error is None
        assert item.data is not None
        return {os.path.basename(str(row["path"])) for row in item.data}

    def run_job(self, job: Any, *paths: str) -> None:
        """Run a cleanup job."""
        with patch("tns.components.storage.jobs.time.sleep"):
            job.work(
                SimpleNamespace(
                    name="job",
                    paths=[os.path.join(self.tier, path) for path in paths],
                    kill_event=threading.Event(),
                    ignored_files=[],
                    get_session=self.get_session,
                    log_progress=lambda _message: None,
                )
            )


@pytest.fixture(name="site")
def fixture_site(get_db_session: Callable[[], Session], tmp_path: Path) -> Site:
    """Return a site without recordings."""
    return Site(get_db_session, str(tmp_path / "rec"))


def test_what_a_lock_covers(site: Site) -> None:
    """Every file that it touches, of this camera only."""
    site.file("before.mp4", 5)
    site.file("begins_before.mp4", 4)
    site.file("inside.m4s", 2.9, duration=5)
    site.file("no_length.m4s", 2.8, duration=None)
    site.file("ends_after.mp4", 2.6)
    site.file("after.mp4", 1.5)
    site.file("other.mp4", 3, camera="yard")
    site.file(
        "picture.jpg", 2.9, kind="snapshots/motion_detector", category="snapshots"
    )
    site.file("frame.jpg", 2.9, kind="timelapse", category="timelapse")
    site.lock(3.1, 0.6)
    with site.get_session() as session:
        locked = set(session.scalars(select(Files.filename).where(file_is_locked())))
        assert locked == {
            "begins_before.mp4",
            "inside.m4s",
            "no_length.m4s",
            "ends_after.mp4",
            "picture.jpg",
        }
        assert locked_size(session) == (4, 400)
        assert locked_size(session, active_locks(session)[0]) == (4, 400)
        assert locked_size(session, tier_paths=["E:/other"]) == (0, 0)


def test_clip_is_locked_by_the_time_of_its_event(site: Site) -> None:
    """A clip is written later, so its own time does not say when it happened."""
    _, clip, thumbnail = site.event(5)
    _, other_clip, _ = site.event(5.5)  # Written during the locked period
    site.lock(5.01, 0.05)
    with site.get_session() as session:
        assert is_path_locked(session, clip)
        assert is_path_locked(session, thumbnail)
        assert not is_path_locked(session, other_clip)


def test_locks_run_out(site: Site) -> None:
    """After its end date a lock protects nothing."""
    path = site.file("a.mp4", 5)
    site.lock(5, expires_in=-1)
    with site.get_session() as session:
        assert not is_path_locked(session, path)
        assert not active_locks(session)
        assert path not in LockedFiles.read(session)
    site.lock(5, expires_in=1)
    with site.get_session() as session:
        assert is_path_locked(session, path)
        assert path in LockedFiles.read(session)


@pytest.mark.parametrize("events", [False, True])
def test_age_limit(site: Site, events: bool) -> None:
    """Old recordings go, but not the locked one and its event."""
    for hours in (6, 5, 4):
        site.file(f"{hours}.mp4", hours)
    old, _, _ = site.event(5.9)
    kept, _, _ = site.event(4.9)
    site.lock(4.9)
    limits = {
        "files_enabled": not events,
        "max_age": HOUR,
        "events_enabled": events,
        "events_max_bytes": 0,
        "events_min_age": NO_AGE,
        "events_max_age": HOUR,
        "events_min_bytes": 0,
    }
    # The clips move with their event, not by this list
    segments = {name for name in site.to_delete(**limits) if len(name) == 5}
    assert segments == {"6.mp4", "4.mp4"}
    item = site.item(**limits)
    recordings = site.worker().load_recordings(item)
    assert old in recordings["id"]
    assert kept not in recordings["id"]


def test_locked_video_does_not_count_for_the_size_limit(site: Site) -> None:
    """Otherwise it would push out newer recordings."""
    site.file("locked.mp4", 9, size=10_000)
    for hours in (4, 3, 2):
        site.file(f"{hours}.mp4", hours)
    site.lock(9)
    assert site.to_delete(max_bytes=1000) == set()
    assert site.to_delete(max_bytes=250) == {"4.mp4"}


def test_locked_video_still_moves_to_another_tier(site: Site) -> None:
    """A lock only forbids to delete."""
    site.file("locked.mp4", 9)
    site.lock(9)
    assert site.to_delete(max_age=HOUR, may_delete=False) == {"locked.mp4"}


def test_worker_checks_once_more(site: Site) -> None:
    """The last safety net: a lock can be added after the file was chosen."""
    locked = site.file("locked.mp4", 5)
    free = site.file("free.mp4", 3)
    forgotten = site.file("forgotten.mp4", 5, row=False)
    site.lock(5)
    for path in (locked, free, forgotten):
        # Tier checks hand over paths of numpy
        site.worker().work_input(DataItemDeleteFile("delete_file", np.str_(path)))
    assert site.on_disk() == {"locked.mp4", "forgotten.mp4"}
    assert site.rows() == {"locked.mp4"}


def test_nothing_is_deleted_when_locks_can_not_be_read(site: Site) -> None:
    """Better too much than too little."""
    path = site.file("a.mp4", 5)
    with site.get_session() as session:
        session.execute(text("ALTER TABLE recording_locks RENAME TO away"))
        session.commit()
    try:
        item = DataItemDeleteFile("delete_file", path)
        site.worker().work_input(item)
        assert item.error
        check = site.item(max_age=HOUR)
        site.worker().work_input(check)
        assert check.error
        assert check.data is None
        for delete in (
            lambda: recorder.delete_all_recordings(site.get_session),
            lambda: recorder.delete_continuous_segments(site.get_session),
            lambda: site.run_job(OrphanedFilesCleanup, "segments"),
        ):
            with pytest.raises(ProgrammingError):
                delete()
    finally:
        with site.get_session() as session:
            session.execute(text("ALTER TABLE away RENAME TO recording_locks"))
            session.commit()
    assert site.on_disk() == site.rows() == {"a.mp4"}


def test_failed_move_keeps_locked_video(site: Site) -> None:
    """A full target drive must not cost the only copy."""
    locked = site.file("locked.mp4", 5)
    free = site.file("free.mp4", 3)
    site.lock(5)
    with patch.object(check_tier.shutil, "copy", side_effect=OSError("disk full")):
        for path in (locked, free):
            with pytest.raises(OSError, match="disk full"):
                check_tier.move_file(site.get_session, path, f"{path}.new", LOGGER)
    assert site.on_disk() == site.rows() == {"locked.mp4"}


def test_low_disk_space(site: Site) -> None:
    """The oldest that is not locked goes."""
    site.file("locked.mp4", 9)
    site.file("free.mp4", 8)
    site.lock(9)
    deleted: list[str] = []
    with patch.object(
        low_space, "delete_file", lambda _storage, path: deleted.append(path)
    ):
        assert low_space.delete_oldest_continuous(site, [site.tier], 1000) == 100
    assert [os.path.basename(path) for path in deleted] == ["free.mp4"]


def test_delete_continuous(site: Site) -> None:
    """The delete button of a day."""
    site.file("locked.mp4", 5)
    site.file("free.mp4", 3)
    site.lock(5)
    result = recorder.delete_continuous_segments(site.get_session, "gate")
    assert result == {"deleted_segments": 1, "deleted_files_on_disk": 1}
    assert site.on_disk() == site.rows() == {"locked.mp4"}


def test_lock_added_while_deleting(site: Site) -> None:
    """What is locked before the files are touched stays."""
    site.file("a.mp4", 5)
    real = recorder.SEGMENT_FILE_LOCK

    class _LockFirst:
        def __enter__(self) -> None:
            site.lock(5)
            real.acquire()

        def __exit__(self, *_args: object) -> None:
            real.release()

    with patch.object(recorder, "SEGMENT_FILE_LOCK", _LockFirst()):
        result = recorder.delete_continuous_segments(site.get_session, "gate")
    assert result["deleted_segments"] == 0
    assert site.on_disk() == {"a.mp4"}


def _add_detections(site: Site, hours_ago: float) -> None:
    box = dict.fromkeys(("confidence", "width", "height", "x1", "y1", "x2", "y2"), 0.5)
    with site.get_session() as session:
        session.add(
            Objects(
                camera_identifier="gate",
                label=str(hours_ago),
                created_at=site.at(hours_ago),
                **box,
            )
        )
        session.add(
            TripwireEvents(
                camera_identifier="gate",
                direction="in",
                label=str(hours_ago),
                crossed_at=site.at(hours_ago),
            )
        )
        session.commit()


def test_delete_all(site: Site) -> None:
    """Delete All keeps the locked video, its event, pictures and detections."""
    snapshots = {"kind": "snapshots/object_detector", "category": "snapshots"}
    for hours in (5, 3):
        site.file(f"{hours}.mp4", hours)
        site.event(hours - 0.1)
        site.file(f"s{hours}.jpg", hours - 0.1, duration=None, **snapshots)
        _add_detections(site, hours - 0.1)
    site.lock(4.95)
    recorder.delete_all_recordings(site.get_session)
    expected = {"5.mp4", "4.9.mp4", "4.9.jpg", "s5.jpg"}
    assert site.on_disk() == site.rows() == expected
    with site.get_session() as session:
        assert len(session.scalars(select(Recordings.id)).all()) == 1
        assert session.scalars(select(Objects.label)).all() == ["4.9"]
        assert session.scalars(select(TripwireEvents.label)).all() == ["4.9"]


def test_delete_events_and_snapshots(site: Site) -> None:
    """The buttons for the events of a camera, and for the pictures."""
    kept, _, _ = site.event(5)
    site.event(3)
    snapshots = {"kind": "snapshots/trespass", "category": "snapshots"}
    site.file("locked.jpg", 5, **snapshots)
    site.file("free.jpg", 3, **snapshots)
    site.lock(5)
    recorder.delete_camera_snapshots(site.get_session, "gate")
    recorder.delete_recordings(site.get_session, "gate", datetime.timedelta(0))
    with site.get_session() as session:
        assert session.scalars(select(Recordings.id)).all() == [kept]
    assert "locked.jpg" in site.on_disk()
    assert "free.jpg" not in site.on_disk()


def test_wiping_folders(site: Site) -> None:
    """The sweep after Delete All goes over the files, also those without a row."""
    site.file("5.mp4", 5)
    site.file("forgotten.mp4", 4.9, row=False)
    site.file("free.mp4", 9, row=False)
    site.file("other.mp4", 4.9, camera="yard", row=False)
    site.lock(4.95)
    with site.get_session() as session:
        locked = LockedFiles.read(session)
    for name in ("gate", "yard"):
        camera = SimpleNamespace(
            identifier=name, segments_folder=os.path.join(site.tier, "segments", name)
        )
        recorder.wipe_camera_media_directories(
            camera,  # type: ignore[arg-type]
            include_live_writer_dirs=False,
            keep=locked,
        )
    assert site.on_disk() == {"5.mp4", "forgotten.mp4"}


def test_cleanup_jobs(site: Site) -> None:
    """The jobs that run by themselves."""
    # No longer in the database
    for kind in ("segments", "event_clips", "thumbnails"):
        site.file(f"locked_{kind}", 4.9, kind=kind, row=False)
        site.file(f"free_{kind}", 9, kind=kind, row=False)
    site.lock(4.95)
    site.run_job(OrphanedFilesCleanup, "segments")
    site.run_job(OrphanedEventClipsCleanup, "event_clips")
    site.run_job(OrphanedThumbnailsCleanup, "thumbnails")
    assert site.on_disk() == {
        "locked_segments",
        "locked_event_clips",
        "locked_thumbnails",
    }


def test_cleanup_of_rows(site: Site) -> None:
    """A drive that is not there for a moment must not cost the rows."""
    for hours in (5, 3):
        os.remove(site.file(f"{hours}.mp4", hours, size=0))
    kept, _, _ = site.event(4.9)
    site.event(8)
    site.lock(4.95)
    for job in (
        ZeroSizeFilesCleanup,
        OrphanedDatabaseFilesCleanup,
        OrphanedRecordingsCleanup,
    ):
        site.run_job(job)
    assert "5.mp4" in site.rows()
    assert "3.mp4" not in site.rows()
    with site.get_session() as session:
        assert session.scalars(select(Recordings.id)).all() == [kept]


def test_removed_camera(site: Site) -> None:
    """The data of a removed camera is deleted as a whole, so not at all."""
    path = site.file("a.mp4", 5)
    lock = site.lock(5)
    storage = MagicMock()
    storage.get_session = site.get_session
    with (
        patch(
            "tns.components.storage.orphaned_cameras._assert_setup_complete",
        ),
        patch(
            "tns.components.storage.orphaned_cameras._configured_identifiers",
            return_value=set(),
        ),
        patch(
            "tns.components.storage.orphaned_cameras.get_configured_tier_paths",
            return_value={site.tier},
        ),
    ):
        with pytest.raises(OrphanedCameraError, match=r"Gate are locked by anna: Pol"):
            delete_orphaned_camera(MagicMock(), storage, "gate")
        assert os.path.exists(path)
        with site.get_session() as session:
            session.delete(session.get(RecordingLocks, lock))
            session.commit()
        delete_orphaned_camera(MagicMock(), storage, "gate")
        assert not os.path.exists(path)


def test_nothing_locked(site: Site) -> None:
    """Without locks everything can go."""
    path = site.file("a.mp4", 5)
    with site.get_session() as session:
        assert path not in LockedFiles.read(session)
        assert not is_path_locked(session, path)
        assert locked_size(session) == (0, 0)
