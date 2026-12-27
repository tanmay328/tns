"""Simulate hours at a site whose connection is too slow for all main streams.

Monitor, trackers, diagnosis and the choice of the next camera are the real ones. Only
the cameras, go2rtc and the clock are made up.
"""

import itertools
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from tns.domains.camera import stream_health
from tns.domains.camera.stream_health import StreamHealthMonitor
from tns.helpers.go2rtc_streams import make_substream_id
from tns.helpers.stream_health import Measurement, Quality

SETTINGS = "tns.helpers.recording_config.get_slow_network_settings"
MAIN_FPS = 25
SUB_FPS = 10


class _Camera:
    def __init__(self, identifier, host, main_mbps, sub_mbps):
        self.identifier = identifier
        self.config = {"host": host}
        self.stream = SimpleNamespace(
            mainstream=SimpleNamespace(fps=MAIN_FPS),
            recorded_stream=SimpleNamespace(fps=SUB_FPS),
        )
        self.can_record_sub_stream = True
        self.records_sub_stream = False
        self.mbps = {False: main_mbps, True: sub_mbps}
        self.online = True
        self.sub_stream_works = True

    def record_sub_stream(self, enabled):
        """Take over what the monitor decided."""
        assert enabled != self.records_sub_stream
        self.records_sub_stream = enabled

    @property
    def sends(self):
        """Return if anything comes from the recorded stream."""
        return self.online and (self.sub_stream_works or not self.records_sub_stream)

    @property
    def needs(self):
        """Return the Mbps of the recorded stream."""
        return self.mbps[self.records_sub_stream] if self.sends else 0.0


class _InlineThread:
    def __init__(self, target, args=(), **_kwargs):
        self._target, self._args = target, args

    def start(self):
        """Do the work of the thread at once."""
        self._target(*self._args)


class _Site:
    """Cameras that share one connection with a limit in Mbps."""

    def __init__(self, limit):
        self.limit = limit
        self.now = 1000.0
        self.cameras = {}
        self.settings = {"action": "sub_stream", "full_quality": []}
        self.switches = []
        self.lossy_seconds = 0
        self.causes = set()
        self._received = {}
        vis = MagicMock()
        vis.data = {
            "go2rtc": SimpleNamespace(
                is_running=True, get_restream_rtsp_url=lambda name: name
            )
        }
        vis.get_registered_identifiers.side_effect = lambda _domain: self.cameras
        self.monitor = StreamHealthMonitor(vis, clock=lambda: self.now)
        self.monitor._cpu_percent = lambda: 10.0

    def add(self, identifier, host, main_mbps=2.0, sub_mbps=0.4):
        """Add a camera that records its main stream."""
        camera = _Camera(identifier, host, main_mbps, sub_mbps)
        self.cameras[identifier] = camera
        self.monitor.start_camera(identifier)
        return camera

    @property
    def share(self):
        """Return how much of the video gets through."""
        needed = sum(camera.needs for camera in self.cameras.values())
        return min(1.0, self.limit / needed) if needed else 1.0

    @property
    def on_sub_stream(self):
        """Return the cameras that record their sub stream."""
        return {name for name, cam in self.cameras.items() if cam.records_sub_stream}

    def _measure(self, name):
        camera = self.cameras[name.removesuffix("__sub")]
        fps = SUB_FPS if name.endswith("__sub") else MAIN_FPS
        return Measurement(fps, fps * self.share) if camera.sends else None

    def _streams(self):
        return {
            name: {"producers": [{"id": 1, "bytes_recv": received}]}
            for name, received in self._received.items()
        }

    def run(self, seconds):
        """Let time pass while everybody records pieces of five seconds."""
        with (
            patch.object(stream_health.threading, "Thread", _InlineThread),
            patch.object(stream_health, "measure_stream", self._measure),
            patch.object(stream_health, "look_at_path", return_value=None),
            patch.object(stream_health.requests, "get") as get,
            patch(SETTINGS, lambda _vis: self.settings),
        ):
            get.return_value.json = self._streams
            for _ in range(round(seconds / 5)):
                self.now += 5
                self._step()

    def _step(self):
        share = self.share
        if share < 0.9:
            self.lossy_seconds += 5
        for identifier, camera in self.cameras.items():
            if not camera.sends:
                continue
            on_sub = camera.records_sub_stream
            fps = SUB_FPS if on_sub else MAIN_FPS
            self.monitor.record_piece(
                identifier, self.now - 5, 5.0, round(fps * 5 * share), sub_stream=on_sub
            )
            name = make_substream_id(identifier) if on_sub else identifier
            received = camera.needs * share * 5e6 / 8
            self._received[name] = self._received.get(name, 0) + received
        before = self.on_sub_stream
        self.monitor.check()
        self.causes.add(self.monitor.summary()["cause"])
        for identifier in before ^ self.on_sub_stream:
            self.switches.append(
                (self.now, identifier, identifier in self.on_sub_stream)
            )

    @property
    def poor(self):
        """Return the cameras that are reported to lose video."""
        return self.monitor.summary()["poor"]


@pytest.fixture(name="site")
def site_fixture():
    """Return 16 cameras that need 32 Mbps, twelve of them behind a recorder."""
    site = _Site(limit=20)
    for index in range(16):
        host = "10.0.0.1" if index < 12 else f"10.0.0.{index}"
        site.add(f"cam{index}", host)
    return site


def _gaps(switches):
    times = [at for at, _identifier, _to_sub in switches]
    return [later - earlier for earlier, later in itertools.pairwise(times)]


def test_only_as_many_cameras_as_needed_give_up_quality(site):
    """Each one frees 1.6 Mbps, so seven of them bring 32 Mbps down to 20.8."""
    site.run(1200)
    assert not site.poor
    assert site.share >= 0.9
    assert len(site.on_sub_stream) == 7
    assert [to_sub for _at, _identifier, to_sub in site.switches] == [True] * 7
    assert min(_gaps(site.switches)) >= 90
    summary = site.monitor.summary()
    assert summary["on_sub_stream"] == sorted(site.on_sub_stream)
    # This PC and the cameras are never accused with certainty
    assert site.causes <= {None, "network", "host_or_network", "camera_or_network"}


def test_all_return_after_the_network_has_recovered(site):
    """One at a time, and nothing is lost on the way back."""
    site.run(1800)
    switched = len(site.on_sub_stream)
    site.limit = 100
    site.lossy_seconds = 0
    site.switches.clear()
    site.run(3600)
    assert not site.on_sub_stream
    assert len(site.switches) == switched
    assert site.lossy_seconds == 0
    assert min(_gaps(site.switches)) >= 210


def test_network_that_stays_slow(site):
    """Tries to return get rare, so they do no harm in the long run."""
    site.run(1800)
    site.lossy_seconds = 0
    site.switches.clear()
    site.run(8 * 3600)
    returns = [switch for switch in site.switches if not switch[2]]
    assert 1 <= len(returns) <= 8
    assert site.lossy_seconds < 0.05 * 8 * 3600
    assert not site.poor


def test_warning_only_is_the_default_behaviour(site):
    """Nothing is switched unless the user wants it."""
    site.settings["action"] = "warn"
    site.run(1800)
    assert len(site.poor) == 16
    assert not site.switches


def test_setting_is_switched_off(site):
    """All cameras go back to their main stream within a minute."""
    site.run(1800)
    assert site.on_sub_stream
    site.settings["action"] = "warn"
    site.run(60)
    assert not site.on_sub_stream


def test_cameras_with_always_full_quality(site):
    """The others give up more instead."""
    chosen = {"cam0", "cam13"}
    site.settings["full_quality"] = sorted(chosen)
    site.run(3600)
    assert not site.poor
    assert not chosen & site.on_sub_stream
    assert not chosen & {identifier for _at, identifier, _to_sub in site.switches}


def test_dead_sub_stream(site):
    """The camera records its main stream again within a minute."""
    for name in ("cam0", "cam1"):
        site.cameras[name].sub_stream_works = False
    site.run(3600)
    assert not site.poor
    assert not {"cam0", "cam1"} & site.on_sub_stream
    for name in ("cam0", "cam1"):
        times = [at for at, identifier, _to_sub in site.switches if identifier == name]
        assert len(times) in (0, 2)
        assert times == [] or times[1] - times[0] <= 60


def test_interrupted_network(site):
    """A router that restarts does not undo what has been learned."""
    site.run(1800)
    switched = site.on_sub_stream
    site.switches.clear()
    for camera in site.cameras.values():
        camera.online = False
    site.run(120)
    for camera in site.cameras.values():
        camera.online = True
    site.run(300)
    assert site.on_sub_stream == switched
    assert not site.switches
    assert not site.poor


def test_single_bad_camera():
    """Only the camera with the bad connection is touched, and later returns."""
    site = _Site(limit=100)
    for index in range(4):
        site.add(f"cam{index}", f"10.0.0.{index}")
    bad = _Site(limit=0.5)
    camera = bad.add("far", "10.0.0.9")
    bad.monitor = site.monitor
    # Its own slow connection, watched by the same monitor
    site.cameras["far"] = camera
    site.monitor.start_camera("far")
    camera.mbps = {False: 0.0, True: 0.0}
    slow = [True]

    def record(seconds):
        for _ in range(round(seconds / 5)):
            on_sub = camera.records_sub_stream
            share = 0.4 if slow[0] and not on_sub else 1.0
            fps = SUB_FPS if on_sub else MAIN_FPS
            camera.online = False
            site.monitor.record_piece(
                "far", site.now, 5.0, round(fps * 5 * share), sub_stream=on_sub
            )
            site._received["far__sub" if on_sub else "far"] = site.now * 1e5
            site._measure = lambda name, share=share: Measurement(
                SUB_FPS if name.endswith("__sub") else MAIN_FPS,
                (SUB_FPS if name.endswith("__sub") else MAIN_FPS) * share,
            )
            site.run(5)

    record(300)
    assert site.on_sub_stream == {"far"}
    slow[0] = False
    record(900)
    assert not site.on_sub_stream
    assert [identifier for _at, identifier, _to_sub in site.switches] == ["far", "far"]


def test_camera_that_is_edited_starts_with_its_main_stream(site):
    """It is a new camera for TNS then, and is judged from scratch."""
    site.run(1800)
    name = min(site.on_sub_stream)
    site.monitor.stop_camera(name)
    del site.cameras[name]
    site.run(30)
    assert name not in site.monitor.summary()["on_sub_stream"]
    site.add(name, "10.0.0.1")
    site.run(30)
    assert name not in site.monitor.summary()["on_sub_stream"]
    assert site.monitor.camera_details(name)["records_sub_stream"] is False
    site.run(3600)
    assert not site.poor


def test_late_answers_of_the_other_stream_do_not_count():
    """A piece or a measurement from before a switch says nothing about now."""
    site = _Site(limit=100)
    camera = site.add("a", "10.0.0.1")
    site.run(120)
    assert site.monitor.quality("a") is Quality.OK
    camera.records_sub_stream = True
    site.run(10)
    assert site.monitor.quality("a") is Quality.UNKNOWN
    tracker = site.monitor._trackers["a"]
    site.monitor.record_piece("a", site.now, 5.0, 1)
    assert len(tracker._pieces) == 1

    def switch_back(_name):
        camera.records_sub_stream = False
        site.monitor._notice_switched_streams(site.cameras, site.now)
        return Measurement(SUB_FPS, SUB_FPS)

    with (
        patch.object(stream_health, "measure_stream", switch_back),
        patch.object(stream_health, "look_at_path", return_value=None),
        patch.object(stream_health.threading, "Thread", MagicMock()),
    ):
        site.monitor._measure("a")
    assert site.monitor._trackers["a"].measured_at is None
