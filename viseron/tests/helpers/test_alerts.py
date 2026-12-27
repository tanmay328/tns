"""Tests for when a problem becomes an alert."""

from __future__ import annotations

import datetime

import pytest

from tns.helpers.alerts import (
    CAMERA_KINDS,
    FLAPPING_SECONDS,
    GROUP_SECONDS,
    RECOVERED_AFTER_SECONDS,
    SHOWN_GROUP_SECONDS,
    SHOWN_JOIN_SECONDS,
    UNKNOWN_FOR_SECONDS,
    Alert,
    AlertBook,
    AlertKind,
    ChangeType,
    Condition,
    describe,
)

KIND = AlertKind.CAMERA_OFFLINE
STEP = 5.0


class _World:
    """Cameras that fail and recover while the time goes on."""

    def __init__(self, *cameras: str, book: AlertBook | None = None) -> None:
        self.book = book or AlertBook()
        self.now = 1000.0
        self.conditions = dict.fromkeys(cameras, Condition.FINE)

    def wait(self, seconds: float, **conditions: Condition) -> list[tuple]:
        """Return what happened until then, as type and cameras."""
        self.conditions |= conditions
        end = self.now + seconds
        found = []
        while self.now < end:
            self.now += STEP
            changes = self.book.update(
                KIND,
                {
                    camera: (condition, camera.upper(), {})
                    for camera, condition in self.conditions.items()
                },
                self.now,
            )
            found += [
                (change.type, tuple(sorted(change.alert.subjects)))
                for change in changes
                if change.type is not ChangeType.UPDATED
            ]
        return found


OPENED, CLOSED = ChangeType.OPENED, ChangeType.CLOSED
FAILING, FINE, UNKNOWN = Condition.FAILING, Condition.FINE, Condition.UNKNOWN


def test_one_alert_per_problem() -> None:
    """It opens once, however long it lasts, and closes once."""
    world = _World("a", "b")
    assert not world.wait(600)
    assert world.wait(24 * 3600, a=FAILING) == [(OPENED, ("a",))]
    assert len(world.book.open_alerts()) == 1
    assert world.wait(3600, a=FINE) == [(CLOSED, ("a",))]
    assert not world.book.open_alerts()


def test_no_cameras() -> None:
    """Nothing to watch is fine."""
    assert not _World().wait(600)


def test_what_fails_together_is_one_alert() -> None:
    """A broken switch is one problem. It is over when all are back."""
    world = _World("a", "b", "c", "d")
    assert not world.wait(GROUP_SECONDS - STEP, a=FAILING)
    assert world.wait(60, b=FAILING, c=FAILING) == [(OPENED, ("a", "b", "c"))]
    assert not world.wait(60, a=FINE)
    assert world.book.open_alerts()[0].failing == {"b", "c"}
    # Something new is not hidden behind the old problem
    assert world.wait(60, d=FAILING) == [(OPENED, ("d",))]
    assert world.wait(60, b=FINE, c=FINE) == [(CLOSED, ("a", "b", "c"))]


def test_short_problems_are_not_reported() -> None:
    """Whoever reports a condition decides how long it takes, grouping adds a bit."""
    world = _World("a")
    assert not world.wait(GROUP_SECONDS - STEP, a=FAILING)
    assert not world.wait(600, a=FINE)


def test_what_comes_and_goes_is_not_reported_all_the_time() -> None:
    """Twice, and then only when it is really over."""
    world = _World("a")
    found = []
    for _ in range(20):
        found += world.wait(60, a=FAILING)
        found += world.wait(60, a=FINE)
    assert found == [(OPENED, ("a",)), (CLOSED, ("a",)), (OPENED, ("a",))]
    assert world.wait(FLAPPING_SECONDS) == [(CLOSED, ("a",))]
    world.wait(FLAPPING_SECONDS)
    # Much later it is a new problem again
    assert world.wait(60, a=FAILING) == [(OPENED, ("a",))]
    assert world.wait(RECOVERED_AFTER_SECONDS + STEP, a=FINE) == [(CLOSED, ("a",))]


def _shown_book() -> AlertBook:
    return AlertBook(
        group_seconds=SHOWN_GROUP_SECONDS,
        join_seconds=SHOWN_JOIN_SECONDS,
        flapping_seconds=0,
    )


def test_what_is_shown_is_always_true() -> None:
    """A camera that comes and goes does not keep an alert open, nor others in it."""
    world = _World("a", "b", book=_shown_book())
    for _ in range(3):
        assert world.wait(60, a=FAILING) == [(OPENED, ("a",))]
        assert world.wait(60, a=FINE) == [(CLOSED, ("a",))]
    assert world.wait(30, a=FAILING, b=FAILING) == [(OPENED, ("a", "b"))]
    assert world.wait(RECOVERED_AFTER_SECONDS + STEP, a=FINE, b=FINE) == [
        (CLOSED, ("a", "b"))
    ]


def test_what_fails_a_bit_later_joins_the_alert_that_is_shown() -> None:
    """But not much later, that is a new problem."""
    world = _World("a", "b", "c", book=_shown_book())
    assert world.wait(30, a=FAILING) == [(OPENED, ("a",))]
    assert not world.wait(60, b=FAILING)
    (alert,) = world.book.open_alerts()
    assert set(alert.subjects) == alert.failing == {"a", "b"}
    assert world.wait(60, c=FAILING) == [(OPENED, ("c",))]


def test_switched_off_cameras_end_the_alert_quietly() -> None:
    """Also removed ones. A restart in between changes nothing."""
    world = _World("a")
    world.wait(60, a=FAILING)
    assert not world.wait(UNKNOWN_FOR_SECONDS - STEP, a=UNKNOWN)
    assert world.book.open_alerts()
    assert not world.wait(60, a=FAILING)
    del world.conditions["a"]
    assert not world.wait(UNKNOWN_FOR_SECONDS + STEP)
    assert not world.book.open_alerts()


def test_open_alerts_survive_a_restart() -> None:
    """The same problem is not sent again when TNS starts."""
    alert = Alert(KIND, {"a": "A", "b": "B"}, 1.0, failing={"a"}, id=7)
    world = _World("a", "b", book=AlertBook([alert]))
    assert world.book.open_alerts() == [alert]
    # Cameras take a while to start
    assert not world.wait(60, a=UNKNOWN, b=UNKNOWN)
    assert not world.wait(600, a=FAILING, b=FINE)
    assert world.wait(60, a=FINE) == [(CLOSED, ("a", "b"))]
    assert alert.closed_at is not None


def test_text_of_a_sleep() -> None:
    """With the times on the clock of this PC, and the days if there are two."""
    start = datetime.datetime(2026, 3, 4, 23, 50).timestamp()
    alert = Alert(AlertKind.PC_ASLEEP, {}, start, {"from": start, "to": start + 300})
    title, text = describe(alert)
    assert title == "This PC was asleep for 5 minutes"
    assert "from 04 Mar 23:50 to 23:55." in text
    alert.details["to"] = start + 3 * 3600
    title, text = describe(alert)
    assert title == "This PC was asleep for 3 hours"
    assert "to 05 Mar 02:50." in text


def test_text_of_the_battery() -> None:
    """There is nothing to name but the PC."""
    alert = Alert(AlertKind.PC_ON_BATTERY, {"pc": "This PC"}, 1.0)
    assert describe(alert)[0] == "This PC runs on battery"
    assert "Plug it in" in describe(alert)[1]
    assert describe(alert, over=True)[0] == "This PC is plugged in again"


@pytest.mark.parametrize(
    "kind", [kind for kind in AlertKind if not kind.startswith("pc_")]
)
@pytest.mark.parametrize("count", [1, 2, 9])
@pytest.mark.parametrize("over", [False, True])
def test_texts(kind: AlertKind, count: int, over: bool) -> None:
    """Every kind can be told, with names and without identifiers."""
    alert = Alert(
        kind,
        {f"id_{number}": f"Gate {number}" for number in range(count)},
        1.0,
        {"free_bytes": 12.4 * 1024**3, "hours_left": 9.2},
    )
    title, text = describe(alert, over=over)
    assert title
    assert "Gate 0" in text
    assert "id_" not in title + text
    assert ("4 more" in title) == (count == 9 and kind in CAMERA_KINDS)
    assert all(name in text for name in alert.subjects.values())
    if kind is AlertKind.DISK_LOW and not over:
        assert "12 GB" in text
        assert "about 9 hours" in text
