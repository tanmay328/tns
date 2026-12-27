"""Tests for keeping Python's memory clean-ups short."""

from __future__ import annotations

import gc
import weakref
from typing import TYPE_CHECKING

import pytest

from tns.helpers import memory
from tns.helpers.memory import (
    MAX_TIMES_LEFT_OUT,
    CleanUpTimer,
    _LeaveOutLongLived,
    keep_clean_ups_short,
    look_at_everything_again,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

FULL = {"generation": 2}


class _Node:
    """Something that can refer to itself."""

    def __init__(self) -> None:
        self.other = self


@pytest.fixture(autouse=True)
def normal_clean_ups() -> Iterator[None]:
    """Clean up as usual before and after a test."""
    callbacks = list(gc.callbacks)
    gc.unfreeze()
    yield
    gc.callbacks[:] = callbacks
    gc.unfreeze()


def test_time_counts_before_the_end_is_reported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A thread that waited runs before Python tells that the clean-up is over."""
    now = [100.0]
    monkeypatch.setattr(memory.time, "perf_counter", lambda: now[0])
    timer = CleanUpTimer()
    timer("start", FULL)
    now[0] += 1.5
    assert timer.seconds == 1.5
    timer("stop", FULL)
    now[0] += 10
    assert timer.seconds == 1.5
    timer("stop", FULL)
    assert timer.seconds == 1.5


def test_what_is_in_memory_is_left_out() -> None:
    """What was there is skipped. What comes later is still cleaned up."""
    known = _Node()
    gone = weakref.ref(known)
    keep_clean_ups_short()
    keep_clean_ups_short()
    assert gc.get_freeze_count() > 0
    assert gc.callbacks.count(memory._LEAVE_OUT_LONG_LIVED) == 1

    new = _Node()
    new_gone = weakref.ref(new)
    del known, new
    gc.collect()
    assert gone() is not None
    assert new_gone() is None

    look_at_everything_again()
    gc.collect()
    assert gone() is None


def test_only_slow_full_clean_ups_leave_more_out() -> None:
    """Quick clean-ups change nothing."""
    leave_out = _LeaveOutLongLived()
    leave_out.finished(0.01, FULL)
    leave_out.finished(5.0, {"generation": 1})
    assert gc.get_freeze_count() == 0
    leave_out.finished(0.5, FULL)
    assert gc.get_freeze_count() > 0


def test_everything_is_looked_at_now_and_then() -> None:
    """Or things that are not used any more would stay forever."""
    leave_out = _LeaveOutLongLived()
    for _ in range(MAX_TIMES_LEFT_OUT):
        leave_out.finished(0.5, FULL)
    assert gc.get_freeze_count() > 0
    leave_out.finished(0.5, FULL)
    assert gc.get_freeze_count() == 0
    leave_out.finished(0.5, FULL)
    assert gc.get_freeze_count() > 0


def test_python_calls_it_after_a_clean_up(monkeypatch: pytest.MonkeyPatch) -> None:
    """With a real clean-up."""
    monkeypatch.setattr(memory, "SLOW_CLEAN_UP_SECONDS", 0.0)
    gc.callbacks.append(_LeaveOutLongLived())
    gc.collect()
    assert gc.get_freeze_count() > 0
