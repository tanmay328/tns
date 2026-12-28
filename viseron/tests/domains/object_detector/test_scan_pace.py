"""Tests for how fast detection looks at pictures."""

from __future__ import annotations

import pytest

from tns.domains.object_detector.scan_pace import ScanPace


def _pace(fps: float, seconds: float = 40.0) -> ScanPace:
    pace = ScanPace()
    for number in range(int(seconds * fps)):
        pace.looked(100.0 + number / fps)
    return pace


@pytest.mark.parametrize(
    ("fps", "wanted", "counts", "slow"),
    [
        (10.0, 10.0, True, False),
        (4.8, 10.0, True, True),  # less than half of what was asked for
        (5.5, 10.0, True, False),
        (3.0, 5.0, True, True),  # people are lost between two pictures
        (3.0, 5.0, False, False),
        (1.0, 1.0, False, False),
        (1.0, 1.0, True, True),
    ],
)
def test_judge(fps: float, wanted: float, counts: bool, slow: bool) -> None:
    """Counting needs a minimum, and everything else at least half of its setting."""
    assert bool(_pace(fps).judge(wanted, counts=counts)) is slow


def test_a_pause_is_not_slow() -> None:
    """Detection that waits for motion looks at nothing for minutes."""
    pace, at = ScanPace(), 100.0
    for _visit in range(20):
        for _picture in range(30):
            at += 0.1
            pace.looked(at)
        at += 90
    assert pace.fps == pytest.approx(10.0)


def test_nothing_is_said_before_there_is_enough() -> None:
    """The first seconds after a start are always slow."""
    assert _pace(1.0, seconds=10).judge(10.0, counts=True) is None


def test_becomes_fast_again() -> None:
    """What happened more than 30 seconds of looking ago does not count."""
    pace = _pace(2.0)
    assert pace.judge(10.0, counts=True)
    for number in range(400):
        pace.looked(200.0 + number / 10)
    assert pace.judge(10.0, counts=True) is None
