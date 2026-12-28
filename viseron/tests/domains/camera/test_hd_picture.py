"""Recordings of cameras that only see motion get their picture from the recording."""

from __future__ import annotations

import datetime
import subprocess as sp
from collections.abc import Callable
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from tns.components.storage.models import Files
from tns.domains.camera import hd_picture
from tns.domains.camera.recordings_changed import announce_recordings_changed
from tns.helpers.platform import find_ffmpeg_binary

STARTS = 1_790_000_000.0


def test_picture_shows_the_moment(tmp_path) -> None:
    """The clock of a real piece does not start at zero."""
    ffmpeg = find_ffmpeg_binary()
    if not ffmpeg:
        pytest.skip("ffmpeg unavailable")
    path = str(tmp_path / "piece.mp4")
    # It gets brighter by 40 every second
    frames = b"".join(
        np.full((720, 1280, 3), 20 + 2 * n, np.uint8).tobytes() for n in range(100)
    )
    sp.run(
        [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24"]
        + ["-s", "1280x720", "-r", "20", "-i", "-", "-c:v", "libx264"]
        + ["-pix_fmt", "yuv420p", "-g", "40", "-output_ts_offset", "500", path],
        input=frames,
        check=True,
    )
    picture = hd_picture._picture_at(path, 3.0)
    assert picture is not None
    assert picture.shape == (720, 1280, 3)
    assert cv2.mean(picture)[0] == pytest.approx(140, abs=6)


def test_piece_of_a_moment(get_db_session: Callable) -> None:
    """Not one of another camera, of the sub stream, or one that is not finished."""
    for camera, name, starts, duration in (
        ("gate", "before.mp4", STARTS - 5, 5),
        ("gate", "now.mp4", STARTS, 5),
        ("gate", "small_sd.mp4", STARTS + 0.1, 5),
        ("gate", "unfinished.mp4", STARTS + 0.2, None),
        ("door", "other.mp4", STARTS, 5),
    ):
        with get_db_session() as session:
            session.add(
                Files(
                    tier_id=0,
                    tier_path="/",
                    camera_identifier=camera,
                    category="recorder",
                    subcategory="segments",
                    path=f"/{camera}/{name}",
                    directory=f"/{camera}",
                    filename=name,
                    size=1,
                    duration=duration,
                    orig_ctime=datetime.datetime.fromtimestamp(
                        starts, tz=datetime.timezone.utc
                    ),
                )
            )
            session.commit()
    path, offset = hd_picture._piece_of(get_db_session, "gate", STARTS + 2)
    assert path == "/gate/now.mp4"
    assert offset == pytest.approx(2, abs=0.01)
    assert hd_picture._piece_of(get_db_session, "gate", STARTS + 9) is None


def _job(**changes) -> hd_picture._Job:
    return hd_picture._Job(
        **{
            "due": 0,
            "number": 0,
            "camera_identifier": "gate",
            "get_session": MagicMock(),
            "moment": STARTS,
            "write": MagicMock(),
            "otherwise": MagicMock(),
            **changes,
        }
    )


def test_waits_for_the_recording_and_gives_up_in_the_end() -> None:
    """A camera that does not record has no large picture."""
    job = _job()
    with (
        patch.object(hd_picture, "_piece_of", return_value=None) as piece,
        patch.object(hd_picture, "_picture_at", return_value="large"),
        patch.object(hd_picture.time, "time", return_value=STARTS + 8) as now,
    ):
        assert not hd_picture._try(job)
        piece.return_value = ("piece.mp4", 1.0)
        assert hd_picture._try(job)
        job.write.assert_called_once_with("large")
        job.otherwise.assert_not_called()
        piece.return_value = None
        now.return_value = STARTS + hd_picture.GIVE_UP_SECONDS + 1
        assert hd_picture._try(job)
    job.write.assert_called_once()
    job.otherwise.assert_called_once()


def test_queue_has_a_limit() -> None:
    """Then there is a small picture at once."""
    worker = hd_picture._Worker()
    worker._thread = MagicMock()
    camera, otherwise = MagicMock(identifier="gate"), MagicMock()
    with patch.object(hd_picture, "_WORKER", worker):
        for number in range(hd_picture.MAX_WAITING):
            hd_picture.picture_of_moment(camera, STARTS + number, None, otherwise)
        otherwise.assert_not_called()
        hd_picture.picture_of_moment(camera, STARTS, None, otherwise)
    otherwise.assert_called_once()


def test_announcement_never_stops_who_saves() -> None:
    """A page that is late is no reason to lose a recording."""
    vis = MagicMock()
    announce_recordings_changed(vis, "gate", "a_new_kind")
    (event, data), options = vis.dispatch_event.call_args
    assert event == "gate/recordings/changed"
    assert data.as_dict() == {"camera_identifier": "gate", "kind": "a_new_kind"}
    assert options == {"store": False}
    vis.dispatch_event.side_effect = RuntimeError
    announce_recordings_changed(vis, "gate", "a_new_kind")
