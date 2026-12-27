"""Tests for the monitor that watches the recordings of all cameras."""

import shutil
import subprocess as sp
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from tns.domains.camera import stream_health
from tns.domains.camera.fragmenter_process import FragmenterWork
from tns.domains.camera.mp4_fmp4 import count_fragment_frames, read_video_track_id
from tns.domains.camera.stream_health import (
    StreamHealthMonitor,
    get_stream_health_monitor,
    measure_stream,
)
from tns.helpers.network_path import Path, PathState
from tns.helpers.stream_health import Measurement, Quality


def _camera(host, fps=25):
    return SimpleNamespace(
        config={"host": host},
        stream=SimpleNamespace(mainstream=SimpleNamespace(fps=fps)),
    )


class _InlineThread:
    """Do the work of a thread at once, or later if the test asks for that."""

    waiting: list | None = None

    def __init__(self, target, args=(), **_kwargs):
        self._work = lambda: target(*args)

    def start(self):
        if self.waiting is None:
            self._work()
        else:
            self.waiting.append(self._work)


@pytest.fixture(name="env")
def env_fixture():
    """Return a monitor with a fake clock, fake cameras and a fake go2rtc."""
    cameras = {"a": _camera("10.0.0.1"), "b": _camera("10.0.0.2")}
    vis = MagicMock()
    vis.data = {}
    vis.get_registered_identifiers.side_effect = lambda _domain: cameras
    now = [0.0]
    monitor = StreamHealthMonitor(vis, clock=lambda: now[0])
    monitor._cpu_percent = lambda: 10.0  # type: ignore[method-assign]
    threads = type("Threads", (_InlineThread,), {})
    with (
        patch.object(stream_health.threading, "Thread", threads),
        patch.object(stream_health, "measure_stream") as measure,
        patch.object(stream_health, "look_at_path", return_value=None) as look,
        patch.object(stream_health.requests, "get") as get,
    ):
        get.side_effect = stream_health.requests.ConnectionError
        yield SimpleNamespace(
            vis=vis,
            cameras=cameras,
            now=now,
            monitor=monitor,
            threads=threads,
            measure=measure,
            look=look,
            get=get,
        )


def _add_go2rtc(env, *receiving, **measurements):
    """Add a go2rtc that receives some streams, and what measuring them shows."""
    env.vis.data["go2rtc"] = SimpleNamespace(
        is_running=True,
        get_restream_rtsp_url=lambda identifier: f"rtsp://local/{identifier}",
    )
    env.get.side_effect = None
    env.get.return_value.json.return_value = {
        name: {"producers": [{"id": 1, "bytes_recv": 1000}]} for name in receiving
    }

    def measure(url):
        result = measurements[url.rpartition("/")[2]]
        if isinstance(result, Exception):
            raise result
        return result

    env.measure.side_effect = measure


def _record(env, seconds, **frames):
    """Record five second pieces; frames maps a camera to its frames per piece."""
    end = env.now[0] + seconds
    index = 0
    while env.now[0] < end:
        env.now[0] += 5
        for identifier, counts in frames.items():
            env.monitor.record_piece(
                identifier, env.now[0] - 5, 5.0, counts[index % len(counts)]
            )
        env.monitor.check()
        index += 1


def test_only_affected_camera_is_reported(env):
    """One bad camera does not change the judgement of the others."""
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _record(env, 200, a=[125], b=[10, 70, 30])
    assert env.monitor.quality("a") is Quality.OK
    assert env.monitor.quality("b") is Quality.POOR
    summary = env.monitor.summary(with_hosts=True)
    assert summary == {
        "judged": 2,
        "poor": ["b"],
        "not_saved": [],
        "on_sub_stream": [],
        "reconnecting": [],
        "late": [],
        "cause": "camera",
        "hosts": ["10.0.0.2"],
    }


def test_summary_respects_allowed_cameras(env):
    """A user does not learn about cameras that are not assigned to them."""
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _record(env, 200, a=[125], b=[10, 70, 30])
    assert env.monitor.summary({"a"}) == {
        "judged": 1,
        "poor": [],
        "not_saved": [],
        "on_sub_stream": [],
        "reconnecting": [],
        "late": [],
        "cause": None,
    }
    assert "hosts" not in env.monitor.summary()


def test_stopped_camera_is_forgotten(env):
    """The job only runs while cameras record, and restarts with a clean slate."""
    env.monitor.start_camera("b")
    _record(env, 200, b=[10, 70, 30])
    env.monitor.stop_camera("b")
    assert env.vis.background_scheduler.remove_job.call_count == 2
    assert env.monitor.quality("b") is Quality.UNKNOWN
    assert env.monitor.summary()["poor"] == []
    env.monitor.record_piece("b", 0, 5, 1)
    env.now[0] += 1000
    env.monitor.start_camera("b")
    assert env.vis.background_scheduler.add_job.call_count == 4
    assert env.monitor.quality("b") is Quality.UNKNOWN


def test_restarting_a_camera_keeps_what_is_known(env):
    """A camera that TNS restarts every minute must still be reported."""
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    for _ in range(5):
        _record(env, 40, a=[125])
        env.monitor.stop_camera("b")
        env.now[0] += 5
        env.monitor.start_camera("b")
    assert env.monitor.quality("a") is Quality.OK
    assert env.monitor.quality("b") is Quality.POOR


def test_no_cameras(env):
    """Nothing to judge is not an error."""
    env.monitor.check()
    assert env.monitor.summary()["judged"] == 0
    assert env.monitor.camera_details("missing")["recording_quality"] == "unknown"


def test_error_in_one_camera_is_isolated(env):
    """A camera that can not be judged does not stop the others."""
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    broken = MagicMock()
    broken.snapshot.return_value = SimpleNamespace(quality=Quality.UNKNOWN)
    broken.evaluate.side_effect = RuntimeError
    broken.wants_measurement.return_value = False
    env.monitor._trackers["a"] = broken
    _record(env, 200, b=[10, 70, 30])
    assert env.monitor.quality("b") is Quality.POOR


def test_connection_that_is_evenly_too_slow(env):
    """Half of the frames arrive like clockwork, only the camera knows better."""
    _add_go2rtc(env, "a", a=Measurement(25.0, 12.4))
    env.monitor.start_camera("a")
    _record(env, 300, a=[62])
    assert env.measure.call_count == 1
    assert env.monitor.quality("a") is Quality.POOR
    details = env.monitor.camera_details("a")
    assert (details["saved_fps"], details["expected_fps"]) == (12.4, 25.0)


def test_recording_never_seems_to_hold_more_than_the_camera_sends(env):
    """What a slow connection held up arrives on top of the other frames."""
    env.monitor.start_camera("a")
    _record(env, 100, a=[138])
    details = env.monitor.camera_details("a")
    assert (details["saved_fps"], details["expected_fps"]) == (27.6, 27.6)


def test_camera_that_sends_fewer_frames(env):
    """The same recording is complete when the camera sends no more than that."""
    _add_go2rtc(env, "a", a=Measurement(12.5, 12.4))
    env.monitor.start_camera("a")
    _record(env, 300, a=[62])
    assert env.measure.call_count == 1
    assert env.monitor.quality("a") is Quality.OK


def test_first_result_does_not_blame_the_camera(env):
    """Cameras that have not been checked yet are no proof of a good network."""
    _add_go2rtc(env, "a", "b", a=Measurement(25, 12), b=Measurement(25, 12))
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _record(env, 120, a=[125], b=[125])
    causes = []
    env.threads.waiting = []
    for _ in range(60):
        _record(env, 5, a=[62], b=[62])
        if env.now[0] % 45 == 0 and env.threads.waiting:
            env.threads.waiting.pop(0)()
        causes.append(env.monitor.summary()["cause"])
    assert list(dict.fromkeys(causes)) == [None, "camera_or_network", "network"]


def test_streams_are_measured_one_at_a_time(env):
    """Many bad cameras do not start many processes."""
    _add_go2rtc(env, "a", "b", a=Measurement(25, 12), b=OSError("no ffmpeg"))
    env.threads.waiting = []
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _record(env, 60, a=[62], b=[62])
    assert len(env.threads.waiting) == 1
    env.threads.waiting.pop()()
    _record(env, 10, a=[62], b=[62])
    assert len(env.threads.waiting) == 1
    env.threads.waiting.pop()()
    assert [call.args[0] for call in env.measure.call_args_list] == [
        "rtsp://local/a",
        "rtsp://local/b",
    ]
    assert not env.monitor._measuring


def test_camera_removed_while_it_is_measured(env):
    """The late answer is dropped, and the next camera gets its turn."""
    _add_go2rtc(env, "a", "b", a=Measurement(25, 12), b=Measurement(25, 12))
    env.threads.waiting = []
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _record(env, 60, a=[62], b=[62])
    env.monitor.stop_camera("a")
    env.threads.waiting.pop()()
    _record(env, 10, b=[62])
    env.threads.waiting.pop()()
    assert env.monitor._trackers["b"].measured_at is not None


def test_no_second_connection_to_the_camera(env):
    """A recorder that does not use go2rtc is judged by its recording alone."""
    _add_go2rtc(env, "b", a=Measurement(25, 12))
    env.monitor.start_camera("a")
    _record(env, 120, a=[62])
    env.measure.assert_not_called()
    assert env.monitor.quality("a") is Quality.UNKNOWN
    _record(env, 200, a=[10, 70, 30])
    env.measure.assert_not_called()
    assert env.monitor.quality("a") is Quality.POOR


def test_video_that_arrives_but_is_not_saved(env):
    """The network is not blamed when this PC does not save the video."""
    _add_go2rtc(env, a=Measurement(25, 25))
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _record(env, 100, a=[125], b=[125])
    _record(env, 200, b=[125])
    assert env.monitor.summary() == {
        "judged": 2,
        "poor": ["a"],
        "not_saved": ["a"],
        "on_sub_stream": [],
        "reconnecting": [],
        "late": [],
        "cause": "saving",
    }
    assert env.monitor.summary({"b"})["not_saved"] == []


_PRINT_FRAMES = """
import time
print("#software: Lavf", flush=True)
print("#tb 0: 1/90000", flush=True)
for index in range(1000):
    print(f"0, {index * 3600}, {index * 3600}, 3600, {9000 + index}, 0x1", flush=True)
    time.sleep(0.02)
"""


@pytest.mark.parametrize(
    ("script", "camera_fps"),
    [
        pytest.param(_PRINT_FRAMES, 25, id="frames"),
        pytest.param("import time; time.sleep(60)", None, id="nothing_arrives"),
        pytest.param("print('0, 1'); print('#tb 0: 1/9')", None, id="stream_missing"),
    ],
)
def test_measure_stream(script, camera_fps):
    """The process is read while it runs, and never outlives the measurement."""
    started = []
    popen = sp.Popen

    def start(command, **kwargs):
        assert command[-1] == "pipe:1"
        assert "rtsp://local/a" in command
        started.append(popen([sys.executable, "-c", script], **kwargs))
        return started[0]

    before = time.monotonic()
    with (
        patch.object(stream_health.sp, "Popen", side_effect=start),
        patch.object(stream_health, "_CONNECT_SECONDS", 2.0),
    ):
        measurement = measure_stream("rtsp://local/a", seconds=1.0)
    assert time.monotonic() - before < 10
    assert started[0].poll() is not None
    if camera_fps is None:
        assert measurement is None
    else:
        assert measurement.camera_fps == pytest.approx(camera_fps)
        assert measurement.arrival_fps > 15


def _streams(connection, received):
    return {"a": {"producers": [{"id": connection, "bytes_recv": received}]}}


def test_traffic_and_reconnects(env):
    """The received data gives a rate; a new connection is noticed."""
    env.vis.data["go2rtc"] = SimpleNamespace(is_running=True)
    env.monitor.start_camera("a")
    tracker = env.monitor._trackers["a"]
    tracker.add_reconnect = MagicMock()
    answers = [
        _streams(1, 0),
        _streams(1, 2_500_000),
        _streams(2, 100),
        {"a": {"producers": [{"url": "x"}]}},
        ["unexpected"],
    ]
    env.get.side_effect = None
    for expected in (0, 0, 1, 2, 2):
        env.get.return_value.json.return_value = answers.pop(0)
        env.monitor._measure_traffic()
        assert tracker.add_reconnect.call_count == expected
        if expected == 0 and env.now[0]:
            assert env.monitor.camera_details("a")["receive_mbps"] == 2.0
        env.now[0] += 10
    env.get.side_effect = stream_health.requests.ConnectionError
    env.monitor._measure_traffic()


def test_notices_that_a_camera_sends_nothing(env):
    """Within seconds, and only as long as go2rtc can be asked."""
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    _add_go2rtc(env, "a", "b")
    streams = env.get.return_value.json.return_value

    def listen(seconds, *growing):
        end = env.now[0] + seconds
        while env.now[0] < end:
            env.now[0] += 2
            for name in growing:
                streams[name]["producers"][0]["bytes_recv"] += 1000
            env.monitor.listen()

    listen(20, "a", "b")
    listen(8, "b")
    assert env.monitor.arrival("a").silent_since is None
    listen(4, "b")
    assert env.monitor.arrival("a").silent_since == 20
    assert env.monitor.arrival("b").silent_since is None
    streams["a"] = {"producers": [{"url": "rtsp://a"}]}
    listen(30, "b")
    assert env.monitor.arrival("a").silent_since == 20
    env.vis.data["go2rtc"].is_running = False
    listen(2)
    assert env.monitor.arrival("a").silent_since is None


def test_unplugged_camera_is_no_proof_of_a_slow_network(env):
    """It is offline. Only the other one loses video, so only that is the reason."""
    env.monitor.start_camera("a")
    env.monitor.start_camera("b")
    measured = Measurement(25.0, 25.0)
    _add_go2rtc(env, "a", "b", a=measured, b=measured)
    streams = env.get.return_value.json.return_value

    def record(seconds, *growing, **frames):
        for _ in range(0, seconds, 5):
            for name in growing:
                streams[name]["producers"][0]["bytes_recv"] += 1000
            env.monitor.listen()
            _record(env, 5, **frames)

    record(120, "a", "b", a=[125], b=[125])
    record(200, "b", b=[60])
    assert env.monitor.quality("a") is Quality.POOR
    summary = env.monitor.summary()
    assert summary["poor"] == ["b"]
    assert summary["cause"] != "network"
    # Back again, and the others are fine
    record(60, "a", "b", a=[125], b=[125])
    assert "a" not in env.monitor.summary()["poor"]
    record(300, "a", "b", a=[125], b=[125])
    # It really loses video now
    record(200, "a", "b", a=[60], b=[125])
    assert env.monitor.summary()["poor"] == ["a"]


def test_sound_without_a_picture_restarts_only_that_recorder(env):
    """Sound alone is not a recording. The pauses between the attempts grow."""
    env.cameras["c"] = _camera("10.0.0.3")
    for camera in env.cameras.values():
        camera.restart_recorder = MagicMock()
        camera.can_record_sub_stream = False
    _add_go2rtc(env, "a", "b", "c", a=Measurement(25, 25), c=None)
    for name in env.cameras:
        env.monitor.start_camera(name)

    restarted_at = []
    for _ in range(120):
        env.now[0] += 5
        calls = env.cameras["a"].restart_recorder.call_count
        env.monitor.record_piece("a", env.now[0], 5, 0)
        env.monitor.record_piece("b", env.now[0], 5, 125)
        env.monitor.record_piece("c", env.now[0], 5, None)
        if env.cameras["a"].restart_recorder.call_count > calls:
            restarted_at.append(env.now[0])
        env.monitor.check()
    assert restarted_at == [15, 45, 105, 225, 465]
    env.cameras["b"].restart_recorder.assert_not_called()
    env.cameras["c"].restart_recorder.assert_not_called()

    summary = env.monitor.summary()
    assert summary["not_saved"] == ["a"]
    assert summary["poor"] == ["a"]
    assert env.monitor.arrival("a").saved_at is None

    # With a picture it starts from the beginning
    env.monitor.record_piece("a", env.now[0], 5, 125)
    assert env.monitor.arrival("a").saved_at is not None
    calls = env.cameras["a"].restart_recorder.call_count
    for _ in range(3):
        env.monitor.record_piece("a", env.now[0], 5, 0)
    assert env.cameras["a"].restart_recorder.call_count == calls + 1


def test_piece_without_a_picture_of_an_unknown_camera(env):
    """The last piece can arrive after the camera was removed."""
    for _ in range(5):
        env.monitor.record_piece("removed", 0, 5, 0)
    env.monitor.start_camera("a")
    del env.cameras["a"]
    for _ in range(5):
        env.monitor.record_piece("a", 0, 5, 0)


def test_without_go2rtc(env):
    """The recordings are judged without go2rtc too."""
    env.monitor.start_camera("a")
    _record(env, 120, a=[125])
    env.get.assert_not_called()
    assert env.monitor.quality("a") is Quality.OK


def test_one_monitor_per_instance():
    """Every TNS instance has its own monitor."""
    first, second = MagicMock(data={}), MagicMock(data={})
    assert get_stream_health_monitor(first) is get_stream_health_monitor(first)
    assert get_stream_health_monitor(first) is not get_stream_health_monitor(second)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is required")
def test_count_frames_of_real_segments(tmp_path):
    """The frames of a segment written by FFmpeg are counted, without the audio."""
    sp.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=s=160x120:r=10"]
        + ["-f", "lavfi", "-i", "sine", "-t", "4", "-c:v", "libx264", "-g", "20"]
        + ["-pix_fmt", "yuv420p", "-c:a", "aac", "-f", "hls", "-hls_time", "2"]
        + ["-hls_segment_type", "fmp4", "-hls_fmp4_init_filename", "init.mp4"]
        + ["-hls_segment_filename", "%d.m4s", "index.m3u8"],
        cwd=tmp_path,
        check=True,
    )
    track_id = read_video_track_id(str(tmp_path / "init.mp4"))
    assert track_id is not None
    assert count_fragment_frames(str(tmp_path / "0.m4s"), track_id) == 20
    work = FragmenterWork("a", str(tmp_path), "", None, None)
    assert work._count_frames("1.m4s") == 20
    (tmp_path / "2.m4s").write_bytes(b"broken")
    assert work._count_frames("2.m4s") is None
    assert work._count_frames("missing.m4s") is None


def test_count_frames_of_a_piece_with_only_sound(tmp_path):
    """No picture is known to be missing, a damaged header tells nothing."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("FFmpeg is not installed")
    sp.run(
        [ffmpeg, "-v", "error", "-f", "lavfi", "-i", "sine=duration=4"]
        + ["-c:a", "aac", "-f", "hls", "-hls_segment_type", "fmp4", "-hls_time", "2"]
        + ["-hls_fmp4_init_filename", "init.mp4"]
        + ["-hls_segment_filename", "piece%d.m4s", "sound.m3u8"],
        cwd=tmp_path,
        check=True,
    )
    work = FragmenterWork.__new__(FragmenterWork)
    work._logger = MagicMock()
    work.temp_segments_folder = str(tmp_path)
    work._header_of = lambda _file: str(tmp_path / "init.mp4")  # type: ignore[method-assign]
    assert work._count_frames("piece0.m4s") == 0
    (tmp_path / "init.mp4").write_bytes(b"\0" * 40)
    assert work._count_frames("piece0.m4s") is None


@pytest.mark.parametrize(
    ("path", "cause"),
    [
        (None, "network"),
        (Path(PathState.UNKNOWN, True), "network"),
        (Path(PathState.FINE, True), "behind_router"),
        (Path(PathState.INTERRUPTED, True), "wifi_interrupted"),
        (Path(PathState.INTERRUPTED, False), "network"),
        (Path(PathState.SLOW, True), "network"),
    ],
)
def test_network_of_this_pc_is_looked_at(env, path, cause):
    """It is only blamed when its first station answers late."""
    env.look.return_value = path
    for name in ("a", "b"):
        env.monitor.start_camera(name)
    _record(env, 400, a=[125], b=[125])
    env.look.assert_not_called()
    _record(env, 300, a=[10, 70, 30], b=[10, 70, 30])
    assert env.monitor.summary()["cause"] == cause
    looked = env.look.call_count
    assert 1 <= looked <= 4
    assert env.look.call_args.args[0] in ("10.0.0.1", "10.0.0.2")


def test_no_other_stream_while_the_way_is_looked_at(env):
    """If the Wi-Fi is interrupted, less detail would not help."""
    for name in ("a", "b"):
        env.monitor.start_camera(name)
    _record(env, 400, a=[125], b=[125])
    env.threads.waiting = []
    with patch.object(env.monitor, "_switch_next") as switch:
        _record(env, 200, a=[10, 70, 30], b=[10, 70, 30])
        assert env.monitor.summary()["poor"] == ["a", "b"]
        while_looking = switch.call_count
        _record(env, 60, a=[10, 70, 30], b=[10, 70, 30])
        assert switch.call_count == while_looking
        env.look.return_value = Path(PathState.SLOW, True)
        for work in env.threads.waiting:
            work()
        _record(env, 10, a=[10, 70, 30], b=[10, 70, 30])
        assert switch.call_count == while_looking + 2


def test_late_video_and_lost_connections_are_told_apart(env):
    """Late is not lost, and a connection that breaks is not a slow one."""
    _add_go2rtc(env, "a", "b", b=Measurement(25.0, 10.0))
    streams = env.get.return_value.json.return_value
    for name in ("a", "b"):
        env.monitor.start_camera(name)

    def listen(seconds, *arrives):
        for _ in range(seconds // 2):
            env.now[0] += 2
            for name in arrives:
                streams[name]["producers"][0]["bytes_recv"] += 1000
            env.monitor.listen()

    listen(10, "a", "b")
    for _ in range(3):
        listen(8, "b")
        listen(6, "a", "b")
    summary = env.monitor.summary()
    assert summary["late"] == ["a"]
    assert summary["poor"] == summary["reconnecting"] == []
    assert env.monitor.summary({"b"})["late"] == []

    _record(env, 400, a=[125], b=[125])
    for index in range(40):
        streams["b"]["producers"][0]["id"] = 100 + index
        _record(env, 5, a=[125], b=[(10, 70, 30)[index % 3]])
    summary = env.monitor.summary()
    assert (summary["poor"], summary["reconnecting"]) == (["b"], ["b"])
