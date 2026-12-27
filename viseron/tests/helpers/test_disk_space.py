"""Tests for telling early that a drive gets full."""

from __future__ import annotations

import pytest

from tns.helpers.disk_space import GB, DiskWatcher, reserve_of


@pytest.mark.parametrize(
    ("total", "wanted", "expected"),
    [
        (100 * GB, None, 5 * GB),
        (10_000 * GB, None, 50 * GB),
        (20 * GB, None, 2 * GB),
        (3 * GB, None, 1.5 * GB),
        (100 * GB, 30 * GB, 30 * GB),
        (100 * GB, 300 * GB, 50 * GB),
    ],
)
def test_reserve(total: int, wanted: int | None, expected: float) -> None:
    """Small and very large drives get a sensible limit."""
    assert reserve_of(total, wanted) == expected


def test_low_and_full() -> None:
    """The alert does not come and go around the limit."""
    watcher = DiskWatcher()
    states = [
        watcher.update(100 * GB, int(free * GB), 10.0 * number)
        for number, free in enumerate((60, 5.1, 4.9, 5.2, 5.6, 0.9, 1.5, 2.5))
    ]
    assert [state.low for state in states] == [
        False, False, True, True, False, True, True, True,
    ]  # fmt: skip
    assert [state.full for state in states] == [False] * 5 + [True, True, False]


def _fill(gb_per_hour: float, hours: float, free: float) -> list:
    watcher = DiskWatcher()
    return [
        watcher.update(1000 * GB, int((free - gb_per_hour * t / 3600) * GB), float(t))
        for t in range(0, int(hours * 3600), 30)
    ]


def test_tells_when_it_will_be_full() -> None:
    """After half an hour, from what was really written."""
    states = _fill(20, 1, 200)
    assert states[10].hours_left is None
    assert states[-1].hours_left == pytest.approx(9, abs=0.1)
    assert not states[-1].low
    # Less than six hours are left, although the limit is not reached yet
    assert _fill(40, 1, 200)[-1].low


def test_retention_keeps_the_drive_steady() -> None:
    """A drive that is not getting fuller never gets an estimate."""
    watcher = DiskWatcher()
    for t in range(0, 7200, 60):
        state = watcher.update(1000 * GB, (100 + t % 180) * GB, float(t))
    assert state.hours_left is None or state.hours_left > 24
    assert not state.low


def test_made_space_starts_a_new_look() -> None:
    """Deleting says nothing about how fast the drive fills up."""
    watcher = DiskWatcher()
    for t in range(0, 3600, 60):
        watcher.update(1000 * GB, int((200 - t / 60) * GB), float(t))
    watcher.forget_rate()
    assert watcher.update(1000 * GB, 160 * GB, 3600.0).hours_left is None
