"""HD recording thumbnails: event clip upgrade and 24/7 block thumbnails."""

from __future__ import annotations

import datetime
import os
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest
from sqlalchemy import insert

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.models import Files, TriggerTypes
from tns.domains.camera import recorder as recorder_module
from tns.domains.camera.recorder import (
    THUMBNAIL_MAX_WIDTH,
    Recording,
    drain_thumbnail_futures,
    get_continuous_thumbnail,
    shutdown_thumbnail_executor,
)
from tns.domains.object_detector.detected_object import DetectedObject

from tests.domains.camera.test_async_recorder_thumbnails import (
    _ConcreteAsyncRecorder,
    _make_camera,
    _make_recorder_config,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

    from sqlalchemy.orm import Session

    from tests.conftest import MockTNS

_START = datetime.datetime(2026, 12, 22, 10, 0, tzinfo=datetime.timezone.utc)


@pytest.fixture(autouse=True)
def _cleanup_thumbnail_executor() -> Generator[None, None, None]:
    yield
    drain_thumbnail_futures(timeout=5.0)
    shutdown_thumbnail_executor(wait=True)


def _jpeg(width: int, height: int, value: int = 120) -> bytes:
    ok, encoded = cv2.imencode(
        ".jpg", np.full((height, width, 3), value, dtype=np.uint8)
    )
    assert ok
    return encoded.tobytes()


def _recording(rec_id: int, clip_path: str, **kwargs: Any) -> Recording:
    return Recording(
        id=rec_id,
        start_time=_START,
        start_timestamp=_START.timestamp(),
        end_time=None,
        end_timestamp=None,
        date="2026-12-22",
        thumbnail=kwargs.pop("thumbnail", None),
        thumbnail_path=None,
        clip_path=clip_path,
        objects=[],
        trigger_type=TriggerTypes.OBJECT,
        **kwargs,
    )


def _fake_ffmpeg(duration: bytes, frame_jpeg: bytes, seen: list[list[str]]):
    def _run(cmd: list[str], **_kwargs: Any) -> MagicMock:
        seen.append(cmd)
        if "-show_entries" in cmd:
            return MagicMock(returncode=0, stdout=duration)
        return MagicMock(returncode=0, stdout=frame_jpeg)

    return _run


def test_start_remembers_detection_frame_capture_time(
    vis: MockTNS, get_db_session: Callable[[], Session], tmp_path
) -> None:
    """An SD detection-frame thumbnail records its capture time for the HD upgrade."""
    cam = _make_camera(str(tmp_path))
    cam.shared_frames = MagicMock()
    cam.shared_frames.get_decoded_frame_rgb.return_value = np.zeros(
        (288, 352, 3), dtype=np.uint8
    )
    vis.data["storage"].get_session = get_db_session
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)
    shared_frame = MagicMock()
    shared_frame.capture_time = 1_766_400_000.25
    obj = DetectedObject("person", 0.9, 0.1, 0.1, 0.5, 0.8, (352, 288))

    recording = recorder.start(shared_frame, [obj], TriggerTypes.OBJECT)

    assert recording.thumbnail_capture_time == pytest.approx(1_766_400_000.25)
    assert recording.thumbnail_objects == [obj]


def test_start_mainstream_still_needs_no_upgrade(
    vis: MockTNS, get_db_session: Callable[[], Session], tmp_path
) -> None:
    """A thumbnail already taken from the HD mainstream is never re-rendered."""
    cam = _make_camera(str(tmp_path))
    cam.grab_mainstream_still = MagicMock(
        return_value=np.zeros((1080, 1920, 3), dtype=np.uint8)
    )
    vis.data["storage"].get_session = get_db_session
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)

    recording = recorder.start(None, [], TriggerTypes.MOTION)

    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (1080, 1920, 3)
    assert recording.thumbnail_capture_time is None


def test_thumbnail_downscales_above_cap(vis: MockTNS, tmp_path) -> None:
    """Sources wider than THUMBNAIL_MAX_WIDTH are scaled down proportionally."""
    cam = _make_camera(str(tmp_path))
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)
    prepared, _ = recorder.create_thumbnail(
        5, np.zeros((1440, 2560, 3), dtype=np.uint8), []
    )
    assert prepared.shape == (1080, THUMBNAIL_MAX_WIDTH, 3)


def test_clip_upgrades_sd_thumbnail_to_hd_at_exact_capture_time(
    vis: MockTNS, tmp_path
) -> None:
    """SD thumbnail is replaced by the HD clip frame at the detection instant."""
    cam = _make_camera(str(tmp_path))
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)
    thumb_path = os.path.join(cam.thumbnails_folder, "41.jpg")
    sd = np.full((288, 352, 3), 10, dtype=np.uint8)
    assert cv2.imwrite(thumb_path, sd)
    clip_path = os.path.join(str(tmp_path), "clip.mp4")
    with open(clip_path, "wb") as handle:
        handle.write(b"fake-mp4")

    clip_start = 1_766_400_000.0
    obj = DetectedObject("person", 0.9, 0.1, 0.1, 0.5, 0.8, (352, 288))
    recording = _recording(
        41,
        clip_path,
        thumbnail=sd,
        thumbnail_capture_time=clip_start + 7.25,
        thumbnail_objects=[obj],
    )
    recorder._latest_thumbnail_recording_id = 41  # noqa: SLF001
    seen: list[list[str]] = []

    with (
        patch.object(
            recorder_module.sp,
            "run",
            side_effect=_fake_ffmpeg(b"20.0\n", _jpeg(1280, 720), seen),
        ),
        patch.object(recorder_module, "draw_objects") as draw_mock,
    ):
        recorder._refresh_thumbnail_from_clip(  # noqa: SLF001
            recording, clip_path, clip_start_timestamp=clip_start
        )
        drain_thumbnail_futures(timeout=5.0)

    seek_cmd = next(cmd for cmd in seen if "-ss" in cmd)
    assert seek_cmd[seek_cmd.index("-ss") + 1] == "7.250"
    draw_mock.assert_called_once()
    assert draw_mock.call_args.args[1] == [obj]
    assert draw_mock.call_args.kwargs["resolution"] == (1280, 720)
    saved = cv2.imread(thumb_path)
    assert saved is not None
    assert saved.shape == (720, 1280, 3)
    latest = cv2.imread(os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg"))
    assert latest is not None
    assert latest.shape == (720, 1280, 3)
    assert recording.thumbnail is not None
    assert recording.thumbnail.shape == (720, 1280, 3)
    assert recording.thumbnail_capture_time is None


def test_clip_upgrade_leaves_newer_latest_thumbnail_alone(
    vis: MockTNS, tmp_path
) -> None:
    """Upgrading an older event never overwrites a newer latest_thumbnail.jpg."""
    cam = _make_camera(str(tmp_path))
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)
    assert cv2.imwrite(
        os.path.join(cam.thumbnails_folder, "42.jpg"),
        np.zeros((288, 352, 3), dtype=np.uint8),
    )
    clip_path = os.path.join(str(tmp_path), "clip.mp4")
    with open(clip_path, "wb") as handle:
        handle.write(b"fake-mp4")
    recording = _recording(
        42, clip_path, thumbnail_capture_time=1.0, thumbnail_objects=[]
    )
    recorder._latest_thumbnail_recording_id = 99  # noqa: SLF001

    with patch.object(
        recorder_module.sp,
        "run",
        side_effect=_fake_ffmpeg(b"20.0\n", _jpeg(1280, 720), []),
    ):
        recorder._refresh_thumbnail_from_clip(  # noqa: SLF001
            recording, clip_path, clip_start_timestamp=0.0
        )
        drain_thumbnail_futures(timeout=5.0)

    assert cv2.imread(os.path.join(cam.thumbnails_folder, "42.jpg")).shape == (
        720,
        1280,
        3,
    )
    assert not os.path.exists(
        os.path.join(cam.thumbnails_folder, "latest_thumbnail.jpg")
    )


def test_clip_upgrade_skipped_when_clip_is_not_higher_resolution(
    vis: MockTNS, tmp_path
) -> None:
    """Cameras whose sub and main streams match keep the existing thumbnail."""
    cam = _make_camera(str(tmp_path))
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)
    thumb_path = os.path.join(cam.thumbnails_folder, "43.jpg")
    with open(thumb_path, "wb") as handle:
        handle.write(_jpeg(1280, 720, value=33))
    with open(thumb_path, "rb") as handle:
        original = handle.read()
    clip_path = os.path.join(str(tmp_path), "clip.mp4")
    with open(clip_path, "wb") as handle:
        handle.write(b"fake-mp4")
    recording = _recording(
        43, clip_path, thumbnail_capture_time=2.0, thumbnail_objects=[]
    )

    with patch.object(
        recorder_module.sp,
        "run",
        side_effect=_fake_ffmpeg(b"20.0\n", _jpeg(1280, 720), []),
    ):
        recorder._refresh_thumbnail_from_clip(  # noqa: SLF001
            recording, clip_path, clip_start_timestamp=0.0
        )
        drain_thumbnail_futures(timeout=5.0)

    with open(thumb_path, "rb") as handle:
        assert handle.read() == original
    assert recording.thumbnail_capture_time is None


def test_clip_upgrade_failed_seek_keeps_existing_thumbnail(
    vis: MockTNS, tmp_path
) -> None:
    """A failed seek never falls back to an end-of-clip frame over a real thumbnail."""
    cam = _make_camera(str(tmp_path))
    cam._ffmpeg_still_from_source = MagicMock(  # noqa: SLF001
        return_value=np.zeros((1080, 1920, 3), dtype=np.uint8)
    )
    recorder = _ConcreteAsyncRecorder(vis, _make_recorder_config(), cam)
    thumb_path = os.path.join(cam.thumbnails_folder, "44.jpg")
    with open(thumb_path, "wb") as handle:
        handle.write(_jpeg(352, 288))
    clip_path = os.path.join(str(tmp_path), "clip.mp4")
    with open(clip_path, "wb") as handle:
        handle.write(b"fake-mp4")
    recording = _recording(
        44, clip_path, thumbnail_capture_time=2.0, thumbnail_objects=[]
    )

    with patch.object(
        recorder_module.sp,
        "run",
        return_value=MagicMock(returncode=1, stdout=b""),
    ):
        recorder._refresh_thumbnail_from_clip(  # noqa: SLF001
            recording, clip_path, clip_start_timestamp=0.0
        )
        drain_thumbnail_futures(timeout=5.0)

    cam._ffmpeg_still_from_source.assert_not_called()  # noqa: SLF001
    assert cv2.imread(thumb_path).shape == (288, 352, 3)


def _insert_segment(
    session: Session, camera_identifier: str, path: str, orig_ctime: datetime.datetime
) -> None:
    session.execute(
        insert(Files).values(
            tier_id=0,
            tier_path=os.path.dirname(os.path.dirname(path)),
            camera_identifier=camera_identifier,
            category=TIER_CATEGORY_RECORDER,
            subcategory=TIER_SUBCATEGORY_SEGMENTS,
            path=path,
            directory=os.path.dirname(path),
            filename=os.path.basename(path),
            size=1024,
            duration=5.0,
            orig_ctime=orig_ctime,
        )
    )
    session.commit()


def test_continuous_thumbnail_is_hd_frame_from_recorded_segment(
    get_db_session: Callable[[], Session], tmp_path
) -> None:
    """24/7 thumbnails come from the recorded segment, at HD, and are cached."""
    seg_dir = os.path.join(str(tmp_path), "segments", "cam_cont")
    os.makedirs(seg_dir)
    seg_path = os.path.join(seg_dir, "20261222100000.m4s")
    with open(seg_path, "wb") as handle:
        handle.write(b"moof")
    with open(os.path.join(seg_dir, "init.mp4"), "wb") as handle:
        handle.write(b"moov")
    with get_db_session() as session:
        _insert_segment(session, "cam_cont", seg_path, _START)

    seen: list[list[str]] = []
    with (
        patch.object(recorder_module, "TEMP_DIR", str(tmp_path / "tmp")),
        patch.object(
            recorder_module.sp,
            "run",
            side_effect=_fake_ffmpeg(b"", _jpeg(1920, 1080), seen),
        ),
    ):
        first = get_continuous_thumbnail(
            get_db_session, "cam_cont", int(_START.timestamp()), seg_dir
        )
        second = get_continuous_thumbnail(
            get_db_session, "cam_cont", int(_START.timestamp()), seg_dir
        )

    assert first is not None
    assert second == first
    assert len(seen) == 1, "second request must be served from cache"
    assert seen[0][seen[0].index("-f") + 1] == "hls"
    decoded = cv2.imdecode(np.frombuffer(first, dtype=np.uint8), cv2.IMREAD_COLOR)
    assert decoded.shape == (1080, 1920, 3)


def test_continuous_thumbnail_none_without_segments(
    get_db_session: Callable[[], Session], tmp_path
) -> None:
    """No readable segment returns None so the API can fall back cleanly."""
    with (
        patch.object(recorder_module, "TEMP_DIR", str(tmp_path / "tmp")),
        patch.object(
            recorder_module.sp,
            "run",
            side_effect=AssertionError("no FFmpeg without a segment"),
        ),
    ):
        assert (
            get_continuous_thumbnail(
                get_db_session, "cam_empty", int(_START.timestamp()), None
            )
            is None
        )
