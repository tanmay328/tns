"""Detection looks at the main stream, motion alone at the sub stream."""

from __future__ import annotations

import re
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np
import pytest

from tests.common import MockCamera
from tests.components.ffmpeg.test_hwaccel_and_nokey import _make_config, _make_vis
from tns.components.ffmpeg.const import CONFIG_ANALYSIS_STREAM, CONFIG_SUBSTREAM
from tns.components.ffmpeg.stream import Stream
from tns.domain_registry import DomainRegistry, DomainState
from tns.domains.camera.recorder import AbstractRecorder
from tns.helpers import fit_coordinates
from tns.reload import SetupPlan, _restart_cameras_for_other_detectors

CAMERA = "gate"


@pytest.fixture(autouse=True)
def fixture_native(monkeypatch: pytest.MonkeyPatch) -> None:
    """Commands as they are outside of a container."""
    module = "tns.components.ffmpeg.stream"
    monkeypatch.setattr(f"{module}.is_container", lambda: False)
    monkeypatch.setattr(f"{module}.find_ffmpeg_binary", lambda: "ffmpeg")


def _stream(
    *domains: str,
    main: tuple[int, int] = (1920, 1080),
    sub: tuple[int, int] | None = (704, 576),
    **options,
) -> Stream:
    config = {**_make_config(width=main[0], height=main[1], fps=15), **options}
    if sub:
        config[CONFIG_SUBSTREAM] = {
            **_make_config(width=sub[0], height=sub[1], fps=10),
            "path": "/small",
        }
    camera = MockCamera(identifier=CAMERA)
    return Stream(config, camera, CAMERA, vis=_make_vis(*domains, camera_id=CAMERA))


@pytest.mark.parametrize(
    ("domains", "options", "size"),
    [
        (("motion_detector",), {}, (704, 576)),
        ((), {}, (704, 576)),
        (("motion_detector", "object_detector"), {}, (1920, 1080)),
        (("object_detector",), {"main": (1280, 720)}, (1280, 720)),
        # What nobody can see on the page only costs time
        (("object_detector",), {"main": (3840, 2160)}, (1920, 1080)),
        # Small letters need all there is
        (("license_plate_recognition",), {"main": (3840, 2160)}, (3840, 2160)),
        # The user has a slow PC
        (("object_detector",), {CONFIG_ANALYSIS_STREAM: "sub"}, (704, 576)),
        # No sub stream
        (("object_detector",), {"sub": None}, (1920, 1080)),
        (("motion_detector",), {"sub": None}, (640, 360)),
    ],
)
def test_what_is_analysed(domains, options, size) -> None:
    """The analysed picture is also the one that is saved."""
    stream = _stream(*domains, **options)
    assert (stream.width, stream.height) == size
    assert stream.frame_bytes_size == size[0] * size[1] * 3 // 2
    # FFmpeg has to send what is read, or the pictures are glued together
    sent = re.search(r"scale=(\d+):(\d+)", " ".join(stream.build_command()))
    analysed = stream.analysed_stream
    expected = tuple(map(int, sent.groups())) if sent else None
    assert (expected or (analysed.width, analysed.height)) == size


@pytest.mark.parametrize(
    ("domain", "path", "small"),
    [("object_detector", "/small", False), ("motion_detector", "/small", True)],
)
def test_recorder_and_analysis_stay_two_processes(domain, path, small) -> None:
    """The recorder keeps the times of the camera, whatever is analysed."""
    stream = _stream(domain)
    stream.output_fps = 5
    command = " ".join(stream.build_command())
    assert (path in command) is small
    assert "-f hls" not in command
    assert path not in " ".join(stream.build_segment_command())


@pytest.mark.parametrize(
    ("domains", "options", "drawn_on"),
    [
        (("object_detector",), {}, (704, 576)),
        (("motion_detector",), {}, (704, 576)),
        # A single stream was made 640 wide when these were drawn
        (("object_detector",), {"sub": None}, (640, 360)),
        (("motion_detector",), {"sub": None}, (640, 360)),
        (("object_detector",), {"sub": None, "main": (1280, 720)}, (1280, 720)),
    ],
)
def test_masks_from_before_stay_in_their_place(domains, options, drawn_on) -> None:
    """They are saved in pixels of the picture they were drawn on."""
    stream = _stream(*domains, **options)
    assert stream.coordinate_resolution == drawn_on
    camera = SimpleNamespace(
        coordinate_resolution=stream.coordinate_resolution,
        resolution=(stream.width, stream.height),
    )
    middle = np.array([[drawn_on[0] // 2, drawn_on[1] // 2]])
    assert fit_coordinates(middle, camera).tolist() == [
        [stream.width // 2, stream.height // 2]
    ]


def test_only_cameras_with_other_detectors_start_again() -> None:
    """Object detection was switched on for one of 16 cameras."""
    vis = MagicMock(domain_registry=DomainRegistry(MagicMock()))
    for number in range(1, 17):
        name = f"camera_{number}"
        vis.domain_registry.register("ffmpeg", "tns", "camera", name, {})
        vis.domain_registry.set_state(
            "camera",
            name,
            DomainState.LOADED,
            instance=SimpleNamespace(analysis_is_outdated=number == 3),
        )
    plan = SetupPlan()
    with patch("tns.reload.unload_domain_chain", return_value={"nvr"}) as unload:
        _restart_cameras_for_other_detectors(vis, plan)
    unload.assert_called_once_with(vis, "camera", "camera_3")
    assert plan.domain_components == {"ffmpeg", "nvr"}


def test_the_first_camera_of_a_new_installation() -> None:
    """Without any camera, the registry does not even know what a camera is."""
    plan = SetupPlan()
    _restart_cameras_for_other_detectors(
        MagicMock(domain_registry=DomainRegistry(MagicMock())), plan
    )
    assert not plan.domain_components


def test_switching_detection_on_and_off_is_noticed() -> None:
    """The next start of the camera uses the other stream."""
    stream = _stream("motion_detector")
    assert stream.wants_main_for_analysis is stream.analyses_main is False
    stream._vis = _make_vis("object_detector", camera_id=CAMERA)
    assert stream.wants_main_for_analysis
    stream._update_stream_geometry()
    assert stream.analyses_main
    assert stream.width == 1920
    stream._vis = _make_vis("motion_detector", camera_id=CAMERA)
    assert not stream.wants_main_for_analysis


def _recorder(tmp_path) -> SimpleNamespace:
    recorder = SimpleNamespace(
        _camera=SimpleNamespace(
            identifier=CAMERA,
            thumbnails_folder=str(tmp_path),
            mainstream_resolution=(1920, 1080),
        ),
        _exists=MagicMock(return_value=True),
        create_thumbnail=MagicMock(return_value=("large", "path")),
    )
    recorder.small = np.zeros((576, 704, 3), np.uint8)
    return recorder


@pytest.mark.parametrize("deleted", [False, True])
def test_thumbnail_of_motion_comes_from_the_recording(tmp_path, deleted) -> None:
    """There is no small one before, and none for a recording that is gone."""
    recorder = _recorder(tmp_path)
    recorder._exists.return_value = not deleted
    assert AbstractRecorder._is_small(recorder, recorder.small)
    assert not AbstractRecorder._is_small(recorder, np.zeros((1080, 1920, 3)))
    recording = SimpleNamespace(
        id=7,
        start_timestamp=100.0,
        thumbnail_capture_time=99.0,
        thumbnail=recorder.small,
    )
    with patch("tns.domains.camera.recorder.picture_of_moment") as ask:
        AbstractRecorder._show_recorded_picture(recorder, recording)
    camera, moment, write, otherwise = ask.call_args.args
    assert (camera, moment) == (recorder._camera, 99.0)
    recorder.create_thumbnail.assert_not_called()
    large = np.ones((1080, 1920, 3), np.uint8)
    write(large)
    if deleted:
        recorder.create_thumbnail.assert_not_called()
        return
    assert recorder.create_thumbnail.call_args.args[1] is large
    # Not recorded at that moment: better small than nothing
    otherwise()
    assert recorder.create_thumbnail.call_args.args[1] is recorder.small
