"""Watch cameras and drives, and tell the user before recordings are lost."""

from __future__ import annotations

import datetime
import logging
import math
import os
import threading
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Final

import psutil
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError

from tns.components.storage.const import (
    TIER_CATEGORY_RECORDER,
    TIER_SUBCATEGORY_SEGMENTS,
)
from tns.components.storage.locks import locked_size
from tns.components.storage.low_space import delete_oldest_continuous
from tns.components.storage.models import Alerts
from tns.domain_registry import DomainState
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.domains.camera.stream_health import get_stream_health_monitor
from tns.domains.object_detector.const import DOMAIN as OBJECT_DETECTOR_DOMAIN
from tns.domains.object_detector.scan_pace import MIN_COUNTING_FPS
from tns.events import EventData
from tns.exceptions import DomainNotRegisteredError
from tns.helpers import utcnow
from tns.helpers.alerts import (
    CAMERA_KINDS,
    CRITICAL_KINDS,
    SHOWN_GROUP_SECONDS,
    SHOWN_JOIN_SECONDS,
    UNKNOWN_FOR_SECONDS,
    Alert,
    AlertBook,
    AlertKind,
    Change,
    ChangeType,
    Condition,
    describe,
)
from tns.helpers.disk_space import RECOVERED_FACTOR, DiskState, DiskWatcher
from tns.helpers.notifications import notifications_paused, send_alert
from tns.helpers.power import (
    FullSpeed,
    KeepAwake,
    Sleep,
    SleepWatch,
    runs_on_battery,
)
from tns.helpers.recording_config import get_alert_settings
from tns.helpers.stream_health import SILENT_AFTER_SECONDS
from tns.helpers.video_arrival import NOTHING_FOR_SECONDS
from tns.helpers.wifi import SteadyWifi

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from tns import TNS
    from tns.components.storage import Storage
    from tns.domains.object_detector.scan_pace import SlowDetection

LOGGER = logging.getLogger(__name__)

DATA_ALERT_MONITOR: Final = "alert_monitor"
EVENT_ALERT_OPENED: Final = "alert/opened"
EVENT_ALERT_CLOSED: Final = "alert/closed"
# Open pages show alerts sooner than they are sent, and also what comes and goes
EVENT_ALERT_CHANGED: Final = "alert/changed"
CHECK_SECONDS: Final = 3
CHECK_DISKS_SECONDS: Final = 30.0
# When nothing may be deleted, that does not change within seconds
NOTHING_TO_DELETE_SECONDS: Final = 300.0
# How often to look for new programs, new Wi-Fi cards and the battery
CHECK_POWER_SECONDS: Final = 20.0
KEEP_DAYS: Final = 90
# Pieces last 5 seconds, or until the next full picture of the camera
NO_PIECE_FOR_SECONDS: Final = 20.0
MEASURE_AGAIN_SECONDS: Final = 300.0
# TNS starts the recorder of a camera again by itself before that
NOT_RECORDED_SECONDS: Final = 60.0
_FORGET_EVERY_SECONDS: Final = 6 * 3600.0
_JOB_ID: Final = "alert_monitor"
# A decoder that is started again needs some seconds
NO_PICTURES_SECONDS: Final = 60.0
_SENT: Final = "sent"
SAME_SLEEP_SECONDS: Final = 300.0

_Conditions = dict[str, tuple[Condition, str, dict[str, Any]]]


@dataclass
class EventAlertData(EventData):
    """An alert that opened or closed, for webhooks and templates."""

    json_serializable = True

    kind: str
    critical: bool
    title: str
    message: str
    cameras: list[str]
    opened_at: str
    closed_at: str | None

    def as_dict(self) -> dict[str, Any]:
        """Return as dict."""
        return dict(self.__dict__)


def _details(
    kind: AlertKind,
    slow: SlowDetection | None,
    quality: dict[str, Any],
    card: str | None,
    ai_error: str | None,
) -> dict[str, Any]:
    if kind is AlertKind.AI_NOT_RUNNING:
        return {"reason": ai_error}
    if kind is AlertKind.AI_ON_PROCESSOR:
        return {"card": card}
    if kind is AlertKind.VIDEO_LOSS:
        return {"cause": quality.get("cause")}
    if kind is AlertKind.DETECTION_SLOW and slow:
        return {
            "counts": slow.counts,
            "set_too_low": slow.counts and slow.wanted_fps < MIN_COUNTING_FPS,
        }
    return {}


def _timestamp(value: float | None) -> str | None:
    if value is None:
        return None
    return datetime.datetime.fromtimestamp(value, tz=datetime.timezone.utc).isoformat()


def as_dict(alert: Alert, allowed: Collection[str] | None = None) -> dict[str, Any]:
    """Return an alert for the frontend, limited to the cameras a user may see."""
    if allowed is not None:
        alert = Alert(
            alert.kind,
            {key: name for key, name in alert.subjects.items() if key in allowed},
            alert.opened_at,
            alert.details,
            {key for key in alert.failing if key in allowed},
            alert.closed_at,
            alert.id,
        )
    title, message = describe(alert)
    return {
        "id": alert.id,
        "kind": alert.kind.value,
        "critical": alert.kind in CRITICAL_KINDS,
        "title": title,
        "message": message,
        "cameras": sorted(alert.subjects) if alert.kind in CAMERA_KINDS else [],
        "opened_at": _timestamp(alert.opened_at),
        "closed_at": _timestamp(alert.closed_at),
    }


def _existing_parent(path: str) -> str:
    """Return the folder, or the closest one above it that exists already."""
    path = os.path.abspath(path)
    while not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def _shown_book(open_alerts: Iterable[Alert] = ()) -> AlertBook:
    return AlertBook(
        open_alerts,
        group_seconds=SHOWN_GROUP_SECONDS,
        join_seconds=SHOWN_JOIN_SECONDS,
        flapping_seconds=0.0,
    )


@dataclass
class _Books:
    """What the bell shows right now, and what people were told about.

    A message that was sent can not be taken back, so it waits longer and does not
    follow a camera that comes and goes. The bell always shows what is true.
    """

    shown: AlertBook = field(default_factory=_shown_book)
    sent: AlertBook = field(default_factory=AlertBook)


class AlertMonitor:
    """Look at everything that can go wrong with the recordings now and then."""

    def __init__(self, vis: TNS, storage: Storage) -> None:
        self._vis = vis
        self._storage = storage
        self._books = _Books()
        self._sleep = SleepWatch()
        self._keep_awake = KeepAwake()
        self._wifi = SteadyWifi()
        self._full_speed = FullSpeed()
        self._power_checked_at = -math.inf
        # Whatever was missing before that was missing because the PC slept
        self._awake_since = -math.inf
        self._not_seen_since: dict[str, float] = {}
        self._off_since: dict[str, float] = {}
        self._no_pictures_since: dict[str, float] = {}
        self._was_silent_at: dict[str, float] = {}
        self._disks: dict[int, DiskWatcher] = {}
        self._disk_checked_at: float | None = None
        self._nothing_to_delete_until: dict[int, float] = {}
        self._forgot_at: float | None = None
        self._lock = threading.Lock()

    def start(self) -> None:
        """Take over the open alerts of the last run and begin to watch."""
        try:
            known = self._load_open()
            self._books = _Books(
                _shown_book(known),
                # Its own copies, because the bell lets go of them earlier
                AlertBook(
                    replace(alert, id=None, failing=set(alert.failing))
                    for alert in known
                    if alert.details.get(_SENT)
                ),
            )
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception("Could not read the open alerts")
        self._vis.background_scheduler.add_job(
            self.check,
            "interval",
            seconds=CHECK_SECONDS,
            id=_JOB_ID,
            max_instances=1,
            coalesce=True,
            replace_existing=True,
        )

    def check(self, now: float | None = None) -> None:
        """Look at all cameras and drives once."""
        if self._vis.shutdown_event.is_set():
            return
        if now is None:
            now = time.monotonic()
        settings = get_alert_settings(self._vis)
        slept = self._sleep.look()
        if slept is not None:
            self._awake_since = now
            self._not_seen_since.clear()
        for look in (
            lambda: self._check_power(slept, settings),
            lambda: self._check_speed(settings, now),
            lambda: self._check_cameras(settings, now),
            lambda: self._check_disks(settings, now),
        ):
            try:
                look()
            except Exception:  # pylint: disable=broad-except
                # One part that fails must not silence the others
                LOGGER.exception("Could not check for alerts")
        self._forget_old(now)

    def _check_power(self, slept: Sleep | None, settings: dict[str, Any]) -> None:
        """Keep the PC awake while cameras record, and tell when it slept anyway."""
        recorded = self._keep_awake.held
        cameras = get_stream_health_monitor(self._vis).cameras().values()
        self._keep_awake.hold(
            any(
                camera.is_on and not camera.view_first_idle and not camera.unloading
                for camera in cameras
            )
        )
        if slept is None or not recorded:
            return
        start, alert_id = slept.start, None
        for old in self._load_open():
            if old.kind is not AlertKind.PC_ASLEEP:
                continue
            if start - float(old.details.get("to", 0)) < SAME_SLEEP_SECONDS:
                # Windows wakes up for a moment now and then, for example at night
                start, alert_id = float(old.details["from"]), old.id
            else:
                self._close(old)
        alert = Alert(
            AlertKind.PC_ASLEEP,
            {},
            start,
            {"from": start, "to": slept.end},
            id=alert_id,
        )
        self._store(alert)
        self._show(alert)
        self._send(alert, settings)

    def _check_speed(self, settings: dict[str, Any], now: float) -> None:
        """Keep the PC and its Wi-Fi fast while cameras record."""
        records = self._keep_awake.held
        if now - self._power_checked_at < CHECK_POWER_SECONDS:
            return
        self._power_checked_at = now
        self._wifi.hold(records)
        if records:
            # The database is started by a program that has ended since
            database = self._storage.database_pid
            self._full_speed.look([database] if database else [])
        condition = (
            Condition.FAILING if records and runs_on_battery() else Condition.FINE
        )
        battery: _Conditions = {"pc": (condition, "This PC", {})}
        self._update(AlertKind.PC_ON_BATTERY, battery, battery, settings, now)

    def _close(self, alert: Alert) -> None:
        alert.closed_at = time.time()
        self._store(alert)
        self._show(alert)

    def dismiss(self, alert_id: int) -> bool:
        """Close an alert that only tells what happened, once somebody has read it."""
        for alert in self._load_open():
            if alert.id == alert_id and alert.kind is AlertKind.PC_ASLEEP:
                self._close(alert)
                return True
        return False

    def _update(
        self,
        kind: AlertKind,
        shown: _Conditions,
        sent: _Conditions,
        settings: dict[str, Any],
        now: float,
    ) -> None:
        """Bring the bell up to date, and then send what has to be sent."""
        for change in self._books.shown.update(kind, shown, now):
            self._handle_shown(change)
        for change in self._books.sent.update(kind, sent, now):
            self._handle_sent(change, settings)

    def _check_cameras(self, settings: dict[str, Any], now: float) -> None:
        health = get_stream_health_monitor(self._vis)
        quality = health.summary()
        not_saved = set(quality["not_saved"])
        poor = set(quality["poor"]) - not_saved
        # How long a camera has to be offline, for the bell and for messages
        delays = (0, settings["offline_after_seconds"])
        found: tuple[dict[AlertKind, _Conditions], ...] = tuple(
            {kind: {} for kind in CAMERA_KINDS} for _ in delays
        )
        names: dict[str, str] = {}

        for identifier, camera in health.cameras().items():
            names[identifier] = getattr(camera, "name", None) or identifier
            name = names[identifier]
            if not camera.is_on or camera.view_first_idle or camera.unloading:
                off_since = self._off_since.setdefault(identifier, now)
                if now - off_since >= UNKNOWN_FOR_SECONDS:
                    self._not_seen_since.pop(identifier, None)
                continue
            self._off_since.pop(identifier, None)
            arrival = health.arrival(identifier)
            saved_at = arrival.saved_at
            if saved_at is not None:
                saved_at = max(saved_at, self._awake_since)
            if arrival.judged:
                saved = saved_at is not None and now - saved_at < NO_PIECE_FOR_SECONDS
            else:
                saved = bool(camera.connected)
            not_seen_for = self._silent_for(identifier, saved, now, saved_at)
            nothing_for = 0.0
            if arrival.silent_since is not None:
                nothing_for = now - max(arrival.silent_since, self._awake_since)
            if nothing_for or not_seen_for >= SILENT_AFTER_SECONDS:
                self._was_silent_at[identifier] = now
            was_silent = (
                now - self._was_silent_at.get(identifier, -math.inf)
                < MEASURE_AGAIN_SECONDS
            )
            receives = arrival.receives and not nothing_for
            blind_for = self._blind_for(identifier, camera, now)
            slow = self._of_detector(identifier, "slow_detection")
            card = self._of_detector(identifier, "fell_back")
            ai_error = self._ai_error(identifier)
            for conditions, delay in zip(found, delays, strict=True):
                lost = nothing_for >= max(delay, NOTHING_FOR_SECONDS) or (
                    not receives and not_seen_for >= max(delay, SILENT_AFTER_SECONDS)
                )
                unsaved = identifier in not_saved or (
                    receives and not_seen_for >= max(delay, NOT_RECORDED_SECONDS)
                )
                for kind, failing in (
                    (AlertKind.CAMERA_OFFLINE, lost),
                    (AlertKind.RECORDER_FAILING, unsaved and not lost),
                    (
                        AlertKind.DETECTION_FAILING,
                        blind_for >= max(delay, NO_PICTURES_SECONDS)
                        and not (lost or unsaved or nothing_for),
                    ),
                    (
                        AlertKind.DETECTION_SLOW,
                        slow is not None
                        and not (lost or unsaved or nothing_for or blind_for),
                    ),
                    (AlertKind.AI_NOT_RUNNING, ai_error is not None and not lost),
                    (AlertKind.AI_ON_PROCESSOR, isinstance(card, str)),
                    (
                        AlertKind.VIDEO_LOSS,
                        identifier in poor and not (lost or unsaved),
                    ),
                    (
                        AlertKind.DECODED_BY_CPU,
                        getattr(camera, "decode_mode", None) == "cpu_fallback",
                    ),
                ):
                    condition = Condition.FAILING if failing else Condition.FINE
                    if not failing and (
                        not saved
                        or nothing_for
                        or (kind is AlertKind.DETECTION_FAILING and blind_for)
                    ):
                        # On its way to one of the alerts, or not back for good yet
                        condition = Condition.UNKNOWN
                    if kind is AlertKind.VIDEO_LOSS and was_silent:
                        # The measurements still contain the time it was away
                        condition = Condition.UNKNOWN
                    conditions[kind][identifier] = (
                        condition,
                        name,
                        _details(kind, slow, quality, card, ai_error)
                        if failing
                        else {},
                    )

        # Cameras that were not there when TNS started have never been set up
        for identifier, entry in self._vis.domain_registry.get_failed(
            CAMERA_DOMAIN
        ).items():
            name = getattr(entry.error_instance, "name", None) or identifier
            names[identifier] = name
            not_seen_for = self._silent_for(identifier, False, now)
            for conditions, delay in zip(found, delays, strict=True):
                conditions[AlertKind.CAMERA_OFFLINE][identifier] = (
                    Condition.FAILING
                    if not_seen_for >= max(delay, SILENT_AFTER_SECONDS)
                    else Condition.UNKNOWN,
                    name,
                    {},
                )
        for identifier in set(self._not_seen_since) - set(names):
            if not self._is_starting(identifier):
                del self._not_seen_since[identifier]
        for identifier in set(self._off_since) - set(names):
            del self._off_since[identifier]
        for identifier in set(self._no_pictures_since) - set(names):
            del self._no_pictures_since[identifier]
        for identifier in set(self._was_silent_at) - set(names):
            del self._was_silent_at[identifier]
        shown, sent = found
        for kind in CAMERA_KINDS:
            self._update(kind, shown[kind], sent[kind], settings, now)

    def _blind_for(self, identifier: str, camera: Any, now: float) -> float:
        """Return how long detection has been waiting for pictures of a camera."""
        if getattr(camera, "receives_pictures", None) is not False:
            self._no_pictures_since.pop(identifier, None)
            return 0.0
        since = self._no_pictures_since.setdefault(identifier, now)
        # The moment it stops counts too
        return max(now - max(since, self._awake_since), 0.001)

    def _ai_error(self, identifier: str) -> str | None:
        """Return why the AI of a camera could not be started, for people."""
        entry = self._vis.domain_registry.get_failed(OBJECT_DETECTOR_DOMAIN).get(
            identifier
        )
        if entry is None:
            return None
        if entry.component_name == "yolo":
            return "Choose one of the free AI models in Settings > Recording."
        return str(entry.error or "See Settings > Logs.")

    def _of_detector(self, identifier: str, name: str) -> Any:
        try:
            detector = self._vis.domain_registry.get_instance(
                OBJECT_DETECTOR_DOMAIN, identifier
            )
        except DomainNotRegisteredError:
            return None
        return getattr(detector, name, None)

    def _is_starting(self, identifier: str) -> bool:
        entry = self._vis.domain_registry.get(CAMERA_DOMAIN, identifier)
        return entry is not None and entry.state is not DomainState.LOADED

    def _silent_for(
        self, identifier: str, seen: bool, now: float, seen_at: float | None = None
    ) -> float:
        if seen:
            self._not_seen_since.pop(identifier, None)
            return 0.0
        since = now if seen_at is None else seen_at
        return now - self._not_seen_since.setdefault(identifier, since)

    def _check_disks(self, settings: dict[str, Any], now: float) -> None:
        checked = self._disk_checked_at
        if checked is not None and now - checked < CHECK_DISKS_SECONDS:
            return
        self._disk_checked_at = now
        low: _Conditions = {}
        full: _Conditions = {}
        used = self._recording_paths()
        for device, paths in used.items():
            folder = _existing_parent(min(paths, key=len))
            try:
                usage = psutil.disk_usage(folder)
            except OSError as error:
                LOGGER.debug("Could not read the free space of %s: %s", folder, error)
                continue
            watcher = self._disks.setdefault(device, DiskWatcher())
            reserve = settings["disk_reserve_gb"]
            state = watcher.update(
                usage.total,
                usage.free,
                now,
                None if reserve is None else int(reserve * 1024**3),
            )
            makes_space = settings["disk_action"] == "delete_oldest"
            if makes_space and state.free < state.reserve:
                makes_space = now >= self._nothing_to_delete_until.get(device, now)
                if makes_space:
                    makes_space = self._make_space(state, paths, watcher)
                    if not makes_space:
                        self._nothing_to_delete_until[device] = (
                            now + NOTHING_TO_DELETE_SECONDS
                        )
            name = os.path.splitdrive(folder)[0].upper() or _mount_point(folder)
            details = {
                "free_bytes": state.free,
                "hours_left": state.hours_left,
                "locked_bytes": self._locked_on(paths)
                if state.full or state.low
                else 0,
            }
            # Going from one to the other does not mean that there is enough space
            low[name] = full[name] = Condition.UNKNOWN, name, details
            if state.full:
                full[name] = Condition.FAILING, name, details
            elif state.low and not makes_space:
                low[name] = Condition.FAILING, name, details
            else:
                low[name] = full[name] = Condition.FINE, name, details
        for device in set(self._disks) - set(used):
            del self._disks[device]
        self._update(AlertKind.DISK_LOW, low, low, settings, now)
        self._update(AlertKind.DISK_FULL, full, full, settings, now)

    def _make_space(
        self, state: DiskState, paths: Collection[str], watcher: DiskWatcher
    ) -> bool:
        """Delete old recordings and return if there were any."""
        wanted = int(state.reserve * RECOVERED_FACTOR) - state.free
        freed = delete_oldest_continuous(self._storage, paths, wanted)
        watcher.forget_rate()
        return freed > 0

    def _locked_on(self, paths: Collection[str]) -> int:
        """Return how much space locked recordings use on a drive."""
        try:
            with self._storage.get_session() as session:
                return locked_size(session, tier_paths=paths)[1]
        except SQLAlchemyError as error:
            # The drive matters more than this detail
            LOGGER.debug("Could not read what is locked: %s", error)
            return 0

    def _recording_paths(self) -> dict[int, set[str]]:
        """Return the folders that cameras record to, by the drive they are on."""
        found: dict[int, set[str]] = {}
        for categories in list(self._storage.camera_tier_handlers.values()):
            for tier in list(categories.get(TIER_CATEGORY_RECORDER, [])):
                handler = tier.get(TIER_SUBCATEGORY_SEGMENTS)
                if handler is None:
                    continue
                path = str(handler.tier.path)
                try:
                    device = os.stat(_existing_parent(path)).st_dev
                except OSError as error:
                    LOGGER.debug("Could not look at %s: %s", path, error)
                    continue
                found.setdefault(device, set()).add(path)
        return found

    @staticmethod
    def _use_wall_clock(change: Change) -> None:
        """Replace the times of the books, which count since the start of the PC."""
        if change.type is ChangeType.OPENED:
            change.alert.opened_at = time.time()
        if change.alert.closed_at is not None:
            change.alert.closed_at = time.time()

    def _handle_shown(self, change: Change) -> None:
        """Store what the bell shows."""
        alert = change.alert
        self._use_wall_clock(change)
        self._try_to_store(alert)
        if change.type is not ChangeType.UPDATED:
            over = change.type is ChangeType.CLOSED
            level = logging.INFO if over else logging.WARNING
            LOGGER.log(level, "%s. %s", *describe(alert, over=over))
        self._show(alert)

    def _handle_sent(self, change: Change, settings: dict[str, Any]) -> None:
        """Tell those who want to know."""
        alert = change.alert
        self._use_wall_clock(change)
        if change.type is ChangeType.UPDATED:
            return
        if change.type is ChangeType.OPENED:
            # Otherwise it would be sent again after a restart
            for shown in self._books.shown.open_alerts():
                if shown.kind is alert.kind and shown.failing & alert.failing:
                    shown.details = {**shown.details, _SENT: True}
                    self._try_to_store(shown)
        self._send(alert, settings, over=change.type is ChangeType.CLOSED)

    def _try_to_store(self, alert: Alert) -> None:
        try:
            self._store(alert)
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception("Could not store an alert")

    def _show(self, alert: Alert) -> None:
        """Let open pages ask for the alerts again."""
        self._dispatch(EVENT_ALERT_CHANGED, as_dict(alert))

    def _dispatch(self, event: str, data: dict[str, Any]) -> None:
        self._vis.dispatch_event(
            event,
            EventAlertData(
                kind=data["kind"],
                critical=data["critical"],
                title=data["title"],
                message=data["message"],
                cameras=data["cameras"],
                opened_at=data["opened_at"],
                closed_at=data["closed_at"],
            ),
            store=False,
        )

    def _send(
        self, alert: Alert, settings: dict[str, Any], *, over: bool = False
    ) -> None:
        """Send a message, also to webhooks and templates."""
        title, message = describe(alert, over=over)
        data = as_dict(alert)
        self._dispatch(
            EVENT_ALERT_CLOSED if over else EVENT_ALERT_OPENED,
            {**data, "title": title, "message": message},
        )
        cameras = data["cameras"]
        if cameras and all(notifications_paused(self._vis, name) for name in cameras):
            return
        send_alert(self._vis, settings["channels"], data, title, message)

    def _store(self, alert: Alert) -> None:
        values = {
            "kind": alert.kind.value,
            "subjects": alert.subjects,
            "failing": sorted(alert.failing),
            "details": alert.details,
            "opened_at": datetime.datetime.fromtimestamp(
                alert.opened_at, tz=datetime.timezone.utc
            ),
            "closed_at": None
            if alert.closed_at is None
            else datetime.datetime.fromtimestamp(
                alert.closed_at, tz=datetime.timezone.utc
            ),
        }
        with self._lock, self._storage.get_session() as session:
            row = session.get(Alerts, alert.id) if alert.id is not None else None
            if row is None:
                row = Alerts(**values)
                session.add(row)
            else:
                for name, value in values.items():
                    setattr(row, name, value)
            session.commit()
            alert.id = row.id

    def _load_open(self) -> list[Alert]:
        with self._storage.get_session() as session:
            rows = session.scalars(select(Alerts).where(Alerts.closed_at.is_(None)))
            return [alert for row in rows if (alert := _from_row(row)) is not None]

    def recent(self, limit: int) -> list[Alert]:
        """Return the alerts that are open, and then the newest ones."""
        with self._storage.get_session() as session:
            rows = session.scalars(
                select(Alerts)
                .order_by(Alerts.closed_at.isnot(None), Alerts.opened_at.desc())
                .limit(limit)
            )
            return [alert for row in rows if (alert := _from_row(row)) is not None]

    def _forget_old(self, now: float) -> None:
        if self._forgot_at is not None and now - self._forgot_at < (
            _FORGET_EVERY_SECONDS
        ):
            return
        self._forgot_at = now
        try:
            with self._storage.get_session() as session:
                session.execute(
                    delete(Alerts).where(
                        Alerts.closed_at < utcnow() - datetime.timedelta(days=KEEP_DAYS)
                    )
                )
                session.commit()
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception("Could not delete old alerts")


def _mount_point(path: str) -> str:
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    return path


def _from_row(row: Alerts) -> Alert | None:
    try:
        kind = AlertKind(row.kind)
    except ValueError:
        # Written by a newer version
        return None
    return Alert(
        kind,
        dict(row.subjects),
        row.opened_at.timestamp(),
        dict(row.details),
        set(row.failing),
        None if row.closed_at is None else row.closed_at.timestamp(),
        row.id,
    )


def start_alert_monitor(vis: TNS) -> None:
    """Start to watch, when there is a place to store alerts."""
    if vis.storage is None or vis.safe_mode:
        return
    monitor = AlertMonitor(vis, vis.storage)
    vis.data[DATA_ALERT_MONITOR] = monitor
    monitor.start()
