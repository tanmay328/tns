"""Watch whether the recordings of every camera are complete.

One monitor per TNS instance. Cameras join when their fragmenter starts and leave
when it stops, so idle, disabled and removed cameras are never judged.
"""

from __future__ import annotations

import logging
import math
import subprocess as sp
import threading
import time
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import TYPE_CHECKING, Any, Final, NamedTuple

import psutil
import requests
from apscheduler.jobstores.base import JobLookupError

from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT, GO2RTC_API_URL
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.exceptions import DomainNotRegisteredError
from tns.helpers.go2rtc_streams import make_substream_id
from tns.helpers.network_path import look_at_path
from tns.helpers.platform import find_ffmpeg_binary
from tns.helpers.stream_health import (
    RECOVERED_AFTER_SECONDS,
    UNSURE_OF_NETWORK,
    WINDOW_SECONDS,
    CameraQuality,
    CameraQualityTracker,
    Diagnosis,
    Measurement,
    Packet,
    Quality,
    QualitySnapshot,
    diagnose,
    measure_rates,
    with_path,
)
from tns.helpers.sub_stream_fallback import (
    RecordedCamera,
    SubStreamFallback,
    Switch,
)
from tns.helpers.video_arrival import ArrivalWatch, LateWatch

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import TNS
    from tns.helpers.network_path import Path

LOGGER = logging.getLogger(__name__)

DATA_STREAM_HEALTH: Final = "stream_health"
CHECK_INTERVAL_SECONDS: Final = 5
# go2rtc is asked less often than the recordings are judged.
TRAFFIC_EVERY_NTH_CHECK: Final = 2
# Costs a few milliseconds for all cameras together
LISTEN_INTERVAL_SECONDS: Final = 2
_JOB_ID: Final = "stream_health"
_LISTEN_JOB_ID: Final = "stream_health_listen"
_GO2RTC_TIMEOUT_SECONDS: Final = 2
_CPU_SAMPLES: Final = 12
# TNS restarts a camera that sends nothing. That must not reset what is known about it.
_RESTART_SECONDS: Final = 90.0
# A camera that sends nothing for this long is gone. A slow network only stalls it.
GONE_SECONDS: Final = 60.0
# The network of this PC is looked at this often while it may be to blame
PATH_AGAIN_SECONDS: Final = 120.0
PATH_VALID_SECONDS: Final = 300.0
# Until the measurements have forgotten that it was gone
_GONE_BEFORE_SECONDS: Final = WINDOW_SECONDS + RECOVERED_AFTER_SECONDS
# The sound can go on for a moment when the picture is held up
NO_PICTURE_PIECES: Final = 3
# Seconds between two starts of a recorder that saves no picture, doubled every time
_RESTART_RECORDER_SECONDS: Final = 30.0
_RESTART_RECORDER_MAX_SECONDS: Final = 600.0
MEASURE_SECONDS: Final = 6.0
# go2rtc may have to connect to the camera first.
_CONNECT_SECONDS: Final = 6.0
_CREATE_LOCK = threading.Lock()


@dataclass
class _NoPicture:
    """Pieces without a picture in a row, and when the recorder is started again."""

    pieces: int = 0
    restarts: int = 0
    next_restart: float = -math.inf


@dataclass
class _Traffic:
    """Received bytes of one go2rtc stream at the last look."""

    connection: tuple[Any, ...]
    received: int
    at: float
    mbps: float | None = None


class Arrival(NamedTuple):
    """What is known about the video of a camera.

    ``judged`` is false for cameras that are not meant to record. ``silent_since`` is
    the time of the last byte of a camera that is connected but sends nothing.
    """

    judged: bool
    saved_at: float | None
    receives: bool
    silent_since: float | None = None


def _connection_and_bytes(stream: Any) -> tuple[tuple[Any, ...], int]:
    """Return what identifies the current camera connection, and its byte count."""
    producers = stream.get("producers") if isinstance(stream, dict) else None
    ids: list[Any] = []
    received = 0
    for producer in producers if isinstance(producers, list) else []:
        if not isinstance(producer, dict):
            continue
        if producer.get("id") is not None:
            ids.append(producer["id"])
        count = producer.get("bytes_recv")
        if isinstance(count, int) and not isinstance(count, bool):
            received += count
    return tuple(ids), received


def _parse_packet(line: str, timebase: Fraction, now: float) -> Packet | None:
    """Parse a ``framecrc`` line: stream, dts, pts, duration, size, checksum."""
    fields = line.split(",")
    try:
        return Packet(now, float(int(fields[2]) * timebase), int(fields[4]))
    except (IndexError, ValueError):
        return None


def measure_stream(url: str, seconds: float = MEASURE_SECONDS) -> Measurement | None:
    """Look at a stream of the local go2rtc for a moment.

    FFmpeg prints the camera clock and the size of every frame when it arrives. The
    camera notices nothing of this, because go2rtc already receives the stream.
    """
    process = sp.Popen(
        [find_ffmpeg_binary() or "ffmpeg", "-nostdin", "-v", "error"]
        + ["-fflags", "nobuffer", "-rtsp_transport", "tcp"]
        + ["-fpsprobesize", "0", "-analyzeduration", "1000000", "-i", url]
        + ["-map", "0:v:0", "-c", "copy", "-flush_packets", "1"]
        + ["-f", "framecrc", "pipe:1"],
        stdin=sp.DEVNULL,
        stdout=sp.PIPE,
        stderr=sp.DEVNULL,
        text=True,
        creationflags=getattr(sp, "CREATE_NO_WINDOW", 0),
    )
    # Ends the loop below when nothing arrives any more
    deadline = threading.Timer(_CONNECT_SECONDS + seconds, process.kill)
    deadline.daemon = True
    deadline.start()
    packets: list[Packet] = []
    timebase: Fraction | None = None
    try:
        for line in process.stdout or ():
            now = time.monotonic()
            if line.startswith("#tb 0:"):
                timebase = Fraction(line.partition(":")[2].strip())
            elif timebase is not None and (
                packet := _parse_packet(line, timebase, now)
            ):
                packets.append(packet)
                if now - packets[0].arrived_at >= seconds:
                    break
        return measure_rates(packets, time.monotonic())
    finally:
        deadline.cancel()
        process.kill()
        process.communicate()


class StreamHealthMonitor:
    """Judge the recordings of all cameras and explain lost video."""

    def __init__(self, vis: TNS, clock: Callable[[], float] = time.monotonic) -> None:
        self._vis = vis
        self._clock = clock
        self._lock = threading.Lock()
        self._trackers: dict[str, CameraQualityTracker] = {}
        self._stopped: dict[str, tuple[CameraQualityTracker, float]] = {}
        self._traffic: dict[str, _Traffic] = {}
        self._saved_at: dict[str, float] = {}
        self._watch = ArrivalWatch()
        self._late = LateWatch()
        self._path: Path | None = None
        self._path_at = -math.inf
        self._looks_at_path = False
        self._gone_at: dict[str, float] = {}
        self._no_picture: dict[str, _NoPicture] = {}
        self._cpu: list[float] = []
        self._cpu_times = (0.0, 0.0)
        self._diagnosis: Diagnosis | None = None
        self._checks = 0
        self._scheduled = False
        self._measuring = False
        # Cameras that are judged by the recording of their sub stream
        self._on_sub_stream: set[str] = set()
        self._fallback = SubStreamFallback()
        self._switching = False

    def start_camera(self, identifier: str) -> None:
        """Expect recordings from a camera from now on."""
        now = self._clock()
        with self._lock:
            if identifier in self._trackers:
                return
            tracker, stopped_at = self._stopped.pop(identifier, (None, now))
            if tracker is None or now - stopped_at > _RESTART_SECONDS:
                tracker = CameraQualityTracker(now)
            else:
                tracker.add_reconnect(now)
            self._trackers[identifier] = tracker
            if self._scheduled:
                return
            self._scheduled = True
        for work, seconds, job_id in (
            (self.check, CHECK_INTERVAL_SECONDS, _JOB_ID),
            (self.listen, LISTEN_INTERVAL_SECONDS, _LISTEN_JOB_ID),
        ):
            self._vis.background_scheduler.add_job(
                work,
                "interval",
                seconds=seconds,
                id=job_id,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )

    def stop_camera(self, identifier: str) -> None:
        """Stop judging a camera that is not meant to record any more."""
        now = self._clock()
        with self._lock:
            tracker = self._trackers.pop(identifier, None)
            if tracker is not None:
                self._stopped[identifier] = (tracker, now)
            self._forget_stopped(now)
            self._traffic.pop(identifier, None)
            self._traffic.pop(make_substream_id(identifier), None)
            unused = self._scheduled and not self._trackers
            if unused:
                self._scheduled = False
                self._diagnosis = None
                self._watch.forget()
        for job_id in (_JOB_ID, _LISTEN_JOB_ID) if unused else ():
            try:
                self._vis.background_scheduler.remove_job(job_id)
            except JobLookupError:
                pass

    def _forget_stopped(self, now: float) -> None:
        for identifier, (_tracker, stopped_at) in list(self._stopped.items()):
            if now - stopped_at > _RESTART_SECONDS:
                del self._stopped[identifier]
                self._on_sub_stream.discard(identifier)
                self._saved_at.pop(identifier, None)
                self._gone_at.pop(identifier, None)
                self._no_picture.pop(identifier, None)

    def record_piece(
        self,
        identifier: str,
        start: float,
        duration: float,
        frames: int | None,
        *,
        sub_stream: bool = False,
    ) -> None:
        """Note a finished piece of a recording.

        A piece with sound but no picture counts as nothing saved.
        """
        if frames == 0:
            self._note_no_picture(identifier)
            return
        with self._lock:
            self._no_picture.pop(identifier, None)
            tracker = self._trackers.get(identifier)
            if tracker is not None:
                self._saved_at[identifier] = self._clock()
            switched = identifier in self._on_sub_stream
            # The last piece of the other stream can arrive after a switch
            if tracker is not None and sub_stream == switched:
                tracker.add_piece(start, duration, frames, self._clock())

    def _note_no_picture(self, identifier: str) -> None:
        """Start the recorder of a camera again that keeps saving only sound."""
        now = self._clock()
        with self._lock:
            if identifier not in self._trackers:
                return
            state = self._no_picture.setdefault(identifier, _NoPicture())
            state.pieces += 1
            if state.pieces < NO_PICTURE_PIECES or now < state.next_restart:
                return
            state.pieces = 0
            state.next_restart = now + min(
                _RESTART_RECORDER_SECONDS * 2**state.restarts,
                _RESTART_RECORDER_MAX_SECONDS,
            )
            state.restarts += 1
        restart = getattr(self.cameras().get(identifier), "restart_recorder", None)
        if not callable(restart):
            return
        LOGGER.warning(
            "Camera %s records sound without a picture, its recorder is started again",
            identifier,
        )
        # Waits for the recorder to finish its last piece
        threading.Thread(
            target=restart, name="tns.stream_health.restart", daemon=True
        ).start()

    def check(self) -> None:
        """Judge every camera again and log what changed."""
        self._checks += 1
        if self._checks % TRAFFIC_EVERY_NTH_CHECK == 1:
            self._measure_traffic()
        self._cpu = [*self._cpu, self._cpu_percent()][-_CPU_SAMPLES:]

        cameras = self.cameras()
        now = self._clock()
        evidence: list[CameraQuality] = []
        with self._lock:
            self._forget_stopped(now)
            self._notice_switched_streams(cameras, now)
            # Cameras give up quality for complete recordings then
            strict = bool(self._on_sub_stream) or self._fallback.has_recent_return(now)
            for identifier, tracker in self._trackers.items():
                camera = cameras.get(identifier)
                before = tracker.snapshot().quality
                try:
                    latest = tracker.evaluate(
                        _announced_fps(camera), now, strict=strict
                    )
                except Exception:  # pylint: disable=broad-except
                    LOGGER.debug("Could not judge %s", identifier, exc_info=True)
                    continue
                evidence.append(self._evidence(identifier, _host(camera), now))
                if latest.quality is not before and Quality.POOR in (
                    latest.quality,
                    before,
                ):
                    _log_change(identifier, latest)
            unsure = diagnose(evidence, sum(self._cpu) / len(self._cpu))
            path = self._path if now - self._path_at < PATH_VALID_SECONDS else None
            self._diagnosis = with_path(unsure, path)
        self._measure_next()
        if unsure is not None and unsure.cause in UNSURE_OF_NETWORK:
            self._look_at_path(unsure, cameras, now)
            if path is None and self._looks_at_path:
                # Less detail does not help if the Wi-Fi is interrupted
                return
        self._switch_next(cameras)

    def _look_at_path(
        self, diagnosis: Diagnosis, cameras: dict[str, Any], now: float
    ) -> None:
        """Look now and then if the network of this PC is to blame."""
        if self._looks_at_path or now - self._path_at < PATH_AGAIN_SECONDS:
            return
        host = next(
            (
                host
                for identifier in diagnosis.cameras
                if (host := _host(cameras.get(identifier))) is not None
            ),
            None,
        )
        if host is None:
            return
        self._looks_at_path = True

        def look() -> None:
            path = None
            try:
                path = look_at_path(host)
            finally:
                with self._lock:
                    self._path, self._path_at = path, self._clock()
                    self._looks_at_path = False

        threading.Thread(
            target=look, name="tns.stream_health.path", daemon=True
        ).start()

    def _notice_switched_streams(self, cameras: dict[str, Any], now: float) -> None:
        """Start over with cameras that record their other stream by now."""
        for identifier in self._trackers:
            switched = _records_sub_stream(cameras.get(identifier))
            if switched == (identifier in self._on_sub_stream):
                continue
            self._trackers[identifier] = CameraQualityTracker(now)
            if switched:
                self._on_sub_stream.add(identifier)
            else:
                self._on_sub_stream.remove(identifier)

    def _evidence(self, identifier: str, host: str | None, now: float) -> CameraQuality:
        """Return what one camera tells about the reason for lost video."""
        evidence = self._trackers[identifier].evidence(identifier, host, now)
        names = (identifier, make_substream_id(identifier))
        silent_since = self._watch.silent_since(names)
        if silent_since is not None and now - silent_since >= GONE_SECONDS:
            self._gone_at[identifier] = now
        gone_for = now - self._gone_at.get(identifier, -math.inf)
        if evidence.quality is Quality.POOR and gone_for < _GONE_BEFORE_SECONDS:
            # Unplugged, which says nothing about the connection of the others
            return replace(evidence, quality=Quality.UNKNOWN)
        if identifier in self._on_sub_stream and evidence.quality is Quality.OK:
            # That the sub stream gets through does not mean that the connection is fine
            return replace(evidence, quality=Quality.UNKNOWN)
        return evidence

    def _switch_next(self, cameras: dict[str, Any]) -> None:
        """Let one camera record its other stream when the connection asks for that."""
        if self._switching or not (self._diagnosis or self._on_sub_stream):
            return
        # pylint: disable-next=import-outside-toplevel
        from tns.helpers.recording_config import (  # noqa: PLC0415
            get_slow_network_settings,
        )

        settings = get_slow_network_settings(self._vis)
        wanted = settings["action"] == "sub_stream"
        with self._lock:
            recorded = [
                RecordedCamera(
                    identifier,
                    _host(camera),
                    allowed=wanted
                    and camera.can_record_sub_stream
                    and identifier not in settings["full_quality"],
                    on_sub_stream=identifier in self._on_sub_stream,
                    quality=tracker.snapshot(),
                    mbps=self._mbps(identifier),
                )
                for identifier, tracker in self._trackers.items()
                if (camera := cameras.get(identifier)) is not None
            ]
            switch = self._fallback.next_switch(
                recorded, self._diagnosis, self._clock()
            )
        if switch is None:
            return
        self._switching = True
        # Waits for the recorder to finish its last piece
        threading.Thread(
            target=self._switch_stream,
            args=(cameras[switch.identifier], switch),
            name="tns.stream_health.switch",
            daemon=True,
        ).start()

    def _switch_stream(self, camera: Any, switch: Switch) -> None:
        if switch.to_sub_stream:
            LOGGER.warning(
                "Camera %s records its sub stream until the network has recovered",
                switch.identifier,
            )
        elif switch.sub_stream_fails:
            LOGGER.warning(
                "Camera %s records its main stream again, nothing came from its sub "
                "stream",
                switch.identifier,
            )
        else:
            LOGGER.info("Camera %s records its main stream again", switch.identifier)
        try:
            camera.record_sub_stream(switch.to_sub_stream)
        except Exception:  # pylint: disable=broad-except
            LOGGER.exception("Could not switch the stream of %s", switch.identifier)
        finally:
            self._switching = False

    def _recorded_name(self, identifier: str) -> str:
        """Return the name go2rtc knows the recorded stream of a camera by."""
        if identifier in self._on_sub_stream:
            return make_substream_id(identifier)
        return identifier

    def _mbps(self, identifier: str) -> float | None:
        traffic = self._traffic.get(self._recorded_name(identifier))
        return traffic.mbps if traffic else None

    def _measure_next(self) -> None:
        """Look at the stream that has waited longest, one at a time."""
        now = self._clock()
        with self._lock:
            waiting: list[tuple[float, str]] = []
            for identifier, tracker in self._trackers.items():
                if not tracker.wants_measurement(now):
                    continue
                name = self._recorded_name(identifier)
                # A recorder that is not connected through go2rtc would make this a
                # second connection to the camera, which may be what overloads it.
                if name in self._traffic or tracker.is_silent(now):
                    waiting.append((tracker.measured_at or 0.0, identifier))
                else:
                    tracker.add_measurement(None, now)
            if self._measuring or not waiting:
                return
            self._measuring = True
        threading.Thread(
            target=self._measure,
            args=(min(waiting)[1],),
            name="tns.stream_health.measure",
            daemon=True,
        ).start()

    def _measure(self, identifier: str) -> None:
        measurement = None
        name = self._recorded_name(identifier)
        try:
            url = self._restream_url(name)
            if url is not None:
                measurement = measure_stream(url)
        except (OSError, ValueError) as err:
            LOGGER.debug("Could not measure the stream %s: %s", name, err)
        finally:
            LOGGER.debug("Measured the stream %s: %s", name, measurement)
            with self._lock:
                self._measuring = False
                tracker = self._trackers.get(identifier)
                # The camera may record its other stream by now
                if tracker is not None and name == self._recorded_name(identifier):
                    tracker.add_measurement(measurement, self._clock())
        self._measure_next()

    def _restream_url(self, name: str) -> str | None:
        go2rtc = self._vis.data.get(GO2RTC_COMPONENT)
        getter = getattr(go2rtc, "get_restream_rtsp_url", None)
        url = getter(name) if callable(getter) else None
        return url if isinstance(url, str) else None

    def _cpu_percent(self) -> float:
        """Return the CPU load since the last check.

        psutil.cpu_percent() keeps one global baseline that the health page uses too.
        """
        times = psutil.cpu_times()
        idle = times.idle + getattr(times, "iowait", 0.0)
        total = sum(times)
        last_idle, last_total = self._cpu_times
        self._cpu_times = (idle, total)
        if last_total <= 0 or total <= last_total:
            return 0.0
        return 100.0 * (1 - (idle - last_idle) / (total - last_total))

    def cameras(self) -> dict[str, Any]:
        """Return the cameras that are set up."""
        try:
            return dict(self._vis.get_registered_identifiers(CAMERA_DOMAIN))
        except DomainNotRegisteredError:
            return {}

    def _go2rtc_runs(self) -> bool:
        go2rtc = self._vis.data.get(GO2RTC_COMPONENT)
        return bool(getattr(go2rtc, "is_running", False))

    @staticmethod
    def _read_streams() -> dict[str, Any] | None:
        """Return what go2rtc knows about all streams, None if it does not answer."""
        try:
            response = requests.get(
                f"{GO2RTC_API_URL}/api/streams", timeout=_GO2RTC_TIMEOUT_SECONDS
            )
            response.raise_for_status()
            streams = response.json()
        except (requests.RequestException, ValueError) as err:
            LOGGER.debug("Could not read go2rtc traffic: %s", err)
            return None
        return streams if isinstance(streams, dict) else None

    def listen(self) -> None:
        """Notice cameras that are connected but do not send anything any more."""
        streams = self._read_streams() if self._go2rtc_runs() else None
        with self._lock:
            if streams is None:
                self._watch.forget()
                self._late.forget()
                return
            received: dict[str, int | None] = {}
            connected: dict[str, tuple[tuple[Any, ...], int]] = {}
            for identifier in self._trackers:
                for name in (identifier, make_substream_id(identifier)):
                    connection, count = _connection_and_bytes(streams.get(name))
                    received[name] = count if connection else None
                    if connection:
                        connected[name] = connection, count
            now = self._clock()
            self._watch.look(received, now)
            self._late.look(connected, now)

    def _measure_traffic(self) -> None:
        """Read how much go2rtc received per stream, and spot new connections."""
        if not self._go2rtc_runs():
            with self._lock:
                self._traffic.clear()
            return
        streams = self._read_streams()
        if streams is None:
            return
        now = self._clock()
        with self._lock:
            for identifier, tracker in self._trackers.items():
                for name in (identifier, make_substream_id(identifier)):
                    reconnected = self._update_traffic(name, streams.get(name), now)
                    if reconnected and name == self._recorded_name(identifier):
                        tracker.add_reconnect(now)

    def _update_traffic(self, name: str, stream: Any, now: float) -> bool:
        """Store the traffic of a stream and return if it was connected again."""
        connection, received = _connection_and_bytes(stream)
        last = self._traffic.get(name)
        if not connection and not received:
            self._traffic.pop(name, None)
            return last is not None
        current = _Traffic(connection, received, now)
        reconnected = last is not None and (
            last.connection != connection or received < last.received
        )
        if last is not None and not reconnected and now > last.at:
            current.mbps = (received - last.received) * 8 / 1e6 / (now - last.at)
        self._traffic[name] = current
        return reconnected

    def arrival(self, identifier: str) -> Arrival:
        """Return if video arrives from a camera, and when it was last saved."""
        with self._lock:
            return Arrival(
                identifier in self._trackers,
                self._saved_at.get(identifier),
                (self._mbps(identifier) or 0.0) > 0,
                self._watch.silent_since((identifier, make_substream_id(identifier))),
            )

    def quality(self, identifier: str) -> Quality:
        """Return the quality of the recording of one camera."""
        with self._lock:
            tracker = self._trackers.get(identifier)
            return tracker.snapshot().quality if tracker else Quality.UNKNOWN

    def camera_details(self, identifier: str) -> dict[str, Any]:
        """Return the figures of one camera for the health page."""
        with self._lock:
            tracker = self._trackers.get(identifier)
            snapshot = tracker.snapshot() if tracker else QualitySnapshot()
            switched = tracker is not None and identifier in self._on_sub_stream
            rates = [
                traffic.mbps
                for name in (identifier, make_substream_id(identifier))
                if (traffic := self._traffic.get(name)) is not None
                and traffic.mbps is not None
            ]
        return {
            "recording_quality": snapshot.quality.value,
            "records_sub_stream": switched,
            "saved_fps": _rounded(snapshot.saved_fps),
            # Late frames can arrive on top of the others for a while
            "expected_fps": _rounded(
                snapshot.expected_fps
                and max(snapshot.expected_fps, snapshot.saved_fps or 0.0)
            ),
            "receive_mbps": _rounded(sum(rates)) if rates else None,
        }

    def summary(
        self, allowed: set[str] | None = None, *, with_hosts: bool = False
    ) -> dict[str, Any]:
        """Return how many cameras lose video and why.

        ``allowed`` limits the answer to cameras a user may see. Addresses are only
        included when asked for, since they are for administrators.
        """
        with self._lock:
            diagnosis = self._diagnosis
            judged = [
                identifier
                for identifier, tracker in self._trackers.items()
                if tracker.snapshot().quality is not Quality.UNKNOWN
                and (allowed is None or identifier in allowed)
            ]
            on_sub_stream = [
                identifier
                for identifier in self._trackers
                if identifier in self._on_sub_stream
                and (allowed is None or identifier in allowed)
            ]
            reconnecting = {
                identifier
                for identifier, tracker in self._trackers.items()
                if tracker.reconnects
            }
            late = [
                identifier
                for identifier, tracker in self._trackers.items()
                if tracker.snapshot().quality is not Quality.POOR
                and self._late.is_late(self._recorded_name(identifier))
                and (allowed is None or identifier in allowed)
            ]
        poor = [
            identifier
            for identifier in (diagnosis.cameras if diagnosis else ())
            if allowed is None or identifier in allowed
        ]
        result: dict[str, Any] = {
            "judged": len(judged),
            "poor": poor,
            "not_saved": [
                identifier
                for identifier in (diagnosis.not_saved if diagnosis else ())
                if identifier in poor
            ],
            "on_sub_stream": sorted(on_sub_stream),
            # Those of the poor ones whose connection breaks, not only single pictures
            "reconnecting": [name for name in poor if name in reconnecting],
            # Nothing is lost here, but live view can stand still
            "late": sorted(late),
            "cause": diagnosis.cause.value if diagnosis and poor else None,
        }
        if with_hosts:
            result["hosts"] = list(diagnosis.hosts) if diagnosis and poor else []
        return result


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def _records_sub_stream(camera: Any) -> bool:
    return getattr(camera, "records_sub_stream", False) is True


def _announced_fps(camera: Any) -> float | None:
    """Return the frame rate the recorded stream of a camera announces."""
    stream = getattr(camera, "stream", None)
    if _records_sub_stream(camera):
        recorded = getattr(stream, "recorded_stream", None)
    else:
        recorded = getattr(stream, "mainstream", None)
    fps = getattr(recorded, "fps", None)
    if isinstance(fps, (int, float)) and not isinstance(fps, bool) and fps > 0:
        return float(fps)
    return None


def _host(camera: Any) -> str | None:
    config = getattr(camera, "config", None)
    host = config.get("host") if isinstance(config, dict) else None
    return host.strip().lower() if isinstance(host, str) and host.strip() else None


def _log_change(identifier: str, snapshot: QualitySnapshot) -> None:
    if snapshot.quality is Quality.POOR:
        LOGGER.warning(
            "Camera %s is losing video: %.1f of %.1f frames per second are saved",
            identifier,
            snapshot.saved_fps or 0.0,
            snapshot.expected_fps or 0.0,
        )
    else:
        LOGGER.info("The recording of camera %s is complete again", identifier)


def get_stream_health_monitor(vis: TNS) -> StreamHealthMonitor:
    """Return the monitor of a TNS instance, creating it on first use."""
    with _CREATE_LOCK:
        monitor = vis.data.get(DATA_STREAM_HEALTH)
        if not isinstance(monitor, StreamHealthMonitor):
            monitor = StreamHealthMonitor(vis)
            vis.data[DATA_STREAM_HEALTH] = monitor
        return monitor
