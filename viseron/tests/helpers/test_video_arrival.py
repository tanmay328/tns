"""Tests for noticing cameras that send nothing any more."""

from __future__ import annotations

from tns.helpers.video_arrival import NOTHING_FOR_SECONDS, ArrivalWatch, LateWatch

STEP = 2.0


class _Cameras:
    """Byte counters that grow, or do not."""

    def __init__(self) -> None:
        self.watch = ArrivalWatch()
        self.now = 100.0
        self.received: dict[str, int | None] = {}

    def wait(self, seconds: float, *growing: str) -> None:
        end = self.now + seconds
        while self.now < end:
            self.now += STEP
            for name in growing:
                self.received[name] = (self.received.get(name) or 0) + 1000
            self.watch.look(self.received, self.now)


def test_notices_only_the_camera_that_stopped() -> None:
    """And that it is back."""
    cameras = _Cameras()
    cameras.wait(20, "a", "b")
    last = cameras.now
    cameras.wait(NOTHING_FOR_SECONDS - STEP, "b")
    assert cameras.watch.silent_since(["a"]) is None
    cameras.wait(STEP, "b")
    assert cameras.watch.silent_since(["a"]) == last
    assert cameras.watch.silent_since(["b"]) is None
    cameras.wait(STEP, "a", "b")
    assert cameras.watch.silent_since(["a"]) is None


def test_stays_silent_when_the_connection_ends() -> None:
    """That is what happens next to an unplugged camera."""
    cameras = _Cameras()
    cameras.wait(20, "a")
    last = cameras.now
    cameras.wait(NOTHING_FOR_SECONDS)
    cameras.received["a"] = None
    cameras.wait(60)
    assert cameras.watch.silent_since(["a"]) == last


def test_no_connection_is_no_proof() -> None:
    """Nobody may want the video at the moment."""
    cameras = _Cameras()
    cameras.received = {"a": None, "b": 0}
    cameras.wait(60)
    assert cameras.watch.silent_since(["a", "b", "unknown"]) is None
    cameras.wait(20, "a")
    cameras.received["a"] = None
    cameras.wait(60)
    assert cameras.watch.silent_since(["a"]) is None


def test_one_stream_that_receives_is_enough() -> None:
    """The camera is there then."""
    cameras = _Cameras()
    cameras.wait(20, "a", "a__sub")
    cameras.wait(20, "a__sub")
    assert cameras.watch.silent_since(["a"]) is not None
    assert cameras.watch.silent_since(["a", "a__sub"]) is None


def test_breaks_and_removed_cameras() -> None:
    """Nothing is known about the time in which nobody looked."""
    cameras = _Cameras()
    cameras.wait(20, "a")
    cameras.now += 600
    cameras.wait(NOTHING_FOR_SECONDS - STEP)
    assert cameras.watch.silent_since(["a"]) is None
    cameras.wait(STEP * 2)
    assert cameras.watch.silent_since(["a"]) is not None
    cameras.received.clear()
    cameras.wait(STEP)
    assert cameras.watch.silent_since(["a"]) is None
    cameras.wait(20, "a")
    cameras.wait(20)
    cameras.watch.forget()
    assert cameras.watch.silent_since(["a"]) is None


def _late(steps: list[tuple[int, int]]) -> bool:
    """Return if a stream is late, given its connection and new bytes every 2 s."""
    watch, received = LateWatch(), 0
    for index, (connection, arrived) in enumerate(steps):
        received += arrived
        watch.look({"a": ((connection,), received)}, index * 2.0)
    return watch.is_late("a")


def test_video_that_stops_and_goes_on_is_late() -> None:
    """Once can always happen, and a new connection means that something is lost."""
    pause = [(1, 0), (1, 0), (1, 5)]
    flow = [(1, 5)] * 3
    assert _late(flow + pause + flow + pause)
    assert not _late(flow + pause + flow)
    assert not _late((flow + [(1, 0), (1, 5)]) * 5)
    assert not _late(flow + [(1, 0), (1, 0), (2, 5)] + [(2, 0), (2, 0), (3, 5)])
    assert not _late(flow + pause + flow + pause + [(1, 5)] * 100)


def test_late_watch_forgets() -> None:
    """Nobody looked for a while, or the camera is gone."""
    watch = LateWatch()
    for at, received in ((0, 1), (60, 1), (62, 2), (120, 2), (122, 3)):
        watch.look({"a": ((1,), received)}, at)
    assert not watch.is_late("a")
    watch.look({}, 124)
    assert not watch.is_late("a")
    watch.forget()
