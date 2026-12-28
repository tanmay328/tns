"""Replace a picture of the sub stream with the same moment of the main stream.

Detection looks at the sub stream, so every picture it saves is small. The main stream
of that moment is in the recording, but only some seconds later. So whoever saves a
picture saves the small one at once, as proof that does not depend on anything, and
hands it to ``save_in_hd_later``. This is the only place where that is done.

Main and sub stream do not run in step, and a person can cross a line in a fraction of a
second. So the picture is not chosen by its time, but by what it shows: it has to look
like the small one, above all where the person is. Otherwise the small one stays.
"""

from __future__ import annotations

import datetime
import heapq
import itertools
import logging
import math
import os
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
from tns.helpers.platform import find_ffmpeg_binary, set_file_time
from tns.helpers.recording_files import is_sub_stream_file

if TYPE_CHECKING:
    from collections.abc import Sequence

    from sqlalchemy.orm import Session

LOGGER = logging.getLogger(__name__)

BBox = tuple[float, float, float, float]

# How far the two streams of a camera may be apart
SEARCH_SECONDS: Final = 1.5
# Pieces are 5 to 10 s long and saved a moment later
FIRST_TRY_SECONDS: Final = 8.0
PAUSE_SECONDS: Final = 6.0
GIVE_UP_SECONDS: Final = 120.0
LONGEST_PIECE_SECONDS: Final = 30.0
MAX_WAITING: Final = 200

# Pictures are compared in this size, without color and brightness
_COMPARED: Final = (192, 144)
# 0 is the same picture. Measured on two real cameras: 0.03 to 0.12 around a person at
# the right moment, up to 0.19 for a whole picture. 9 s off it was 0.17 for somebody who
# sits still, and 0.5 to 1.1 for others.
MAX_DIFFERENCE: Final = 0.3
# Without a box nothing can be in the wrong place, only up to SEARCH_SECONDS apart. A
# very small sub stream (352x288) had 0.31.
MAX_DIFFERENCE_WITHOUT_BOX: Final = 0.5
_FFMPEG_SECONDS: Final = 30


def _comparable(frame: np.ndarray) -> np.ndarray:
    gray = frame if frame.ndim == 2 else cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)  # noqa: PLR2004
    small = cv2.resize(gray, _COMPARED, interpolation=cv2.INTER_AREA)
    return cv2.GaussianBlur(small, (3, 3), 0).astype(np.float32)


def _difference(one: np.ndarray, other: np.ndarray) -> float:
    """Return 0 for the same picture, about 1.4 for nothing in common."""
    one, other = (
        (part - part.mean()) / max(float(part.std()), 4.0) for part in (one, other)
    )
    return float(np.sqrt(np.mean((one - other) ** 2)))


def _box(bbox: BBox | None) -> tuple[slice, slice]:
    """Return the part of a compared picture where it matters, with some room."""
    width, height = _COMPARED
    if bbox is None:
        return slice(0, height), slice(0, width)
    left, top, right, bottom = bbox
    room_x, room_y = 0.15 * (right - left), 0.1 * (bottom - top)
    x_from = max(0, int((left - room_x) * width))
    y_from = max(0, int((top - room_y) * height))
    return (
        slice(y_from, max(y_from + 8, int((bottom + room_y) * height))),
        slice(x_from, max(x_from + 8, int((right + room_x) * width))),
    )


@dataclass(frozen=True)
class _Piece:
    path: str
    starts: float
    ends: float


def _pieces(
    get_session: Callable[[], Session], camera_identifier: str, moment: float
) -> list[_Piece]:
    """Return the recorded main stream around a moment."""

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
            .where(Files.orig_ctime <= utc(moment + SEARCH_SECONDS))
            .order_by(Files.orig_ctime)
        ).all()
    found = []
    for path, filename, begins, duration in rows:
        if begins.tzinfo is None:
            begins = begins.replace(tzinfo=datetime.timezone.utc)  # noqa: PLW2901
        starts = begins.timestamp()
        piece = _Piece(path, starts, starts + duration)
        if (
            not is_sub_stream_file(filename)
            and piece.ends > moment - SEARCH_SECONDS
            and piece.starts < moment + SEARCH_SECONDS
        ):
            found.append(piece)
    return found


def _ffmpeg(piece: _Piece, moment: float, output: Sequence[str]) -> bytes:
    """Decode the part of a piece that is close to the moment."""
    begin = max(0.0, moment - SEARCH_SECONDS - piece.starts)
    length = moment + SEARCH_SECONDS - piece.starts - begin
    result = sp.run(  # noqa: S603
        [
            find_ffmpeg_binary() or "ffmpeg",
            *("-hide_banner", "-loglevel", "error"),
            *("-ss", f"{begin:.3f}", "-i", piece.path, "-t", f"{length:.3f}"),
            *("-map", "0:v:0", "-fps_mode", "passthrough"),
            *output,
            "-",
        ],
        capture_output=True,
        check=False,
        timeout=_FFMPEG_SECONDS,
        creationflags=getattr(sp, "CREATE_NO_WINDOW", 0)
        | getattr(sp, "BELOW_NORMAL_PRIORITY_CLASS", 0),
    )
    return result.stdout


def find_hd_picture(
    pieces: Sequence[_Piece], moment: float, small: np.ndarray, bbox: BBox | None
) -> tuple[np.ndarray | None, float]:
    """Return the recorded picture that shows the same, and how much it differs."""
    width, height = _COMPARED
    area = _box(bbox)
    best: tuple[float, _Piece, int] | None = None
    for piece in pieces:
        raw = _ffmpeg(
            piece,
            moment,
            ("-vf", f"scale={width}:{height}:flags=area,format=gray", "-f", "rawvideo"),
        )
        count = len(raw) // (width * height)
        pictures = np.frombuffer(raw, np.uint8, count * width * height)
        for index, picture in enumerate(pictures.reshape(count, height, width)):
            shown = _comparable(picture)
            difference = _difference(shown[area], small[area])
            if bbox is not None:
                # The room around the person tells moments apart that look alike there
                difference = 0.8 * difference + 0.2 * _difference(shown, small)
            if best is None or difference < best[0]:
                best = difference, piece, index
    if best is None:
        return None, float("inf")
    difference, piece, index = best
    if difference > (MAX_DIFFERENCE if bbox else MAX_DIFFERENCE_WITHOUT_BOX):
        return None, difference
    data = _ffmpeg(
        piece,
        moment,
        (
            *("-vf", f"select=eq(n\\,{index})", "-frames:v", "1"),
            *("-strict", "-1", "-c:v", "png", "-f", "image2pipe"),
        ),
    )
    picture = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    return picture, difference


@dataclass(order=True)
class _Job:
    due: float
    number: int
    camera_identifier: str = field(compare=False)
    get_session: Callable[[], Session] = field(compare=False)
    moment: float = field(compare=False)
    small: np.ndarray = field(compare=False)
    width: int = field(compare=False)
    # Several pictures can show the same moment: a proof, a thumbnail, a cut-out
    writers: list[tuple[BBox | None, Callable[[np.ndarray], None]]] = field(
        compare=False
    )


class _Worker:
    """Do one picture after the other, so that it never takes more than one core."""

    def __init__(self) -> None:
        self._jobs: list[_Job] = []
        self._changed = threading.Condition()
        self._numbers = itertools.count()
        self._thread: threading.Thread | None = None

    def add(self, job: _Job) -> bool:
        """Queue a job, together with one for the same moment."""
        with self._changed:
            for waiting in self._jobs:
                if (
                    waiting.camera_identifier == job.camera_identifier
                    and waiting.moment == job.moment
                ):
                    waiting.writers.extend(job.writers)
                    return True
            if len(self._jobs) >= MAX_WAITING:
                return False
            heapq.heappush(self._jobs, job)
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(
                    target=self._run, name="tns_hd_pictures", daemon=True
                )
                self._thread.start()
            self._changed.notify()
        return True

    def next_number(self) -> int:
        """Return a number that keeps the order of jobs that are due together."""
        return next(self._numbers)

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
                again = not try_job(job)
            except Exception:  # noqa: BLE001
                LOGGER.warning(
                    "The HD picture of %s failed, the small one stays",
                    job.camera_identifier,
                    exc_info=True,
                )
                continue
            if again:
                with self._changed:
                    job.due = time.time() + PAUSE_SECONDS
                    heapq.heappush(self._jobs, job)


def try_job(job: _Job) -> bool:
    """Write the HD pictures of a moment. Return False if it is too early."""
    age = time.time() - job.moment
    pieces = _pieces(job.get_session, job.camera_identifier, job.moment)
    complete = bool(pieces) and pieces[-1].ends >= job.moment + SEARCH_SECONDS
    if not complete and age < GIVE_UP_SECONDS:
        return False
    if not pieces:
        LOGGER.info(
            "No HD picture for %s: its main stream was not recorded at that moment",
            job.camera_identifier,
        )
        return True
    found: dict[BBox | None, np.ndarray | None] = {}
    for bbox, write in job.writers:
        if bbox not in found:
            picture, difference = find_hd_picture(pieces, job.moment, job.small, bbox)
            if picture is None:
                LOGGER.info(
                    "No HD picture for %s: nothing recorded looks like the small one "
                    "(difference %.2f)",
                    job.camera_identifier,
                    difference,
                )
            elif picture.shape[1] <= job.width:
                picture = None
            found[bbox] = picture
        if (picture := found[bbox]) is not None:
            write(picture.copy())
    return True


_WORKER = _Worker()


def replace_picture(path: str, frame: np.ndarray, logger: logging.Logger) -> None:
    """Put a better picture in the place of one, unless somebody deleted it."""
    from tns.domains.camera.recorder import _write_jpeg_atomic  # noqa: PLC0415

    try:
        saved_at = os.path.getmtime(path)
    except OSError:
        return
    if _write_jpeg_atomic(path, frame, logger):
        # Lists are sorted by it
        set_file_time(path, saved_at)


def save_in_hd_later(
    camera: Any,
    shared_frame: Any,
    write: Callable[[np.ndarray], None],
    *,
    bbox: BBox | None = None,
) -> None:
    """Call ``write`` with the HD picture of a frame, as soon as it is recorded.

    ``bbox`` (relative) is the part that has to match. ``write`` draws and saves, on the
    thread of this module. Nothing happens if there is no better picture.
    """
    moment = getattr(shared_frame, "capture_time", None)
    if not isinstance(moment, float) or not math.isfinite(moment):
        return
    try:
        frame = camera.shared_frames.get_decoded_frame_rgb(shared_frame)
        job = _Job(
            due=max(time.time(), moment + FIRST_TRY_SECONDS),
            number=_WORKER.next_number(),
            camera_identifier=camera.identifier,
            get_session=camera.get_session,
            moment=moment,
            small=_comparable(frame),
            width=int(frame.shape[1]),
            writers=[(bbox, write)],
        )
    except Exception:  # noqa: BLE001
        LOGGER.debug("Could not ask for an HD picture", exc_info=True)
        return
    if not _WORKER.add(job):
        LOGGER.warning(
            "Too many pictures are waiting for HD, one of %s stays small",
            camera.identifier,
        )
