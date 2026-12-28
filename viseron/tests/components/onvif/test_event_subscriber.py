"""Tests for listening to devices that are quiet, absent or drop out."""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

from tns.components.onvif import events
from tns.components.onvif.events import (
    HostPullPointSubscriber,
    channel_candidates_from_token,
    extract_channel_index_from_rtsp_path,
)
from tns.components.onvif.motion_detector import ONVIFMotionDetector

from tests.common import MockCamera

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tests.conftest import MockTNS

MODULE = "tns.components.onvif.events"


def _motion(token: str, state: str = "true") -> dict[str, Any]:
    return {
        "Topic": "tns1:VideoSource/MotionAlarm",
        "Message": {
            "Source": {"SimpleItem": [{"Name": "Source", "Value": token}]},
            "Data": {"SimpleItem": [{"Name": "State", "Value": state}]},
        },
    }


class FakeDevice:
    """A recorder whose events and faults the test decides."""

    def __init__(self) -> None:
        self.subscriptions = 0
        self.queue: list[dict[str, Any]] = []
        self.greeting: list[dict[str, Any]] = []
        self.refuses = False
        self.breaks = False

    def client(self) -> Any:
        """Return an ONVIF client connected to this device."""
        if self.refuses:
            raise ConnectionResetError("reset")
        service = SimpleNamespace(CreatePullPointSubscription=self._subscribe)
        pullpoint = SimpleNamespace(
            PullMessages=self._pull, Unsubscribe=lambda: None
        )
        return SimpleNamespace(
            events=lambda: service, pullpoint=lambda _reference: pullpoint
        )

    def _subscribe(self, **_kwargs: Any) -> str:
        self.subscriptions += 1
        self.queue.extend(self.greeting)
        return "reference"

    def _pull(self, **_kwargs: Any) -> dict[str, Any]:
        time.sleep(0.01)
        if self.breaks:
            raise TimeoutError("gone")
        messages, self.queue = self.queue, []
        return {"NotificationMessage": messages}


def _wait_for(predicate: Callable[[], Any], timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "did not happen in time"
        time.sleep(0.01)


@pytest.fixture(name="short_waits", autouse=True)
def fixture_short_waits() -> Iterator[None]:
    """Turn minutes into tenths of a second."""
    with (
        patch(f"{MODULE}._STALE_SUBSCRIPTION_SECONDS", 0.2),
        patch(f"{MODULE}._GREETING_SECONDS", 0.1),
        patch(f"{MODULE}._NEVER_HEARD_SECONDS", 0.5),
        patch(f"{MODULE}._SILENT_CHANNEL_SECONDS", 1.0),
        patch(f"{MODULE}._QUICK_RETRY_SECONDS", 0.05),
        patch(f"{MODULE}._RETRY_SECONDS", 0.05),
        patch(f"{MODULE}._MAX_RETRY_SECONDS", 0.2),
    ):
        yield


@pytest.fixture(name="device")
def fixture_device() -> FakeDevice:
    """Return a fake device."""
    return FakeDevice()


@pytest.fixture(name="subscriber")
def fixture_subscriber(device: FakeDevice) -> Iterator[HostPullPointSubscriber]:
    """Return a subscriber of the fake device."""
    subscriber = HostPullPointSubscriber(
        host="192.0.2.10",
        port=80,
        username="",
        password_digest="",
        client_factory=device.client,
    )
    yield subscriber
    subscriber.stop()


def _add(subscriber: HostPullPointSubscriber, channel: int) -> tuple[Any, Any]:
    on_motion, on_silent = MagicMock(), MagicMock()
    subscriber.register_camera(
        f"cam{channel}", on_motion, on_silent, channel_index=channel
    )
    return on_motion, on_silent


def test_a_quiet_camera_is_not_faulty(
    device: FakeDevice, subscriber: HostPullPointSubscriber
) -> None:
    """After one event, silence only opens a new subscription now and then."""
    on_motion, on_silent = _add(subscriber, 1)
    device.queue.append(_motion("VideoSource_1", "false"))
    subscriber.start()
    _wait_for(lambda: device.subscriptions >= 6)
    on_silent.assert_not_called()

    device.queue.append(_motion("VideoSource_1"))
    _wait_for(lambda: on_motion.call_args.args == (True,))


def test_pc_stands_in_until_the_first_event(
    device: FakeDevice, subscriber: HostPullPointSubscriber
) -> None:
    """A device that never reports anything is still listened to."""
    on_motion, on_silent = _add(subscriber, 1)
    subscriber.start()
    _wait_for(lambda: on_silent.called)
    subscriptions = device.subscriptions
    _wait_for(lambda: device.subscriptions > subscriptions)
    on_silent.assert_called_once()

    device.queue.append(_motion("VideoSource_1"))
    _wait_for(lambda: on_motion.called)


def test_only_the_channel_without_events_is_analysed(
    device: FakeDevice, subscriber: HostPullPointSubscriber
) -> None:
    """One channel without motion detection does not change the others."""
    _, reporting = _add(subscriber, 1)
    _, never = _add(subscriber, 2)
    device.greeting = [_motion("VideoSource_1", "false")]
    subscriber.start()
    _wait_for(lambda: never.called)
    reporting.assert_not_called()


def test_a_device_that_stops_greeting_is_noticed(
    device: FakeDevice, subscriber: HostPullPointSubscriber
) -> None:
    """A recorder may keep answering although it no longer sends events."""
    _, on_silent = _add(subscriber, 1)
    device.greeting = [_motion("VideoSource_1", "false")]
    subscriber.start()
    _wait_for(lambda: device.subscriptions >= 5)
    on_silent.assert_not_called()

    device.greeting = []
    _wait_for(lambda: on_silent.called)


def test_listening_goes_on_after_the_device_was_off(
    device: FakeDevice, subscriber: HostPullPointSubscriber
) -> None:
    """The PC stands in while the device is off, and events count again after."""
    device.refuses = True
    on_motion, on_silent = _add(subscriber, 1)
    subscriber.start()
    _wait_for(lambda: on_silent.called)

    _, late = _add(subscriber, 2)
    late.assert_called_once()

    device.greeting = [_motion("VideoSource_1", "false")]
    device.refuses = False
    _wait_for(lambda: on_motion.called)

    device.breaks = True
    _wait_for(lambda: on_silent.call_count >= 2)
    heard = on_motion.call_count
    device.breaks = False
    _wait_for(lambda: on_motion.call_count > heard)


def test_a_short_dropout_changes_nothing(
    device: FakeDevice, subscriber: HostPullPointSubscriber
) -> None:
    """One failed attempt does not start the analysis on the PC."""
    on_motion, on_silent = _add(subscriber, 1)
    device.greeting = [_motion("VideoSource_1", "false")]
    subscriber.start()
    _wait_for(lambda: on_motion.called)
    with patch(f"{MODULE}._QUICK_RETRY_SECONDS", 0.3):
        device.refuses = device.breaks = True
        time.sleep(0.1)
        device.refuses = device.breaks = False
        subscriptions = device.subscriptions
        _wait_for(lambda: device.subscriptions > subscriptions)
    on_silent.assert_not_called()


def test_detector_returns_to_the_events_of_the_camera(vis: MockTNS) -> None:
    """The first event ends the analysis on the PC and frees the pictures."""
    stop_listening = MagicMock()
    vis.listen_event = MagicMock(return_value=stop_listening)
    onvif = MagicMock()
    vis.data["onvif"] = onvif
    camera = MockCamera(vis=vis, identifier="cam", config={"host": "192.0.2.10"})
    config = {"cameras": {"cam": {"max_motion_duration": 0}}}
    detector = ONVIFMotionDetector(vis, config, "cam")
    registered = onvif.subscribe_motion_detector.call_args.kwargs

    registered["callback"](True)
    assert detector.motion_detected is True
    registered["on_unsupported"]("gone")
    assert detector.active_motion_backend == "mog2_fallback"
    # The end of the motion was never reported
    assert detector.motion_detected is False
    camera.acquire_frame_reader.assert_called_once_with("onvif_mog2_fallback")

    registered["callback"](True)
    assert detector.active_motion_backend == "onvif"
    assert detector.motion_detected is True
    stop_listening.assert_called_once()
    camera.release_frame_reader.assert_called_once_with("onvif_mog2_fallback")

    registered["on_unsupported"]("gone again")
    assert detector.active_motion_backend == "mog2_fallback"
    detector.unload()


@pytest.mark.parametrize(
    ("token", "candidates"),
    [
        ("VideoSource_3", [3]),
        ("VideoSource_128", [128, 1]),
        ("00300", [3, 300]),
        ("25600", [256, 25600]),
        ("Profile_1201", [1201, 12]),
        ("VideoSource_20260101", []),
        ("000", []),
        ("main", []),
        (None, []),
    ],
)
def test_channel_candidates(token: str | None, candidates: list[int]) -> None:
    """A number of three digits may contain the number of the stream."""
    expected = [num for num in candidates if num <= events.MAX_CHANNEL_NUMBER]
    assert channel_candidates_from_token(token) == expected


@pytest.mark.parametrize(
    ("path", "channel"),
    [
        ("/Streaming/Channels/101", 1),
        ("/Streaming/Channels/12801", 128),
        ("/cam/realmonitor?channel=256&subtype=0", 256),
        ("/unicast/c200/s0/live", 200),
        ("/live", None),
    ],
)
def test_channel_from_path(path: str, channel: int | None) -> None:
    """Channels above 64 are read as well."""
    assert extract_channel_index_from_rtsp_path(path) == channel


@pytest.mark.parametrize("channels", [16, 128, 256])
@pytest.mark.parametrize("pattern", ["VideoSource_{}", "{:03d}00"])
def test_every_channel_gets_its_own_events(
    subscriber: HostPullPointSubscriber, channels: int, pattern: str
) -> None:
    """Large recorders work in both ways of counting channels."""
    cameras = {number: _add(subscriber, number)[0] for number in range(1, channels + 1)}
    for number, on_motion in cameras.items():
        assert subscriber.process_messages([_motion(pattern.format(number))]) == 1
        on_motion.assert_called_once_with(True)
