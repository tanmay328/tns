"""Decide when a problem becomes an alert, and when that alert is over.

Pure logic without a clock, a database, or knowledge about cameras. An alert opens
once and closes when all it is about has recovered. Things that fail together share one
alert, so a broken switch is not reported once per camera.
"""

from __future__ import annotations

import datetime
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

# Cameras behind the same switch do not fail in the same second
GROUP_SECONDS: Final = 15.0
# The bell does not wait as long. What fails a bit later is added to its alert.
SHOWN_GROUP_SECONDS: Final = 2.5
SHOWN_JOIN_SECONDS: Final = 60.0
RECOVERED_AFTER_SECONDS: Final = 30.0
# A camera is not there for a moment while it is restarted or edited
UNKNOWN_FOR_SECONDS: Final = 120.0
# What fails again this soon comes and goes. It has to be fine for as long before
# anybody is told that it is over, or the messages would never end.
FLAPPING_SECONDS: Final = 600.0


NAMES_IN_TITLE: Final = 5


class AlertKind(str, Enum):
    """What an alert is about."""

    CAMERA_OFFLINE = "camera_offline"
    VIDEO_LOSS = "video_loss"
    RECORDER_FAILING = "recorder_failing"
    DETECTION_FAILING = "detection_failing"
    DETECTION_SLOW = "detection_slow"
    AI_NOT_RUNNING = "ai_not_running"
    AI_ON_PROCESSOR = "ai_on_processor"
    DECODED_BY_CPU = "decoded_by_cpu"
    DISK_LOW = "disk_low"
    DISK_FULL = "disk_full"
    PC_ASLEEP = "pc_asleep"
    PC_ON_BATTERY = "pc_on_battery"


CAMERA_KINDS: Final = frozenset(
    {
        AlertKind.CAMERA_OFFLINE,
        AlertKind.VIDEO_LOSS,
        AlertKind.RECORDER_FAILING,
        AlertKind.DETECTION_FAILING,
        AlertKind.DETECTION_SLOW,
        AlertKind.AI_NOT_RUNNING,
        AlertKind.AI_ON_PROCESSOR,
        AlertKind.DECODED_BY_CPU,
    }
)
CRITICAL_KINDS: Final = frozenset(
    {
        AlertKind.CAMERA_OFFLINE,
        AlertKind.RECORDER_FAILING,
        AlertKind.DISK_FULL,
        AlertKind.PC_ASLEEP,
    }
)


class Condition(Enum):
    """What is known about a camera or a drive right now."""

    FINE = "fine"
    FAILING = "failing"
    UNKNOWN = "unknown"


@dataclass
class Alert:
    """One problem, with everything that it concerns.

    ``subjects`` are camera identifiers or drives and the names to show for them.
    """

    kind: AlertKind
    subjects: dict[str, str]
    opened_at: float
    details: dict[str, Any] = field(default_factory=dict)
    failing: set[str] = field(default_factory=set)
    closed_at: float | None = None
    id: int | None = None
    flapping: bool = False
    # What fails until then belongs to the same problem
    joinable_until: float | None = None


class ChangeType(Enum):
    """What happened to an alert."""

    OPENED = "opened"
    CLOSED = "closed"
    # Not sent, only stored
    UPDATED = "updated"


@dataclass
class Change:
    """Something about an alert that has to be stored, and maybe sent."""

    type: ChangeType
    alert: Alert


@dataclass
class _Subject:
    """What is known about one camera or drive for one kind of alert."""

    name: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    waiting_since: float | None = None
    fine_since: float | None = None
    unknown_since: float | None = None
    recovered_at: float | None = None
    alert: Alert | None = None


class AlertBook:
    """All open alerts, and what recovered a moment ago.

    What is sent waits for others that fail, and holds back what comes and goes.
    What is shown has to be true right now, so it does neither.
    """

    def __init__(
        self,
        open_alerts: Iterable[Alert] = (),
        *,
        group_seconds: float = GROUP_SECONDS,
        join_seconds: float = 0.0,
        flapping_seconds: float = FLAPPING_SECONDS,
    ) -> None:
        self._group_seconds = group_seconds
        self._join_seconds = join_seconds
        self._flapping_seconds = flapping_seconds
        self._subjects: dict[tuple[AlertKind, str], _Subject] = {}
        for alert in open_alerts:
            for identifier in alert.failing:
                self._subjects[alert.kind, identifier] = _Subject(
                    alert.subjects.get(identifier, identifier), alert=alert
                )

    def open_alerts(self) -> list[Alert]:
        """Return the alerts that are not over."""
        found = {
            id(subject.alert): subject.alert
            for subject in self._subjects.values()
            if subject.alert is not None
        }
        return list(found.values())

    def update(
        self,
        kind: AlertKind,
        conditions: Mapping[str, tuple[Condition, str, dict[str, Any]]],
        now: float,
    ) -> list[Change]:
        """Take over what is known now about everything one kind can be about.

        ``conditions`` has the condition, the name and more facts by identifier. What
        is missing counts as unknown, for example a camera that was removed.
        """
        changes: dict[int, Change] = {}
        waiting: dict[str, _Subject] = {}
        known = {key[1] for key in self._subjects if key[0] is kind}
        for identifier in sorted(known | set(conditions)):
            condition, name, details = conditions.get(
                identifier, (Condition.UNKNOWN, "", {})
            )
            subject = self._subjects.setdefault((kind, identifier), _Subject())
            subject.name = name or subject.name or identifier
            subject.details = details
            self._judge(identifier, subject, condition, now, changes)
            if subject.waiting_since is not None:
                # A camera is switched off for a moment every time TNS restarts it
                if condition is Condition.FAILING:
                    waiting[identifier] = subject
            elif subject.alert is None and (
                subject.recovered_at is None
                or now - subject.recovered_at >= self._flapping_seconds
            ):
                del self._subjects[kind, identifier]
        self._join(kind, waiting, now, changes)
        self._open(kind, waiting, now, changes)
        return list(changes.values())

    def _judge(
        self,
        identifier: str,
        subject: _Subject,
        condition: Condition,
        now: float,
        changes: dict[int, Change],
    ) -> None:
        alert = subject.alert
        if condition is Condition.FAILING:
            subject.fine_since = subject.unknown_since = None
            if alert is None:
                if subject.waiting_since is None:
                    subject.waiting_since = now
            else:
                known = alert.details.get("cause")
                cause = subject.details.get("cause", known)
                if cause != known:
                    # It takes a while to find out
                    alert.details = {**alert.details, "cause": cause}
                    _note(changes, ChangeType.UPDATED, alert)
            return

        if condition is Condition.FINE:
            subject.waiting_since = subject.unknown_since = None
            if subject.fine_since is None:
                subject.fine_since = now
            since, needed = subject.fine_since, RECOVERED_AFTER_SECONDS
            if alert is not None and alert.flapping:
                needed = self._flapping_seconds
        else:
            if subject.unknown_since is None:
                subject.unknown_since = now
            since, needed = subject.unknown_since, UNKNOWN_FOR_SECONDS
        if now - since < needed:
            return
        subject.waiting_since = None
        if alert is None:
            return
        subject.alert = None
        # Nobody needs to hear that a camera was switched off or removed
        recovered = condition is Condition.FINE
        if recovered:
            subject.recovered_at = now
        alert.failing.discard(identifier)
        if not alert.failing:
            alert.closed_at = now
        _note(
            changes,
            ChangeType.CLOSED
            if recovered and not alert.failing
            else ChangeType.UPDATED,
            alert,
        )

    def _join(
        self,
        kind: AlertKind,
        waiting: dict[str, _Subject],
        now: float,
        changes: dict[int, Change],
    ) -> None:
        """Add what fails to an alert that has just opened."""
        alert = next(
            (
                subject.alert
                for (its_kind, _), subject in self._subjects.items()
                if its_kind is kind
                and subject.alert is not None
                and now <= (subject.alert.joinable_until or -math.inf)
            ),
            None,
        )
        if alert is None or not waiting:
            return
        for identifier, subject in waiting.items():
            alert.subjects[identifier] = subject.name
            alert.failing.add(identifier)
            subject.alert = alert
            subject.waiting_since = None
        waiting.clear()
        _note(changes, ChangeType.UPDATED, alert)

    def _open(
        self,
        kind: AlertKind,
        waiting: dict[str, _Subject],
        now: float,
        changes: dict[int, Change],
    ) -> None:
        """Open one alert for all that fails, once others had time to join."""
        first = min(
            (subject.waiting_since or now for subject in waiting.values()), default=now
        )
        if not waiting or now - first < self._group_seconds:
            return
        alert = Alert(
            kind,
            {identifier: subject.name for identifier, subject in waiting.items()},
            now,
            next(iter(waiting.values())).details,
            set(waiting),
            flapping=any(
                self._flapping_seconds and subject.recovered_at is not None
                for subject in waiting.values()
            ),
            joinable_until=now + self._join_seconds if self._join_seconds else None,
        )
        for subject in waiting.values():
            subject.alert = alert
            subject.waiting_since = None
        _note(changes, ChangeType.OPENED, alert)


def _note(changes: dict[int, Change], change: ChangeType, alert: Alert) -> None:
    """Remember a change, only the most important one for each alert."""
    if (known := changes.get(id(alert))) and known.type is not ChangeType.UPDATED:
        return
    changes[id(alert)] = Change(change, alert)


def _names(names: list[str], shown: int | None = None) -> str:
    """Join names, only the first ones when that is asked for."""
    if shown is not None and len(names) > shown:
        return f"{', '.join(names[:shown])} and {len(names) - shown} more"
    if len(names) > 1:
        return f"{', '.join(names[:-1])} and {names[-1]}"
    return names[0] if names else ""


# What helps, by the cause that ``stream_health`` found. The health page has them all.
_LOSS_ADVICE: Final = {
    "wifi_interrupted": (
        "The Wi-Fi of this PC is interrupted again and again. Close windows that search"
        " for wireless displays, printers or phones, or connect this PC with a cable."
    ),
}


def _describe_slow(
    which: str, count: str, details: dict[str, Any], *, over: bool
) -> tuple[str, str]:
    if over:
        return f"{count}: detection is fast again", f"Detection keeps up at {which}."
    problem = (
        "so people who cross the line are missed"
        if details.get("counts")
        else "so short events can be missed"
    )
    if details.get("set_too_low"):
        advice = (
            "Set AI Detection FPS to 5 or more, better 10, in Settings > Recording."
        )
    else:
        advice = (
            "This PC has too much to do. Use AI on fewer cameras, or set AI Detection"
            " FPS to 5 in Settings > Recording, which is enough to count people."
        )
    return (
        f"{count}: detection is too slow",
        f"Too few pictures of {which} are looked at, {problem}. {advice}",
    )


def describe(alert: Alert, *, over: bool = False) -> tuple[str, str]:
    """Return the title and the text of an alert for people.

    The title names some of the cameras and the text all of them, so nobody has to
    look up which ones are meant.
    """
    names = sorted(alert.subjects.values(), key=str.casefold)
    which = _names(names)
    many = len(names) > 1
    count = (
        f"{len(names)} camera{'s' if many else ''} ({_names(names, NAMES_IN_TITLE)})"
    )
    details = alert.details
    if alert.kind is AlertKind.CAMERA_OFFLINE:
        if over:
            return f"{count} online again", f"Video arrives again from {which}."
        return (
            f"{count} offline",
            f"No video arrives from {which}. Nothing is recorded there."
            + (
                " They failed together, so check the network, the recorder and the"
                " power."
                if many
                else " Check its power and network."
            ),
        )
    if alert.kind is AlertKind.VIDEO_LOSS:
        if over:
            return f"{count}: recording complete", f"No video of {which} gets lost now."
        advice = _LOSS_ADVICE.get(details.get("cause", ""), "See Settings > Health.")
        return (
            f"{count} losing video",
            f"Parts of the recording of {which} are missing. {advice}",
        )
    if alert.kind is AlertKind.RECORDER_FAILING:
        if over:
            return f"{count} recorded again", f"Video from {which} is saved again."
        return (
            f"{count} not recorded",
            f"Video arrives from {which}, but no picture is saved. Check the drive.",
        )
    if alert.kind is AlertKind.DETECTION_FAILING:
        if over:
            return (
                f"{count}: detection works again",
                f"Pictures for detection arrive again from {which}.",
            )
        goes_on = f"{which} {'are' if many else 'is'} still recorded"
        return (
            f"{count}: detection gets no pictures",
            f"{goes_on}, but detection does not work there. Check its stream.",
        )
    if alert.kind is AlertKind.DETECTION_SLOW:
        return _describe_slow(which, count, details, over=over)
    if alert.kind is AlertKind.AI_NOT_RUNNING:
        if over:
            return f"{count}: AI works again", f"Objects are found again at {which}."
        return (
            f"{count}: AI does not work",
            (
                f"Nothing is detected at {which}, but recording goes on."
                f" {details.get('reason') or 'See Settings > Logs.'}"
            ),
        )
    if alert.kind is AlertKind.AI_ON_PROCESSOR:
        if over:
            return (
                f"{count}: AI runs on the graphics card again",
                f"The processor has less to do for {which} now.",
            )
        return (
            f"{count}: AI runs on the processor",
            (
                f"The graphics card {details.get('card', '')} does not work with the"
                f" AI model. The processor does it for {which}, which is slower."
                " Choose a faster model, or use AI on fewer cameras."
            ),
        )
    if alert.kind is AlertKind.DECODED_BY_CPU:
        if over:
            return (
                f"{count}: graphics chip decodes again",
                f"The processor has less to do for {which} now.",
            )
        return (
            f"{count} decoded by the processor",
            (
                f"The graphics chip can not decode {which}, so detection there needs"
                " more of the processor. Recordings are not affected."
                " See Settings > Health."
            ),
        )
    if alert.kind is AlertKind.PC_ON_BATTERY:
        if over:
            return "This PC is plugged in again", "Recording goes on normally."
        return (
            "This PC runs on battery",
            (
                "Nothing is recorded any more when it is empty, and the PC gets slower"
                " to save power. Plug it in."
            ),
        )
    if alert.kind is AlertKind.PC_ASLEEP:
        start, end = float(details.get("from", 0)), float(details.get("to", 0))
        advice = "Switch off sleep in the power settings, also for a closed lid."
        return (
            f"This PC was asleep for {_duration((end - start) / 3600)}",
            f"Nothing was recorded {_period(start, end)}. {advice}",
        )
    free = _size(details.get("free_bytes"))
    locked = details.get("locked_bytes")
    kept = f" Locked recordings use {_size(locked)} of it." if locked else ""
    if over:
        return f"Enough space on {which} again", f"{free} are free on {which}."
    if alert.kind is AlertKind.DISK_FULL:
        return (
            f"Recording drive {which} is full",
            f"Only {free} are free on {which}. New video can not be saved any more."
            + kept,
        )
    hours = details.get("hours_left")
    return (
        f"Recording drive {which} is almost full",
        f"{free} are free on {which}."
        + (f" At this rate it is full in about {_duration(hours)}." if hours else "")
        + kept,
    )


def _size(value: Any) -> str:
    """Return a size the way Windows shows it."""
    size = float(value) if isinstance(value, (int, float)) else 0.0
    for unit in ("MB", "GB"):
        size /= 1024 if unit == "GB" else 1024 * 1024
        if size < 1024:  # noqa: PLR2004
            break
    return f"{size:.0f} {unit}" if size >= 10 else f"{size:.1f} {unit}"  # noqa: PLR2004


def _period(start: float, end: float) -> str:
    """Return a period in the time of this PC."""
    first, last = (datetime.datetime.fromtimestamp(at) for at in (start, end))
    day = "%d %b "
    return (
        f"from {first.strftime(day + '%H:%M')} to "
        f"{last.strftime('%H:%M' if first.date() == last.date() else day + '%H:%M')}"
    )


def _duration(hours: float) -> str:
    if hours < 1:
        minutes = max(1, round(hours * 60))
        return "1 minute" if minutes == 1 else f"{minutes} minutes"
    if hours < 48:  # noqa: PLR2004
        return "1 hour" if round(hours) == 1 else f"{round(hours)} hours"
    return f"{round(hours / 24)} days"
