"""Tests for watching cameras and drives, with the real database."""

from __future__ import annotations

import datetime
import threading
from collections import namedtuple
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select

from tns.components.storage.models import Alerts
from tns.domains.camera.stream_health import Arrival
from tns.domains.object_detector.scan_pace import SlowDetection
from tns.helpers import alert_monitor, notifications, utcnow
from tns.helpers.alert_monitor import (
    CHECK_SECONDS,
    EVENT_ALERT_CHANGED,
    EVENT_ALERT_CLOSED,
    EVENT_ALERT_OPENED,
    KEEP_DAYS,
    AlertMonitor,
    as_dict,
)
from tns.helpers.alerts import Alert, AlertKind
from tns.helpers.disk_space import GB
from tns.helpers.power import Sleep

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import Session

_Usage = namedtuple("_Usage", "total free")


class _Site:
    """Fake cameras and a fake drive in front of a real monitor and database."""

    def __init__(
        self,
        get_session: Callable[[], Session],
        monkeypatch: pytest.MonkeyPatch,
        folder: Path,
    ) -> None:
        self.now = 1000.0
        self.settings: dict[str, Any] = {
            "offline_after_seconds": 60,
            "channels": ["telegram"],
            "disk_action": "warn",
            "disk_reserve_gb": None,
        }
        self.cameras: dict[str, Any] = {}
        self.arrivals: dict[str, Arrival] = {}
        self.quality: dict[str, list[str]] = {"poor": [], "not_saved": []}
        self.failed: dict[str, Any] = {}
        self.free = 500 * GB
        self.deleted: list[int] = []
        self.sent: list[tuple[str, list[str]]] = []
        self.events: list[str] = []
        # Cameras whose connection ended, instead of just sending nothing
        self.gone = False

        self.vis = MagicMock()
        self.vis.shutdown_event.is_set.return_value = False
        self.failed_ai: dict[str, Any] = {}
        self.vis.domain_registry.get_failed.side_effect = lambda domain: (
            self.failed_ai if domain == "object_detector" else self.failed
        )
        self.vis.domain_registry.get.return_value = None
        self.detectors: dict[str, Any] = {}
        self.vis.domain_registry.get_instance.side_effect = lambda _domain, name: (
            self.detectors.get(name)
        )
        self.vis.dispatch_event.side_effect = lambda event, _data, **_kwargs: (
            self.events.append(event)
        )
        tier = SimpleNamespace(tier=SimpleNamespace(path=str(folder)))
        self.storage = SimpleNamespace(
            get_session=get_session,
            database_pid=None,
            camera_tier_handlers={"a": {"recorder": [{"segments": tier}]}},
        )
        health = MagicMock()
        health.cameras.side_effect = lambda: self.cameras
        health.summary.side_effect = lambda: self.quality
        health.arrival.side_effect = lambda identifier: self.arrivals[identifier]
        monkeypatch.setattr(
            alert_monitor, "get_stream_health_monitor", lambda _vis: health
        )
        monkeypatch.setattr(
            alert_monitor, "get_alert_settings", lambda _vis: self.settings
        )
        monkeypatch.setattr(
            alert_monitor, "notifications_paused", lambda _vis, _id: False
        )
        monkeypatch.setattr(
            alert_monitor,
            "send_alert",
            lambda _vis, channels, _alert, title, _text: self.sent.append(
                (title, channels)
            ),
        )
        monkeypatch.setattr(
            alert_monitor.psutil,
            "disk_usage",
            lambda _path: _Usage(1000 * GB, self.free),
        )
        monkeypatch.setattr(
            alert_monitor,
            "delete_oldest_continuous",
            lambda _storage, _paths, needed: self.deleted.append(needed) or needed,
        )
        self.sleep: Sleep | None = None
        monkeypatch.setattr(
            alert_monitor,
            "SleepWatch",
            lambda: SimpleNamespace(look=lambda: self.sleep),
        )
        self.awake = SimpleNamespace(held=False)
        self.awake.hold = lambda wanted: setattr(self.awake, "held", wanted)
        monkeypatch.setattr(alert_monitor, "KeepAwake", lambda: self.awake)
        self.wifi = SimpleNamespace(held=False)
        self.wifi.hold = lambda wanted: setattr(self.wifi, "held", wanted)
        monkeypatch.setattr(alert_monitor, "SteadyWifi", lambda: self.wifi)
        monkeypatch.setattr(alert_monitor, "FullSpeed", MagicMock)
        self.battery = False
        monkeypatch.setattr(alert_monitor, "runs_on_battery", lambda: self.battery)
        self.start()

    def start(self) -> None:
        self.monitor = AlertMonitor(self.vis, self.storage)
        self.monitor.start()

    def add(self, *names: str) -> None:
        for name in names:
            self.cameras[name] = SimpleNamespace(
                name=f"Gate {name}",
                is_on=True,
                view_first_idle=False,
                unloading=False,
                connected=True,
            )
            self.arrivals[name] = Arrival(True, None, True)

    def wait(self, seconds: float, *silent: str, receives: bool = False) -> list[str]:
        """Let the time go on and return the titles that were sent.

        A silent camera stays connected, but nothing arrives.
        """
        self.sent.clear()
        end = self.now + seconds
        while self.now < end:
            self.now += CHECK_SECONDS
            for name in self.cameras:
                if name in silent:
                    since = self.arrivals[name].silent_since or self.now
                    self.arrivals[name] = self.arrivals[name]._replace(
                        receives=receives,
                        silent_since=None if receives or self.gone else since,
                    )
                elif self.arrivals[name].judged:
                    self.arrivals[name] = Arrival(True, self.now, True)
            self.monitor.check(self.now)
        return [title for title, _channels in self.sent]


@pytest.fixture
def site(
    get_db_session: Callable[[], Session],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> _Site:
    """A site without cameras."""
    return _Site(get_db_session, monkeypatch, tmp_path)


def _rows(site: _Site) -> list[Alerts]:
    with site.storage.get_session() as session:
        return list(session.scalars(select(Alerts).order_by(Alerts.id)))


def test_offline_camera(site: _Site) -> None:
    """One message when it fails and one when it is back, and a row in the database."""
    assert not site.wait(300)
    site.add("a", "b")
    assert not site.wait(300)
    assert not site.wait(60, "a")
    assert site.wait(30, "a") == ["1 camera (Gate a) offline"]
    assert site.sent[0][1] == ["telegram"]
    assert not site.wait(3600, "a")
    assert _rows(site)[0].closed_at is None
    assert site.wait(60) == ["1 camera (Gate a) online again"]
    (row,) = _rows(site)
    assert row.kind == "camera_offline"
    assert row.subjects == {"a": "Gate a"}
    assert row.closed_at is not None
    assert abs(row.opened_at - utcnow()) < datetime.timedelta(minutes=1)
    assert [event for event in site.events if event != EVENT_ALERT_CHANGED] == [
        EVENT_ALERT_OPENED,
        EVENT_ALERT_CLOSED,
    ]


def _texts(site: _Site) -> str:
    return " ".join(
        as_dict(alert)["message"]
        for alert in site.monitor.recent(9)
        if not alert.closed_at
    )


def _open(site: _Site) -> list[str]:
    return [
        as_dict(alert)["title"]
        for alert in site.monitor.recent(9)
        if not alert.closed_at
    ]


@pytest.mark.parametrize("gone", [False, True])
def test_bell_is_faster_than_messages(site: _Site, gone: bool) -> None:
    """At once if a camera sends nothing, later if only its recording stops."""
    site.gone = gone
    site.add("a", "b")
    site.wait(60)
    assert not site.wait(51 if gone else 18, "a")
    assert _open(site) == ["1 camera (Gate a) offline"]
    assert site.events == [EVENT_ALERT_CHANGED]
    assert not site.wait(36)
    assert not _open(site)
    assert _rows(site)[0].closed_at is not None


def test_messages_right_away(site: _Site) -> None:
    """For those who want to know as soon as possible."""
    site.settings["offline_after_seconds"] = 0
    site.add("a")
    site.wait(60)
    assert site.wait(30, "a") == ["1 camera (Gate a) offline"]


def test_bell_is_true_while_messages_are_held_back(site: _Site) -> None:
    """A camera that comes and goes, together with others that do not."""
    site.add("a", "b", "c")
    site.wait(60)
    assert len(site.wait(90, "a")) == 1
    assert len(site.wait(60)) == 1
    assert site.wait(90, *"abc") == ["3 cameras (Gate a, Gate b and Gate c) offline"]
    assert _open(site) == ["3 cameras (Gate a, Gate b and Gate c) offline"]
    assert not site.wait(60)
    assert not _open(site)
    assert site.wait(600) == ["3 cameras (Gate a, Gate b and Gate c) online again"]


def test_restart_before_the_message(site: _Site) -> None:
    """The bell showed it already, but nobody was told."""
    site.add("a")
    site.wait(60)
    assert not site.wait(30, "a")
    site.start()
    assert site.wait(120, "a") == ["1 camera (Gate a) offline"]
    assert len(_rows(site)) == 1


def test_sleep(site: _Site) -> None:
    """Tells it once, and does not blame the cameras."""
    site.sleep = Sleep(1000.0, 1600.0)
    site.wait(CHECK_SECONDS)
    assert not _rows(site), "nothing was recorded anyway"
    site.sleep = None
    site.add("a", "b")
    site.wait(60)
    assert site.awake.held
    site.now += 600
    site.sleep = Sleep(1000.0, 1600.0)
    assert site.wait(CHECK_SECONDS, "a", "b") == ["This PC was asleep for 10 minutes"]
    site.sleep = None
    # They connect again
    assert not site.wait(9, "a", "b")
    assert not site.wait(300)
    assert _open(site) == ["This PC was asleep for 10 minutes"]
    # The next one takes its place
    site.sleep = Sleep(3000.0, 6600.0)
    site.wait(CHECK_SECONDS)
    site.sleep = None
    assert _open(site) == ["This PC was asleep for 1 hour"]
    (alert,) = [alert for alert in site.monitor.recent(9) if not alert.closed_at]
    assert site.monitor.dismiss(alert.id)
    assert not site.monitor.dismiss(alert.id)
    assert not _open(site)


def test_sleep_with_a_short_break_is_one(site: _Site) -> None:
    """Windows woke up for some seconds in the middle of the night."""
    site.add("a")
    site.wait(60)
    for sleep in (Sleep(1000.0, 3400.0), Sleep(3401.0, 24000.0)):
        site.sleep = sleep
        site.wait(CHECK_SECONDS)
        site.sleep = None
        site.wait(CHECK_SECONDS)
    assert _open(site) == ["This PC was asleep for 6 hours"]
    (row,) = _rows(site)
    assert row.details == {"from": 1000.0, "to": 24000.0}


def test_pc_may_sleep_without_cameras(site: _Site) -> None:
    """Nobody loses anything then."""
    site.wait(CHECK_SECONDS)
    assert not site.awake.held
    site.add("a")
    site.wait(CHECK_SECONDS)
    assert site.awake.held
    site.cameras["a"].is_on = False
    site.wait(CHECK_SECONDS)
    assert not site.awake.held


def test_cameras_that_fail_together(site: _Site) -> None:
    """A dead switch is one message."""
    site.add(*"abcdefgh")
    site.wait(60)
    assert site.wait(600, *"abcdefg") == [
        "7 cameras (Gate a, Gate b, Gate c, Gate d, Gate e and 2 more) offline"
    ]


def test_restart_does_not_repeat_the_alert(site: _Site) -> None:
    """The problem is known already, also when it ended meanwhile."""
    site.add("a", "b")
    site.wait(60)
    assert len(site.wait(120, "a")) == 1
    site.start()
    assert not site.wait(600, "a")
    site.start()
    assert site.wait(60) == ["1 camera (Gate a) online again"]
    assert len(_rows(site)) == 1


def test_no_alert_for_cameras_that_should_not_run(site: _Site) -> None:
    """Switched off, idle, being removed, and gone."""
    site.add("off", "idle", "removed", "gone")
    site.wait(60)
    names = tuple(site.cameras)
    site.cameras["off"].is_on = False
    site.cameras["idle"].view_first_idle = True
    site.cameras["removed"].unloading = True
    del site.cameras["gone"]
    assert not site.wait(3600, *names)
    # The time while it was off does not count
    site.cameras["off"].is_on = True
    site.arrivals["off"] = Arrival(True, None, False)
    assert not site.wait(50, *names)
    assert site.wait(60, *names) == ["1 camera (Gate off) offline"]


def test_offline_camera_that_restarts_all_the_time(site: _Site) -> None:
    """TNS restarts a camera that sends nothing. That must not hide it."""
    site.add("a")
    site.wait(60)
    titles = []
    for number in range(60):
        site.cameras["a"].is_on = number % 4 != 0
        titles += site.wait(CHECK_SECONDS, "a")
    assert titles == ["1 camera (Gate a) offline"]


def test_camera_that_never_started(site: _Site) -> None:
    """It was unplugged when TNS started, so it has not been set up."""
    site.failed["x"] = SimpleNamespace(error_instance=SimpleNamespace(name="Gate x"))
    assert site.wait(120) == ["1 camera (Gate x) offline"]
    del site.failed["x"]
    site.add("x")
    assert site.wait(60) == ["1 camera (Gate x) online again"]


def test_video_that_arrives_but_is_not_saved(site: _Site) -> None:
    """That is no offline camera, and a different thing to check."""
    site.add("a", "b")
    site.wait(60)
    assert site.wait(120, "a", receives=True) == ["1 camera (Gate a) not recorded"]
    site.quality["not_saved"] = site.quality["poor"] = ["b"]
    assert site.wait(60, "a", receives=True) == ["1 camera (Gate b) not recorded"]


def test_detection_without_pictures(site: _Site) -> None:
    """The sub stream fails, but the camera is there and is recorded."""
    site.add("a", "b")
    site.cameras["a"].receives_pictures = True
    site.wait(60)
    site.cameras["a"].receives_pictures = False
    assert not site.wait(50)
    assert site.wait(60) == ["1 camera (Gate a): detection gets no pictures"]
    site.cameras["a"].receives_pictures = True
    assert site.wait(60) == ["1 camera (Gate a): detection works again"]
    # Gone altogether is one problem, not two
    site.wait(700)
    site.cameras["a"].receives_pictures = False
    assert site.wait(300, "a") == ["1 camera (Gate a) offline"]
    # Switched off again by the user
    site.cameras["b"].receives_pictures = None
    site.wait(300)
    assert len(_open(site)) == 1


def test_detection_that_is_too_slow(site: _Site) -> None:
    """Only the camera it is about is named, and it ends when it keeps up again."""
    site.add("a", "b")
    site.wait(60)
    detector = site.detectors["a"] = SimpleNamespace(
        slow_detection=SlowDetection(2.0, 10.0, counts=True)
    )
    assert site.wait(60) == ["1 camera (Gate a): detection is too slow"]
    detector.slow_detection = None
    assert site.wait(60) == ["1 camera (Gate a): detection is fast again"]


def test_ai_that_can_not_be_started(site: _Site) -> None:
    """The reason is told, and YOLO without its library asks for a free model."""
    site.add("a", "b")
    site.wait(60)
    site.failed_ai["a"] = SimpleNamespace(component_name="detr", error="No file.")
    assert site.wait(60) == ["1 camera (Gate a): AI does not work"]
    assert "No file." in _texts(site)
    site.failed_ai.clear()
    assert site.wait(60) == ["1 camera (Gate a): AI works again"]
    site.failed_ai["b"] = SimpleNamespace(component_name="yolo", error="import")
    assert site.wait(60) == ["1 camera (Gate b): AI does not work"]
    assert "Choose one of the free AI models" in _texts(site)


def test_graphics_card_that_does_not_work(site: _Site) -> None:
    """The processor does its work, and all cameras of the PC share one alert."""
    site.add("a", "b")
    site.wait(60)
    for name in ("a", "b"):
        site.detectors[name] = SimpleNamespace(fell_back="GeForce")
    assert site.wait(60) == ["2 cameras (Gate a and Gate b): AI runs on the processor"]
    assert "GeForce" in _texts(site)


def test_lost_video(site: _Site) -> None:
    """A camera that goes offline does not end this with good news."""
    site.add("a")
    site.wait(60)
    site.quality["poor"] = ["a"]
    assert site.wait(60) == ["1 camera (Gate a) losing video"]
    assert site.wait(600, "a") == ["1 camera (Gate a) offline"]
    assert [row.closed_at is None for row in _rows(site)] == [False, True]


def test_outage_is_not_reported_as_lost_video_too(site: _Site) -> None:
    """The measurements need a while to forget it. After that they count."""
    site.add("a")
    site.wait(60)
    site.wait(120, "a")
    site.quality["poor"] = ["a"]
    assert site.wait(240) == ["1 camera (Gate a) online again"]
    assert site.wait(120) == ["1 camera (Gate a) losing video"]


def test_camera_that_does_not_record(site: _Site) -> None:
    """Then the connection counts."""
    site.add("a")
    site.arrivals["a"] = Arrival(False, None, False)
    assert not site.wait(300)
    site.cameras["a"].connected = False
    assert site.wait(120) == ["1 camera (Gate a) offline"]


def test_drive_gets_full(site: _Site) -> None:
    """Low, then full, and one message when there is space again."""
    assert not site.wait(120)
    site.free = 40 * GB
    (title,) = site.wait(120)
    assert title.endswith("almost full")
    site.free = GB // 2
    (title,) = site.wait(600)
    assert title.endswith("is full")
    site.free = 40 * GB
    (title,) = site.wait(600)
    assert title.endswith("almost full")
    site.free = 500 * GB
    (title,) = site.wait(120)
    assert title.startswith("Enough space")
    assert not site.deleted


def test_makes_space_only_when_asked(site: _Site) -> None:
    """Then nobody has to be told, and only what is needed goes."""
    site.settings["disk_action"] = "delete_oldest"
    site.free = 60 * GB
    assert not site.wait(120)
    assert not site.deleted
    site.free = 40 * GB
    assert not site.wait(CHECK_SECONDS * 6)
    assert site.deleted == [15 * GB]


def test_tells_when_there_is_nothing_to_delete(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Something else fills the drive."""
    site.settings["disk_action"] = "delete_oldest"
    delete = MagicMock(return_value=0)
    monkeypatch.setattr(alert_monitor, "delete_oldest_continuous", delete)
    site.free = 40 * GB
    assert len(site.wait(120)) == 1
    # Looking through all recordings again a moment later finds nothing either
    delete.assert_called_once()
    site.wait(alert_monitor.NOTHING_TO_DELETE_SECONDS)
    assert delete.call_count == 2


def test_broken_part_does_not_silence_the_others(
    site: _Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cameras are still watched when the drives can not be read."""
    monkeypatch.setattr(
        site.monitor, "_recording_paths", MagicMock(side_effect=RuntimeError)
    )
    site.add("a")
    site.wait(60)
    assert site.wait(120, "a") == ["1 camera (Gate a) offline"]


def test_paused_notifications(site: _Site, monkeypatch: pytest.MonkeyPatch) -> None:
    """The bell still shows it."""
    monkeypatch.setattr(
        alert_monitor, "notifications_paused", lambda _vis, name: name == "a"
    )
    site.add("a", "b")
    site.wait(60)
    assert not site.wait(120, "a")
    assert len(site.monitor.recent(10)) == 1


def test_old_alerts_are_forgotten(site: _Site) -> None:
    """Open ones stay, however old they are."""
    old = utcnow() - datetime.timedelta(days=KEEP_DAYS + 1)
    with site.storage.get_session() as session:
        for closed_at in (None, old, utcnow()):
            session.add(
                Alerts(
                    kind="disk_low",
                    subjects={"C:": "C:"},
                    failing=[],
                    details={},
                    opened_at=old,
                    closed_at=closed_at,
                )
            )
        session.commit()
    site.wait(CHECK_SECONDS)
    assert len(_rows(site)) == 2
    assert site.monitor.recent(1)[0].closed_at is None


def test_users_only_see_their_cameras() -> None:
    """Not even the names of the others."""
    alert = Alert(
        AlertKind.CAMERA_OFFLINE, {"a": "Gate a", "b": "Vault"}, 1.0, failing={"a", "b"}
    )
    shown = as_dict(alert, {"a"})
    assert shown["title"] == "1 camera (Gate a) offline"
    assert shown["cameras"] == ["a"]
    assert "Vault" not in str(shown)


def test_send_alert_to_the_chosen_channels() -> None:
    """One that fails does not keep the others from sending."""
    vis = SimpleNamespace(data={})
    got = []
    done = threading.Event()

    def broken(*_args: Any) -> None:
        raise OSError

    notifications.register_alert_channel(vis, "broken", broken)
    notifications.register_alert_channel(
        vis, "good", lambda title, text, _alert: (got.append((title, text)), done.set())
    )
    notifications.register_alert_channel(vis, "off", MagicMock())
    chosen = ["broken", "good", "removed"]
    assert notifications.send_alert(vis, chosen, {}, "T", "M") == ["broken", "good"]
    assert done.wait(5)
    assert got == [("T", "M")]
    notifications.unregister_alert_channel(vis, "good")
    assert notifications.alert_channels(vis) == ["broken", "off"]


def test_battery_is_only_a_problem_while_cameras_record(site: _Site) -> None:
    """It empties, and then nothing is recorded any more."""
    site.battery = True
    assert not site.wait(120)
    assert not site.wifi.held
    site.add("a")
    assert site.wait(120) == ["This PC runs on battery"]
    assert site.wifi.held
    assert _open(site) == ["This PC runs on battery"]
    site.battery = False
    assert site.wait(120) == ["This PC is plugged in again"]
    assert not _open(site)


def test_cause_of_lost_video_is_added_later(site: _Site) -> None:
    """Looking at the way to the router takes half a minute."""
    site.add("a", "b")
    site.wait(300)
    site.quality = site.quality | {"poor": ["a"], "cause": "network"}
    site.wait(60)
    (alert,) = [as_dict(alert) for alert in site.monitor.recent(9)]
    assert "Settings > Health" in alert["message"]
    site.quality = site.quality | {"cause": "wifi_interrupted"}
    site.wait(9)
    (alert,) = [as_dict(alert) for alert in site.monitor.recent(9)]
    assert "The Wi-Fi of this PC is interrupted" in alert["message"]
    assert alert["title"] == "1 camera (Gate a) losing video"
