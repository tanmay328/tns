"""Take the picture of a moment from the recorded main stream.

Cameras with object detection do not need this: detection looks at the main stream, so
its picture is the one that is saved. This is for cameras that only look for motion, in
the small pictures of the sub stream. Their recordings still show a large picture. It is
recorded only some seconds later, so whoever wants it leaves a function here.
"""

from __future__ import annotations

import datetime
import heapq
import itertools
import logging
import subprocess as sp
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

import cv2
import numpy as np
from sqlalchemy import select

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files
from tns.helpers.platform import find_ffmpeg_binary
from tns.helpers.recording_files import is_sub_stream_file

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

LOGGER = logging.getLogger(__name__)

# Pieces are 5 to 10 s long and saved a moment later
FIRST_TRY_SECONDS: Final = 7.0
PAUSE_SECONDS: Final = 4.0
GIVE_UP_SECONDS: Final = 60.0
LONGEST_PIECE_SECONDS: Final = 30.0
MAX_WAITING: Final = 200
_FFMPEG_SECONDS: Final = 30


def _piece_of(
    get_session: Callable[[], Session], camera_identifier: str, moment: float
) -> tuple[str, float] | None:
    """Return the recorded piece that shows a moment, and how far into it that is."""

    def utc(timestamp: float) -> datetime.datetime:
        return datetime.datetime.fromtimestamp(timestamp, tz=datetime.timezone.utc)

    with get_session() as session:
        rows = session.execute(
            select(Files.path, Files.filename, Files.orig_ctime, Files.duration)
            .where(Files.camera_identifier == camera_identifier)
            .where(Files.category == TIER_CATEGORY_RECORDER)
            .where(Files.subcategory == TIER_SUBCATEGORY_SEGMENTS)
            .where(Files.duration.is_not(None))
            .where(Files.orig_ctime >= utc(moment - LONGEST_PIECE_SECONDS))
            .where(Files.orig_ctime <= utc(moment))
            .order_by(Files.orig_ctime.desc())
        ).all()
    for path, filename, begins, duration in rows:
        if begins.tzinfo is None:
            begins = begins.replace(tzinfo=datetime.timezone.utc)  # noqa: PLW2901
        offset = moment - begins.timestamp()
        if offset < duration and not is_sub_stream_file(filename):
            return path, offset
    return None


def _picture_at(path: str, offset: float) -> np.ndarray | None:
    """Decode one picture of a piece."""
    result = sp.run(  # noqa: S603
        [
            find_ffmpeg_binary() or "ffmpeg",
            *("-hide_banner", "-loglevel", "error"),
            *("-ss", f"{offset:.3f}", "-i", path, "-map", "0:v:0"),
            *("-frames:v", "1", "-strict", "-1", "-q:v", "2"),
            *("-c:v", "mjpeg", "-f", "image2pipe", "-"),
        ],
        capture_output=True,
        check=False,
        timeout=_FFMPEG_SECONDS,
        creationflags=getattr(sp, "CREATE_NO_WINDOW", 0)
        | getattr(sp, "BELOW_NORMAL_PRIORITY_CLASS", 0),
    )
    if not result.stdout:
        return None
    return cv2.imdecode(np.frombuffer(result.stdout, np.uint8), cv2.IMREAD_COLOR)


@dataclass(order=True)
class _Job:
    due: float
    number: int
    camera_identifier: str = field(compare=False)
    get_session: Callable[[], Session] = field(compare=False)
    moment: float = field(compare=False)
    write: Callable[[np.ndarray], None] = field(compare=False)
    otherwise: Callable[[], None] = field(compare=False)


def _try(job: _Job) -> bool:
    """Write the picture of a moment. Return False if it is not recorded yet."""
    piece = _piece_of(job.get_session, job.camera_identifier, job.moment)
    picture = _picture_at(*piece) if piece else None
    if picture is not None:
        job.write(picture)
        return True
    if time.time() - job.moment < GIVE_UP_SECONDS:
        return False
    LOGGER.info(
        "No large picture for %s: its main stream was not recorded at that moment",
        job.camera_identifier,
    )
    job.otherwise()
    return True


class _Worker:
    """Do one picture after the other, so that it never takes more than one core."""

    def __init__(self) -> None:
        self._jobs: list[_Job] = []
        self._changed = threading.Condition()
        self._numbers = itertools.count()
        self._thread: threading.Thread | None = None

    def add(self, **job: Any) -> bool:
        """Queue a job. Return False if too many are waiting."""
        with self._changed:
            if len(self._jobs) >= MAX_WAITING:
                return False
            due = job["moment"] + FIRST_TRY_SECONDS
            heapq.heappush(self._jobs, _Job(due, next(self._numbers), **job))
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="tns_hd_pictures", daemon=True
                )
                self._thread.start()
            self._changed.notify()
        return True

    def _run(self) -> None:
        while True:
            with self._changed:
                while not self._jobs or self._jobs[0].due > time.time():
                    self._changed.wait(
                        max(0.1, self._jobs[0].due - time.time())
                        if self._jobs
                        else None
                    )
                job = heapq.heappop(self._jobs)
            try:
                done = _try(job)
            except Exception:  # noqa: BLE001
                LOGGER.warning(
                    "The large picture of %s failed",
                    job.camera_identifier,
                    exc_info=True,
                )
                done = True
            if not done:
                with self._changed:
                    job.due = time.time() + PAUSE_SECONDS
                    heapq.heappush(self._jobs, job)


_WORKER = _Worker()


def picture_of_moment(
    camera: Any,
    moment: float,
    write: Callable[[np.ndarray], None],
    otherwise: Callable[[], None],
) -> None:
    """Call ``write`` with the recorded picture, or ``otherwise`` if there is none.

    Both run on the thread of this module, some seconds later.
    """
    if not _WORKER.add(
        camera_identifier=camera.identifier,
        get_session=camera.get_session,
        moment=moment,
        write=write,
        otherwise=otherwise,
    ):
        otherwise()
