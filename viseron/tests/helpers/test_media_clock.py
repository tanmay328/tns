"""Tests for the clock that turns the time of a recorder into the time of day."""

from __future__ import annotations

import pytest

from tns.helpers.media_clock import MediaClock

NOW = 1_800_000_000.0
LENGTH = 5.0


def _play(
    clock: MediaClock,
    late: list[float],
    *,
    noted: float = NOW,
    rate: float = 1.0,
    waited: float = 10.0,
) -> list[float]:
    """Return how far off each piece is that arrives so many seconds late."""
    errors = []
    for index, seconds in enumerate(late):
        starts = noted + index * LENGTH
        finished = NOW + (index + 1) * LENGTH * rate + seconds
        shown = clock.start_of(starts, LENGTH, finished, waited=waited)
        errors.append(shown - (NOW + index * LENGTH * rate))
    return errors


def test_late_video_keeps_its_time() -> None:
    """A stall, and everything that comes in a burst after it, changes nothing."""
    late = [0.0] * 5 + [10.0, 5.1, 0.2] + [0.0] * 5 + [14.0, 9.0, 4.0, 0.0]
    errors = _play(MediaClock(camera_times=True), late)
    assert errors == pytest.approx([0.0] * len(late), abs=0.05)


def test_arrival_times_follow_sooner() -> None:
    """There the length of the pieces already contains the delay."""
    late = [0.0] * 3 + [2.0] * 6
    assert _play(MediaClock(), late)[-1] == pytest.approx(2.0)
    assert _play(MediaClock(camera_times=True), late)[-1] < 0.1


@pytest.mark.parametrize("offset", [-3.0, 0.0, 4.0])
def test_start_of_the_recorder_does_not_matter(offset: float) -> None:
    """FFmpeg notes when it opens its first file, not when the first picture came."""
    errors = _play(MediaClock(camera_times=True), [0.0] * 4, noted=NOW + offset)
    assert errors == pytest.approx([0.0] * 4, abs=0.01)


def test_late_first_piece_is_not_believed() -> None:
    """The first picture can not have come later than the recorder waited for it."""
    clock = MediaClock(camera_times=True)
    errors = _play(clock, [9.0, 4.0, 0.0, 0.0, 0.0], waited=2.0)
    assert errors[:2] == pytest.approx([2.0, 2.0], abs=0.01)
    assert errors[3:] == pytest.approx([0.0, 0.0], abs=0.01)


def test_clock_is_put_back_without_mixing_up_the_pieces() -> None:
    """A piece never starts before the one before it."""
    clock = MediaClock(camera_times=True)
    errors = _play(clock, [9.0, 0.0, 0.0, 0.0, 0.0, 0.0])
    starts = [index * LENGTH + error for index, error in enumerate(errors)]
    assert starts == sorted(starts)
    assert errors[-1] == pytest.approx(0.0, abs=0.01)


def test_small_differences_between_the_clocks_are_followed() -> None:
    """Every clock is a little off. Nobody may see the correction."""
    clock = MediaClock(camera_times=True)
    errors = _play(clock, [0.0] * 1500, rate=1.0003)
    assert max(abs(error) for error in errors) < 0.1
    assert not clock.is_unusable


@pytest.mark.parametrize("rate", [0.8, 1.25])
def test_clock_at_a_wrong_speed_is_noticed(rate: float) -> None:
    """Some cameras count 25 pictures a second and send 20."""
    clock = MediaClock(camera_times=True)
    _play(clock, [0.0] * 60, rate=rate)
    assert clock.is_unusable


def test_slow_network_is_no_wrong_speed() -> None:
    """Video that comes later and later, until it catches up."""
    clock = MediaClock(camera_times=True)
    late = [min(index * 0.2, 12.0) for index in range(120)] + [0.0] * 60
    _play(clock, late * 3)
    assert not clock.is_unusable


def test_unknown_end_changes_nothing() -> None:
    """The last piece of a recorder is only closed when it stops."""
    clock = MediaClock()
    clock.error = 1.5
    assert clock.start_of(NOW, LENGTH, None) == NOW + 1.5
