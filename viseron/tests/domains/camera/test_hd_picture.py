"""Pictures of the sub stream are replaced by the same moment of the main stream."""

from __future__ import annotations

import datetime
import os
import subprocess as sp
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from tns.components.storage.models import Files
from tns.domains.camera import AbstractCamera, hd_picture
from tns.domains.camera.recordings_changed import announce_recordings_changed
from tns.helpers.platform import (
    find_ffmpeg_binary,
    set_file_time,
    to_picture_url,
)

FPS = 20
SECONDS = 6
STARTS = 1_790_000_000.0
SMALL = (704, 576)


def _scene(second: float) -> np.ndarray:
    """A person in dark clothes walks through a room, 1280x720."""
    random = np.random.default_rng(1)
    room = random.integers(90, 200, (18, 32, 3), np.uint8)
    room = cv2.resize(room, (1280, 720), interpolation=cv2.INTER_LINEAR)
    left = int(100 + 180 * second)
    cv2.rectangle(room, (left, 300), (left + 120, 640), (40, 30, 20), -1)
    cv2.circle(room, (left + 60, 250), 45, (120, 160, 210), -1)
    return room


def _bbox(second: float) -> tuple[float, float, float, float]:
    left = 100 + 180 * second
    return left / 1280, 205 / 720, (left + 120) / 1280, 640 / 720


def _small(second: float) -> np.ndarray:
    """The same in the sub stream: squeezed, and with a different brightness."""
    return cv2.convertScaleAbs(cv2.resize(_scene(second), SMALL), alpha=0.9, beta=12)


@pytest.fixture(name="piece", scope="module")
def fixture_piece(tmp_path_factory: pytest.TempPathFactory) -> hd_picture._Piece:
    """A recorded piece whose own clock does not start at zero, as in real ones."""
    ffmpeg = find_ffmpeg_binary()
    if not ffmpeg:
        pytest.skip("ffmpeg unavailable")
    path = tmp_path_factory.mktemp("pieces") / "piece.mp4"
    frames = b"".join(_scene(n / FPS).tobytes() for n in range(FPS * SECONDS))
    sp.run(
        [ffmpeg, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24"]
        + ["-s", "1280x720", "-r", str(FPS), "-i", "-", "-c:v", "libx264"]
        + ["-pix_fmt", "yuv420p", "-g", "40", "-output_ts_offset", "500", str(path)],
        input=frames,
        check=True,
    )
    return hd_picture._Piece(str(path), STARTS, STARTS + SECONDS)


def _left_edge(picture: np.ndarray) -> float:
    """Return which second a picture of the scene shows."""
    dark = np.flatnonzero(picture[500].mean(axis=1) < 60)
    return (dark[0] - 100) / 180


@pytest.mark.parametrize("apart", [0.0, 0.7, -0.9])
def test_finds_the_moment_although_the_streams_are_apart(piece, apart) -> None:
    """The box of the small picture has to fit in the large one."""
    small = hd_picture._comparable(_small(3.0))
    picture, difference = hd_picture.find_hd_picture(
        [piece], STARTS + 3.0 + apart, small, _bbox(3.0)
    )
    assert picture is not None
    assert picture.shape == (720, 1280, 3)
    assert _left_edge(picture) == pytest.approx(3.0, abs=0.06)
    assert difference < hd_picture.MAX_DIFFERENCE / 2


def test_small_picture_stays_if_nobody_is_in_the_box(piece) -> None:
    """A wrong HD picture would be worse than a small one."""
    small = hd_picture._comparable(_small(5.5))
    picture, difference = hd_picture.find_hd_picture(
        [piece], STARTS + 1.5, small, _bbox(5.5)
    )
    assert picture is None
    assert difference > hd_picture.MAX_DIFFERENCE


def _job(writers, *, moment=STARTS + 3.0, width=SMALL[0]) -> hd_picture._Job:
    return hd_picture._Job(
        due=0,
        number=0,
        camera_identifier="gate",
        get_session=MagicMock(),
        moment=moment,
        small=hd_picture._comparable(_small(3.0)),
        width=width,
        writers=writers,
    )


def test_waits_for_the_recording_and_gives_up_in_the_end(piece) -> None:
    write = MagicMock()
    job = _job([(None, write)])
    with (
        patch.object(hd_picture, "_pieces", return_value=[]) as pieces,
        patch.object(hd_picture.time, "time", return_value=job.moment + 8),
    ):
        assert not hd_picture.try_job(job)
        # Only the first half of what is needed is saved
        pieces.return_value = [
            hd_picture._Piece(piece.path, STARTS - 3, job.moment + 0.5)
        ]
        assert not hd_picture.try_job(job)
        pieces.return_value = [piece]
        assert hd_picture.try_job(job)
        write.assert_called_once()
        pieces.return_value = []
        hd_picture.time.time.return_value = job.moment + 121
        assert hd_picture.try_job(job)
    write.assert_called_once()


def test_nothing_to_gain_if_detection_already_uses_the_main_stream(piece) -> None:
    write = MagicMock()
    with patch.object(hd_picture, "_pieces", return_value=[piece]):
        assert hd_picture.try_job(_job([(None, write)], width=1280))
    write.assert_not_called()


def test_one_search_for_all_pictures_of_a_moment(piece) -> None:
    """A proof, a thumbnail and a cut-out come from the same frame."""
    worker = hd_picture._Worker()
    worker._thread = MagicMock()
    first, second = MagicMock(), MagicMock()
    assert worker.add(_job([(_bbox(3.0), first)]))
    assert worker.add(_job([(_bbox(3.0), second)]))
    (job,) = worker._jobs
    with (
        patch.object(hd_picture, "_pieces", return_value=[piece]),
        patch.object(
            hd_picture, "find_hd_picture", wraps=hd_picture.find_hd_picture
        ) as find,
    ):
        assert hd_picture.try_job(job)
    find.assert_called_once()
    first.assert_called_once()
    second.assert_called_once()


def test_queue_has_a_limit() -> None:
    worker = hd_picture._Worker()
    worker._thread = MagicMock()
    for number in range(hd_picture.MAX_WAITING):
        assert worker.add(_job([], moment=float(number)))
    assert not worker.add(_job([], moment=-1.0))


def test_pieces_of_the_main_stream_around_a_moment(
    get_db_session: Callable,
) -> None:
    """Not those of other cameras or of the sub stream."""

    def add(camera: str, name: str, starts: float, duration: float | None) -> None:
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

    add("gate", "early.mp4", STARTS - 20, 5)
    add("gate", "before.mp4", STARTS - 5, 5)
    add("gate", "now.mp4", STARTS, 5)
    add("gate", "small_sd.mp4", STARTS, 5)
    add("gate", "after.mp4", STARTS + 5, 5)
    add("gate", "unfinished.mp4", STARTS, None)
    add("door", "other.mp4", STARTS, 5)
    found = hd_picture._pieces(get_db_session, "gate", STARTS + 1)
    assert [os.path.basename(piece.path) for piece in found] == [
        "before.mp4",
        "now.mp4",
    ]


def test_replacing_keeps_the_time_and_never_brings_back(tmp_path: Path) -> None:
    path = tmp_path / "proof.jpg"
    cv2.imwrite(str(path), _small(1.0))
    set_file_time(str(path), STARTS)
    address = to_picture_url("", str(path))
    hd_picture.replace_picture(str(path), _scene(1.0), MagicMock())
    assert cv2.imread(str(path)).shape == (720, 1280, 3)
    assert path.stat().st_mtime == pytest.approx(STARTS, abs=1)
    # Otherwise the browser goes on showing the small one
    assert to_picture_url("", str(path)) != address
    path.unlink()
    hd_picture.replace_picture(str(path), _scene(1.0), MagicMock())
    assert not path.exists()


def test_snapshot_is_drawn_and_cut_out_the_same_way_in_hd(tmp_path: Path) -> None:
    """Every component that saves a detection gets this from the camera."""
    camera = SimpleNamespace(
        _annotate_snapshot=AbstractCamera._annotate_snapshot, _logger=MagicMock()
    )
    path = tmp_path / "person.jpg"
    box = _bbox(3.0)
    cv2.imwrite(
        str(path),
        AbstractCamera._annotate_snapshot(_small(3.0), zoom_coordinates=box),
    )
    before = cv2.imread(str(path)).shape[0]
    with patch("tns.domains.camera.save_in_hd_later") as later:
        AbstractCamera.improve_snapshot(
            camera, str(path), MagicMock(), zoom_coordinates=box
        )
    assert later.call_args.kwargs == {"bbox": box}
    later.call_args.args[2](_scene(3.0))
    assert cv2.imread(str(path)).shape[0] > before


def test_frames_without_a_time_are_left_alone() -> None:
    with patch.object(hd_picture._WORKER, "add") as add:
        hd_picture.save_in_hd_later(MagicMock(), MagicMock(), MagicMock())
        add.assert_not_called()
        frame = SimpleNamespace(capture_time=time.time())
        camera = MagicMock()
        camera.shared_frames.get_decoded_frame_rgb.return_value = _small(1.0)
        hd_picture.save_in_hd_later(camera, frame, MagicMock())
        add.assert_called_once()


def test_announcement_never_stops_who_saves() -> None:
    vis = MagicMock()
    announce_recordings_changed(vis, "gate", "a_new_kind")
    (event, data), options = vis.dispatch_event.call_args
    assert event == "gate/recordings/changed"
    assert data.as_dict() == {"camera_identifier": "gate", "kind": "a_new_kind"}
    assert options == {"store": False}
    vis.dispatch_event.side_effect = RuntimeError
    announce_recordings_changed(vis, "gate", "a_new_kind")
