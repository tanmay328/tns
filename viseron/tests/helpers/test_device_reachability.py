"""Tests for asking a camera or recorder whether it is there."""

from __future__ import annotations

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

from tns.components.ffmpeg.stream import FFprobe
from tns.exceptions import DeviceUnreachable, FFprobeError, FFprobeTimeout
from tns.helpers import device_reachability
from tns.helpers.device_reachability import (
    ANSWER_IS_FRESH_FOR,
    SLOW_FAILURE_AFTER,
    SLOW_SO_FAR_AFTER,
    TURN_DOWN_AGAIN_AFTER,
    Device,
    get_device,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

RECORDER = "192.0.2.10"
CAMERA = "192.0.2.20"


@pytest.fixture(autouse=True)
def _no_known_devices() -> Iterator[None]:
    with patch.dict(device_reachability._DEVICES, clear=True):
        yield


class FakeNetwork:
    """Devices that are switched on or off."""

    def __init__(self) -> None:
        self.on: set[str] = set()
        self.asked: list[str] = []
        self.takes = 0.0

    def connect(self, address: tuple[str, int], timeout: float) -> Any:
        """Stand in for socket.create_connection."""
        assert timeout <= 5
        self.asked.append(address[0])
        time.sleep(self.takes)
        if address[0] not in self.on:
            raise TimeoutError("timed out")
        return MagicMock()


@pytest.fixture(name="network")
def _network() -> Iterator[FakeNetwork]:
    network = FakeNetwork()
    with patch.object(socket, "create_connection", network.connect):
        yield network


def _ffprobe(identifier: str) -> FFprobe:
    return FFprobe({"host": RECORDER}, identifier, 1)


def _check(host: str, identifier: str, source: str | None = None) -> str:
    """Check one stream and tell how it ended."""
    url = source or f"rtsp://user:p%40ss@{host}:554/{identifier}"
    try:
        _ffprobe(identifier).run_ffprobe(url, {})
    except DeviceUnreachable as error:
        return str(error)
    except (FFprobeError, FFprobeTimeout):
        return "failed"
    return "works"


@pytest.mark.parametrize("channels", [0, 1, 13, 40])
def test_channels_of_a_recorder_ask_only_once(
    network: FakeNetwork, channels: int
) -> None:
    """All channels of a recorder that is off fail with one question."""
    network.takes = 0.1
    with (
        patch.object(FFprobe, "_run_ffprobe") as run,
        ThreadPoolExecutor(max_workers=max(channels, 1)) as pool,
    ):
        results = list(pool.map(lambda i: _check(RECORDER, f"ch{i}"), range(channels)))
    assert results == ["Camera does not answer"] * channels
    assert len(network.asked) == min(channels, 1)
    run.assert_not_called()


@pytest.mark.parametrize(("on", "off"), [(CAMERA, RECORDER), (RECORDER, CAMERA)])
def test_devices_do_not_wait_for_each_other(
    network: FakeNetwork, on: str, off: str
) -> None:
    """A device that is off changes nothing for the others."""
    network.on = {on}
    with patch.object(FFprobe, "_run_ffprobe", return_value={}):
        assert _check(off, "a") == "Camera does not answer"
        assert _check(on, "b") == "works"


def test_a_slow_question_does_not_hold_up_another_device() -> None:
    """While one device is asked, others are not blocked."""
    asked, go_on = threading.Event(), threading.Event()

    def connect(address: tuple[str, int], timeout: float) -> Any:
        if address[0] == RECORDER:
            asked.set()
            assert go_on.wait(timeout)
        return MagicMock()

    with (
        patch.object(socket, "create_connection", connect),
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        slow = pool.submit(Device(RECORDER, 554).answers)
        assert asked.wait(5)
        assert Device(CAMERA, 554).answers()
        go_on.set()
        assert slow.result(5)


def test_a_device_that_is_back_is_noticed(network: FakeNetwork) -> None:
    """The answer is kept for moments only."""
    now = 1000.0
    with patch.object(device_reachability.time, "monotonic", lambda: now):
        device = Device(RECORDER, 554)
        assert not device.answers()
        network.on = {RECORDER}
        assert not device.answers()
        now += ANSWER_IS_FRESH_FOR + 0.1
        assert device.answers()


def test_the_source_is_asked_and_not_go2rtc(network: FakeNetwork) -> None:
    """The restream on this PC says nothing about the camera."""
    with patch.object(FFprobe, "_run_ffprobe"), pytest.raises(DeviceUnreachable):
        _ffprobe("a").run_ffprobe(
            "rtsp://127.0.0.1:8554/a", {}, source_url=f"rtsp://{RECORDER}:554/a"
        )
    assert network.asked == [RECORDER]


@pytest.mark.parametrize(
    ("url", "asked"),
    [
        ("rtsp://192.0.2.1:554/a", True),
        ("rtmp://192.0.2.1:1935/a", True),
        ("http://192.0.2.1:80/video.mjpg", True),
        ("rtsp://[2001:db8::1]:554/a", True),
        ("rtsp://user:p%40ss%3A@192.0.2.1:554/a", True),
        ("udp://192.0.2.1:5000", False),
        ("srt://192.0.2.1:5000", False),
        ("rtsp://192.0.2.1/a", False),
        ("rtsp://192.0.2.1:none/a", False),
        ("/recordings/file.mp4", False),
        ("", False),
    ],
)
def test_only_streams_with_a_connection_are_asked(url: str, asked: bool) -> None:
    """Whatever can not be asked goes straight to FFprobe."""
    assert (get_device(url) is not None) is asked


def test_a_stream_that_can_not_be_asked_is_checked(network: FakeNetwork) -> None:
    """Other stream types work as before."""
    with patch.object(FFprobe, "_run_ffprobe", return_value={}):
        assert _check("", "a", "udp://192.0.2.1:5000") == "works"
    assert not network.asked


def test_ports_on_one_address_are_devices_of_their_own() -> None:
    """Behind one router, each port can be another camera."""
    first = get_device("rtsp://192.0.2.1:554/a")
    assert first is get_device("rtsp://x:y@192.0.2.1:554/b")
    assert first is not get_device("rtsp://192.0.2.1:555/a")


def _checked(device: Device, channel: str, *, worked: bool, seconds: float) -> None:
    """Check a stream that takes some time."""
    now = time.monotonic()
    moments = iter([now - seconds, now])
    with (
        patch.object(device_reachability.time, "monotonic", lambda: next(moments)),
        suppress(FFprobeTimeout),
        device.checking(channel),
    ):
        if not worked:
            raise FFprobeTimeout(15)


class TestSilentRecorder:
    """A recorder that accepts connections and delivers nothing."""

    def test_waiting_channels_step_back_once(self) -> None:
        """Afterwards everyone is checked, so a working channel gets its turn."""
        device = Device(RECORDER, 554)
        for channel in ("ch1", "ch2", "ch3"):
            assert not device.turns_down("ch4")
            _checked(device, channel, worked=False, seconds=15)
        assert device.turns_down("ch4")
        assert device.turns_down("ch1")
        assert not device.turns_down("ch4")
        assert not device.turns_down("ch1")

    def test_channels_without_an_answer_so_far_count(self) -> None:
        """The first one to end must not hand its place on in vain."""
        now = 1000.0
        with patch.object(device_reachability.time, "monotonic", lambda: now):
            device = Device(RECORDER, 554)
            with device.checking("ch1"), device.checking("ch2"):
                with suppress(FFprobeTimeout), device.checking("ch3"):
                    now += SLOW_SO_FAR_AFTER - 1
                    raise FFprobeTimeout(15)
                assert not device.turns_down("ch4")
                now += 1
                assert device.turns_down("ch4")

    def test_nobody_waits_for_a_place_at_a_silent_recorder(
        self, network: FakeNetwork
    ) -> None:
        """Channels step back even while all places are taken."""
        network.on = {RECORDER}
        device = get_device(f"rtsp://{RECORDER}:554/a")
        assert device is not None
        for channel in ("ch1", "ch2", "ch3"):
            _checked(device, channel, worked=False, seconds=15)
        with patch(
            "tns.components.ffmpeg.stream.acquire_host_slot",
            side_effect=AssertionError("waited for a place"),
        ):
            assert _check(RECORDER, "ch4") == "Camera answers but sends no video"

    def test_one_empty_channel_is_not_a_silent_recorder(self) -> None:
        """The same channel counts once, however often it fails."""
        device = Device(RECORDER, 554)
        for _ in range(10):
            _checked(device, "ch1", worked=False, seconds=15)
        assert not device.turns_down("ch2")

    def test_channels_that_are_refused_do_not_count(self) -> None:
        """A quick "no" holds up nobody."""
        device = Device(RECORDER, 554)
        for number in range(10):
            _checked(
                device, f"ch{number}", worked=False, seconds=SLOW_FAILURE_AFTER - 1
            )
        assert not device.turns_down("ch11")

    def test_one_working_channel_ends_it(self) -> None:
        """A recorder that delivers is not silent."""
        device = Device(RECORDER, 554)
        for channel in ("ch1", "ch2", "ch3"):
            _checked(device, channel, worked=False, seconds=15)
        _checked(device, "ch4", worked=True, seconds=2)
        assert not device.turns_down("ch5")

    def test_old_failures_are_forgotten(self) -> None:
        """What happened minutes ago does not count."""
        now = 1000.0
        with patch.object(device_reachability.time, "monotonic", lambda: now):
            device = Device(RECORDER, 554)
            for channel in ("ch1", "ch2", "ch3"):
                _checked(device, channel, worked=False, seconds=15)
            now += TURN_DOWN_AGAIN_AFTER
            assert not device.turns_down("ch4")

    def test_a_working_channel_among_empty_ones_is_found(
        self, network: FakeNetwork
    ) -> None:
        """Every channel is tried within two rounds."""
        network.on = {RECORDER}

        def run(self: FFprobe, *_args: Any) -> dict[str, Any]:
            if self._camera_identifier == "ch13":
                return {}
            time.sleep(0.05)
            raise FFprobeTimeout(15)

        channels = [f"ch{number}" for number in range(1, 14)]
        with (
            patch.object(FFprobe, "_run_ffprobe", run),
            patch.object(device_reachability, "SLOW_FAILURE_AFTER", 0.04),
        ):
            first = {channel: _check(RECORDER, channel) for channel in channels}
            assert first["ch13"] == "Camera answers but sends no video"
            assert _check(RECORDER, "ch13") == "works"


@pytest.mark.usefixtures("network")
@pytest.mark.parametrize(
    ("source", "message"),
    [
        ({}, "Camera does not answer"),
        ({"source_type": "camera"}, "Camera does not answer"),
        ({"source_type": "nvr", "nvr_name": None}, "Recorder does not answer"),
        ({"source_type": "nvr", "nvr_name": "Gate"}, "Recorder Gate does not answer"),
    ],
)
def test_the_message_names_the_device_and_not_its_address(
    source: dict[str, Any], message: str
) -> None:
    """Users who may not see addresses can read this message."""
    with patch(
        "tns.components.ffmpeg.stream.load_camera_sources", return_value={"a": source}
    ):
        assert _check(RECORDER, "a") == message
