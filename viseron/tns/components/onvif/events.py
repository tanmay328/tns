"""Shared per-host ONVIF PullPoint event subscription and routing."""

from __future__ import annotations

import logging
import re
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

try:
    from zeep.exceptions import Fault as ZeepFault
except ImportError:
    ZeepFault = None  # type: ignore[assignment, misc]

try:
    from onvif import ONVIFOperationException  # type: ignore[attr-defined]
except ImportError:

    class ONVIFOperationException(Exception):  # type: ignore[no-redef]
        """Fallback exception when onvif-python is not installed."""


if TYPE_CHECKING:
    from collections.abc import Iterator

    from onvif import ONVIFClient  # type: ignore[attr-defined]

LOGGER = logging.getLogger(__name__)

_MAX_NVR_CHANNELS = 64
_DEFAULT_POLL_TIMEOUT_SECONDS = 5
_DEFAULT_MESSAGE_LIMIT = 64
_DEFAULT_RENEW_INTERVAL_SECONDS = 45.0
_DEFAULT_UNSUBSCRIBE_TIMEOUT_SECONDS = 2.0
_THREAD_JOIN_TIMEOUT_SECONDS = 2.5
_MIN_CHANNEL_TOKEN_DIGITS_HUNDREDS = 3
# After force-kill / NVR subscription stalls, PullMessages can succeed forever
# with zero NotificationMessages. Re-create the PullPoint if we go this long
# without any notification while cameras are registered.
_STALE_SUBSCRIPTION_SECONDS = 90.0
_UNMATCHED_LOG_COOLDOWN_SECONDS = 30.0

_SUPPORTED_MOTION_TOPICS: tuple[str, ...] = (
    "ruleengine/cellmotiondetector/motion",
    "videosource/motionalarm",
    "ruleengine/motionregiondetector/motion",
)

_SOURCE_TOKEN_KEYS: tuple[str, ...] = (
    "VideoSourceConfigurationToken",
    "VideoSourceToken",
    "Source",
    "InputToken",
    "ChannelToken",
    "Channel",
    "VideoSource",
)

_DATA_MOTION_KEYS: tuple[str, ...] = (
    "IsMotion",
    "State",
    "Motion",
    "Active",
)

_PATH_CHANNEL_RES: tuple[re.Pattern[str], ...] = (
    re.compile(r"/unicast/c(\d+)/", re.IGNORECASE),
    re.compile(r"[?&](?:channel|ch)=(\d+)", re.IGNORECASE),
    re.compile(r"/streaming/channels/(\d+)0\d(?:/|\?|$)", re.IGNORECASE),
    re.compile(r"/ch(?:id=)?(\d+)(?:/|&|\?|$)", re.IGNORECASE),
    re.compile(r"/ch(\d+)(?:/|\?|$)", re.IGNORECASE),
)

_TOKEN_PREFIX_CHANNEL_RE = re.compile(
    r"(?:channel|chan|ch|video_?source|source|vsc|vs|cam|input)[ _-]*0*(\d+)",
    re.IGNORECASE,
)
_TRAILING_DIGITS_RE = re.compile(r"(\d+)$")

_TRUE_STRINGS: frozenset[str] = frozenset({"true", "1", "yes", "on"})
_FALSE_STRINGS: frozenset[str] = frozenset({"false", "0", "no", "off"})

_UNSUPPORTED_MARKERS: tuple[str, ...] = (
    "actionnotsupported",
    "not implemented",
    "notimplemented",
    "methodnotfound",
    "not supported",
    "unsupported",
    "400",
    "404",
    "501",
    "bad request",
    "not found",
)


class _SuppressCurrentThreadFilter(logging.Filter):
    """Filter out noisy third-party ONVIF probe logs for one thread only."""

    def __init__(self, thread_id: int) -> None:
        super().__init__()
        self._thread_id = thread_id

    def filter(self, record: logging.LogRecord) -> bool:
        return record.thread != self._thread_id


@contextmanager
def _suppress_onvif_probe_logs() -> Iterator[None]:
    """Suppress expected third-party onvif-python error logs during probes."""
    tid = threading.get_ident()
    log_filter = _SuppressCurrentThreadFilter(tid)
    loggers = [
        logging.getLogger("onvif.utils.service"),
        logging.getLogger("onvif.client"),
    ]
    for lgr in loggers:
        lgr.addFilter(log_filter)
    try:
        yield
    finally:
        for lgr in loggers:
            lgr.removeFilter(log_filter)


def _attr_or_key(obj: Any, name: str, default: Any = None) -> Any:
    """Read attribute or dict key from Zeep object, dict, or namespace."""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _local_tag_name(tag: Any) -> str:
    """Return XML local tag name stripped of Clark-notation namespace."""
    if not isinstance(tag, str):
        return ""
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    if ":" in tag:
        return tag.rsplit(":", 1)[-1]
    return tag


def _is_xml_element(obj: Any) -> bool:
    """Return True when obj is an lxml or stdlib ElementTree XML element."""
    return hasattr(obj, "tag") and hasattr(obj, "iter") and hasattr(obj, "attrib")


def _normalize_topic(raw_topic: Any) -> str:
    """Extract and normalize an ONVIF Topic string without namespace prefixes."""
    if raw_topic is None:
        return ""
    text: Any = raw_topic
    if _is_xml_element(raw_topic):
        text = raw_topic.text or ""
    elif not isinstance(raw_topic, str):
        val = _attr_or_key(raw_topic, "_value_1")
        if val is None:
            val = _attr_or_key(raw_topic, "text")
        text = val if isinstance(val, str) else str(raw_topic)

    if not isinstance(text, str):
        return ""
    parts = [part.split(":", 1)[-1].strip().lower() for part in text.split("/")]
    return "/".join(part for part in parts if part)


def _is_motion_topic(raw_topic: Any) -> bool:
    """Return True if the ONVIF topic corresponds to a motion event."""
    normalized = _normalize_topic(raw_topic)
    if not normalized:
        return False
    return any(
        normalized == topic or normalized.endswith(f"/{topic}")
        for topic in _SUPPORTED_MOTION_TOPICS
    )


def _parse_bool_value(raw_value: Any) -> bool | None:
    """Parse boolean motion state from bool, int, or ONVIF SimpleItem string."""
    if isinstance(raw_value, bool):
        return raw_value
    if isinstance(raw_value, int):
        if raw_value in (0, 1):
            return bool(raw_value)
        return None
    if isinstance(raw_value, str):
        lowered = raw_value.strip().lower()
        if lowered in _TRUE_STRINGS:
            return True
        if lowered in _FALSE_STRINGS:
            return False
    return None


def _collect_simple_items(section: Any) -> dict[str, Any]:
    """Collect Name -> Value pairs from a Source or Data container."""
    items: dict[str, Any] = {}
    if section is None:
        return items

    if _is_xml_element(section):
        for elem in section.iter():
            if _local_tag_name(elem.tag) == "SimpleItem":
                name = elem.attrib.get("Name")
                value = elem.attrib.get("Value")
                if name and value is not None:
                    items[str(name)] = value
        return items

    if isinstance(section, dict):
        raw_items = section.get("SimpleItem")
        if raw_items is None:
            for key, val in section.items():
                if key not in ("ElementItem", "_value_1", "Extension"):
                    items[str(key)] = val
            return items
    else:
        raw_items = getattr(section, "SimpleItem", None)

    if raw_items is None:
        return items

    item_list = raw_items if isinstance(raw_items, (list, tuple)) else [raw_items]
    for item in item_list:
        name = _attr_or_key(item, "Name")
        value = _attr_or_key(item, "Value")
        if name is not None and value is not None:
            items[str(name)] = value
    return items


def _extract_notification_fields(
    message: Any,
) -> tuple[str | None, list[str], bool | None]:
    """Extract (topic, source_tokens, motion_state) from a NotificationMessage."""
    raw_topic = _attr_or_key(message, "Topic")
    if not _is_motion_topic(raw_topic):
        return None, [], None
    topic = _normalize_topic(raw_topic)

    msg_wrapper = _attr_or_key(message, "Message")
    if msg_wrapper is None:
        return topic, [], None

    payload = _attr_or_key(msg_wrapper, "_value_1", msg_wrapper)
    if payload is None:
        payload = msg_wrapper

    source_items: dict[str, Any] = {}
    data_items: dict[str, Any] = {}

    if _is_xml_element(payload):
        for child in payload.iter():
            local = _local_tag_name(child.tag)
            if local == "Source":
                source_items.update(_collect_simple_items(child))
            elif local == "Data":
                data_items.update(_collect_simple_items(child))
    else:
        source_sec = _attr_or_key(payload, "Source")
        data_sec = _attr_or_key(payload, "Data")
        if source_sec is None and isinstance(msg_wrapper, dict):
            source_sec = msg_wrapper.get("Source")
        if data_sec is None and isinstance(msg_wrapper, dict):
            data_sec = msg_wrapper.get("Data")
        source_items = _collect_simple_items(source_sec)
        data_items = _collect_simple_items(data_sec)

    source_tokens: list[str] = []
    for key in _SOURCE_TOKEN_KEYS:
        val = source_items.get(key)
        if val is not None:
            text = str(val).strip()
            if text and text not in source_tokens:
                source_tokens.append(text)
    if not source_tokens:
        for val in source_items.values():
            text = str(val).strip()
            if text and text not in source_tokens:
                source_tokens.append(text)

    motion_state: bool | None = None
    for key in _DATA_MOTION_KEYS:
        if key in data_items:
            motion_state = _parse_bool_value(data_items[key])
            if motion_state is not None:
                break

    return topic, source_tokens, motion_state


def extract_channel_index_from_rtsp_path(rtsp_path: str | None) -> int | None:
    """Extract 1-based channel number from an RTSP URL or path."""
    if not rtsp_path:
        return None
    for pattern in _PATH_CHANNEL_RES:
        match = pattern.search(rtsp_path)
        if match:
            num = int(match.group(1))
            if 1 <= num <= _MAX_NVR_CHANNELS:
                return num
    return None


def extract_channel_index_from_token(token: str | None) -> int | None:
    """Extract 1-based channel number from an ONVIF source/configuration token."""
    if not token:
        return None
    cleaned = token.strip()
    if not cleaned:
        return None

    prefix_match = _TOKEN_PREFIX_CHANNEL_RE.search(cleaned)
    if prefix_match:
        digits = prefix_match.group(1)
        if len(digits) >= _MIN_CHANNEL_TOKEN_DIGITS_HUNDREDS and digits.endswith("00"):
            num = int(digits[:-2])
        else:
            num = int(digits)
        if 1 <= num <= _MAX_NVR_CHANNELS:
            return num

    digits_match = _TRAILING_DIGITS_RE.search(cleaned)
    if digits_match:
        digits = digits_match.group(1)
        if len(digits) >= _MIN_CHANNEL_TOKEN_DIGITS_HUNDREDS and digits.endswith("00"):
            num = int(digits[:-2])
            if 1 <= num <= _MAX_NVR_CHANNELS:
                return num
        if len(digits) >= _MIN_CHANNEL_TOKEN_DIGITS_HUNDREDS:
            candidate = int(digits[:-2])
            if 1 <= candidate <= _MAX_NVR_CHANNELS:
                return candidate
        num = int(digits)
        if 1 <= num <= _MAX_NVR_CHANNELS:
            return num

    return None


def _format_error_reason(err: BaseException) -> str:
    """Format a concise, single-line failure reason string."""
    detail = str(err).strip() or type(err).__name__
    return f"{type(err).__name__}: {detail}" if detail != type(err).__name__ else detail


def _is_unsupported_error(err: BaseException) -> bool:
    """Return True when exception indicates PullPoint Events are unsupported."""
    if ZeepFault is not None and isinstance(err, ZeepFault):
        return True
    if isinstance(
        err,
        (
            ONVIFOperationException,
            ConnectionError,
            TimeoutError,
            OSError,
            RuntimeError,
        ),
    ):
        return True
    lowered = str(err).lower()
    return any(marker in lowered for marker in _UNSUPPORTED_MARKERS)


@dataclass
class _CameraEventTarget:
    """Registered camera target on a shared HostPullPointSubscriber."""

    camera_identifier: str
    callback: Callable[[bool], None]
    on_unsupported: Callable[[str], None]
    channel_token: str | None = None
    source_tokens: set[str] = field(default_factory=set)
    channel_index: int | None = None


class HostPullPointSubscriber:
    """Shared ONVIF PullPoint Events subscriber for all channels on one host."""

    def __init__(
        self,
        *,
        host: str,
        port: int,
        username: str,
        password_digest: str,
        client_factory: Callable[[], ONVIFClient],
        poll_timeout_seconds: int = _DEFAULT_POLL_TIMEOUT_SECONDS,
        message_limit: int = _DEFAULT_MESSAGE_LIMIT,
        renew_interval_seconds: float = _DEFAULT_RENEW_INTERVAL_SECONDS,
        unsubscribe_timeout_seconds: float = _DEFAULT_UNSUBSCRIBE_TIMEOUT_SECONDS,
    ) -> None:
        self.host = host
        self.port = int(port)
        self.username = username
        self.password_digest = password_digest
        self._client_factory = client_factory
        self._poll_timeout_seconds = max(1, int(poll_timeout_seconds))
        self._message_limit = max(1, int(message_limit))
        self._renew_interval_seconds = max(5.0, float(renew_interval_seconds))
        self._unsubscribe_timeout_seconds = max(0.5, float(unsubscribe_timeout_seconds))

        self._lock = threading.RLock()
        self._targets: dict[str, _CameraEventTarget] = {}
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._pullpoint: Any = None
        self._subscription: Any = None
        self._events_supported: bool | None = None
        self._unsupported_reason: str | None = None
        self._notified_unsupported: set[str] = set()

    @property
    def host_key(self) -> tuple[str, int, str, str]:
        """Return unique credential/host key for this subscriber."""
        return (self.host, self.port, self.username, self.password_digest)

    @property
    def events_supported(self) -> bool | None:
        """Return whether ONVIF PullPoint events are supported on this host."""
        return self._events_supported

    @property
    def target_count(self) -> int:
        """Return number of registered camera channels."""
        with self._lock:
            return len(self._targets)

    def register_camera(
        self,
        camera_identifier: str,
        callback: Callable[[bool], None],
        on_unsupported: Callable[[str], None],
        *,
        channel_token: str | None = None,
        source_tokens: Iterable[str] = (),
        channel_index: int | None = None,
    ) -> None:
        """Register a camera channel to receive PullPoint motion events."""
        tokens = {
            tok.strip()
            for tok in source_tokens
            if isinstance(tok, str) and tok.strip()
        }
        if channel_token and channel_token.strip():
            tokens.add(channel_token.strip())

        resolved_index = channel_index
        if resolved_index is None and channel_token:
            resolved_index = extract_channel_index_from_token(channel_token)
        if resolved_index is None:
            for tok in tokens:
                resolved_index = extract_channel_index_from_token(tok)
                if resolved_index is not None:
                    break

        notify_reason: str | None = None
        with self._lock:
            self._targets[camera_identifier] = _CameraEventTarget(
                camera_identifier=camera_identifier,
                callback=callback,
                on_unsupported=on_unsupported,
                channel_token=channel_token.strip() if channel_token else None,
                source_tokens=tokens,
                channel_index=resolved_index,
            )
            if (
                self._events_supported is False
                and camera_identifier not in self._notified_unsupported
            ):
                self._notified_unsupported.add(camera_identifier)
                notify_reason = (
                    self._unsupported_reason or "ONVIF PullPoint unsupported"
                )

        if notify_reason is not None:
            on_unsupported(notify_reason)

    def update_camera_tokens(
        self,
        camera_identifier: str,
        *,
        channel_token: str | None = None,
        source_tokens: Iterable[str] = (),
        channel_index: int | None = None,
    ) -> None:
        """Update discovered source tokens or channel index for a registered camera."""
        with self._lock:
            target = self._targets.get(camera_identifier)
            if target is None:
                return
            if channel_token and channel_token.strip():
                target.channel_token = channel_token.strip()
                target.source_tokens.add(channel_token.strip())
            for tok in source_tokens:
                if isinstance(tok, str) and tok.strip():
                    target.source_tokens.add(tok.strip())
            if channel_index is not None:
                target.channel_index = channel_index
            elif target.channel_index is None:
                for tok in target.source_tokens:
                    idx = extract_channel_index_from_token(tok)
                    if idx is not None:
                        target.channel_index = idx
                        break

    def unregister_camera(self, camera_identifier: str) -> bool:
        """Unregister a camera channel; return True if no channels remain."""
        with self._lock:
            self._targets.pop(camera_identifier, None)
            self._notified_unsupported.discard(camera_identifier)
            return len(self._targets) == 0

    def start(self) -> None:
        """Start background PullPoint worker thread if not already running."""
        with self._lock:
            if self._events_supported is False:
                return
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._run_loop,
                name=f"tns.onvif.events.{self.host}:{self.port}",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        """Stop background PullPoint loop and send best-effort Unsubscribe."""
        self._stop_event.set()
        with self._lock:
            pullpoint = self._pullpoint
            subscription = self._subscription
            self._pullpoint = None
            self._subscription = None
            thread = self._thread
            self._thread = None

        self._unsubscribe_best_effort(pullpoint, subscription)

        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=_THREAD_JOIN_TIMEOUT_SECONDS)

    def _unsubscribe_best_effort(self, pullpoint: Any, subscription: Any) -> None:
        """Send ONVIF Unsubscribe with a strict bounded timeout."""
        unsub_call = None
        if pullpoint is not None and callable(getattr(pullpoint, "Unsubscribe", None)):
            unsub_call = pullpoint.Unsubscribe
        elif subscription is not None and callable(
            getattr(subscription, "Unsubscribe", None)
        ):
            unsub_call = subscription.Unsubscribe

        if unsub_call is None:
            return

        def _do_unsubscribe() -> None:
            try:
                with _suppress_onvif_probe_logs():
                    unsub_call()
            except Exception as err:  # pylint: disable=broad-exception-caught
                LOGGER.debug(
                    "ONVIF Unsubscribe error for %s:%s: %s",
                    self.host,
                    self.port,
                    err,
                )

        unsub_thread = threading.Thread(
            target=_do_unsubscribe,
            name=f"tns.onvif.unsubscribe.{self.host}:{self.port}",
            daemon=True,
        )
        unsub_thread.start()
        unsub_thread.join(timeout=self._unsubscribe_timeout_seconds)

    def _mark_unsupported(self, reason: str) -> None:
        """Mark host as lacking PullPoint motion support and notify all cameras."""
        pending_callbacks: list[Callable[[str], None]] = []
        with self._lock:
            self._events_supported = False
            self._unsupported_reason = reason
            for cam_id, target in self._targets.items():
                if cam_id not in self._notified_unsupported:
                    self._notified_unsupported.add(cam_id)
                    pending_callbacks.append(target.on_unsupported)

        for notify in pending_callbacks:
            try:
                notify(reason)
            except Exception as err:  # pylint: disable=broad-exception-caught
                LOGGER.debug(
                    "Error invoking ONVIF unsupported callback on %s:%s: %s",
                    self.host,
                    self.port,
                    err,
                )

    def _create_subscription(self, client: ONVIFClient) -> tuple[Any, Any, Any]:
        """Pre-check Events capabilities and create a PullPoint subscription."""
        events_svc = client.events()

        # Optional capability pre-check; ignore ActionNotSupported on older devices.
        get_caps = getattr(events_svc, "GetServiceCapabilities", None)
        if callable(get_caps):
            caps_unsupported = False
            try:
                caps = get_caps()
                if (
                    caps is not None
                    and _attr_or_key(caps, "PullPointSupport") is False
                ):
                    caps_unsupported = True
            except Exception as err:  # pylint: disable=broad-exception-caught
                if isinstance(err, (ConnectionError, TimeoutError, OSError)):
                    raise
                LOGGER.debug(
                    "ONVIF GetServiceCapabilities skipped on %s:%s (%s)",
                    self.host,
                    self.port,
                    err,
                )
            if caps_unsupported:
                raise RuntimeError("Device reports PullPointSupport=false")

        get_props = getattr(events_svc, "GetEventProperties", None)
        if callable(get_props):
            try:
                get_props()
            except Exception as err:  # pylint: disable=broad-exception-caught
                if isinstance(err, (ConnectionError, TimeoutError, OSError)):
                    raise
                LOGGER.debug(
                    "ONVIF GetEventProperties skipped on %s:%s (%s)",
                    self.host,
                    self.port,
                    err,
                )

        try:
            sub_ref = events_svc.CreatePullPointSubscription(
                InitialTerminationTime="PT60S"
            )
        except Exception as err:
            if ZeepFault is not None and isinstance(err, ZeepFault):
                err_str = str(err).lower()
                if "termination" in err_str or "invalidargs" in err_str:
                    sub_ref = events_svc.CreatePullPointSubscription()
                else:
                    raise
            else:
                raise

        if sub_ref is None:
            raise RuntimeError("CreatePullPointSubscription returned empty reference")

        pullpoint = client.pullpoint(sub_ref)
        subscription = None
        sub_factory = getattr(client, "subscription", None)
        if callable(sub_factory):
            try:
                subscription = sub_factory(sub_ref)
            except Exception:  # pylint: disable=broad-exception-caught
                subscription = None

        return sub_ref, pullpoint, subscription

    def _run_loop(self) -> None:
        """Background PullMessages loop shared by all cameras on this host."""
        client: ONVIFClient | None = None
        pullpoint: Any = None
        subscription: Any = None
        renew_supported = True
        last_renew_at = 0.0

        with _suppress_onvif_probe_logs():
            try:
                client = self._client_factory()
                _, pullpoint, subscription = self._create_subscription(client)
            except Exception as err:  # pylint: disable=broad-exception-caught
                if not self._stop_event.is_set():
                    self._mark_unsupported(_format_error_reason(err))
                return

        with self._lock:
            if self._stop_event.is_set():
                self._unsubscribe_best_effort(pullpoint, subscription)
                return
            self._events_supported = True
            self._pullpoint = pullpoint
            self._subscription = subscription
            target_count = len(self._targets)
        last_renew_at = time.monotonic()
        last_message_at = time.monotonic()
        stale_resubscribes = 0
        LOGGER.info(
            "ONVIF PullPoint subscribed on %s:%s (%d camera(s))",
            self.host,
            self.port,
            target_count,
        )

        timeout_iso = f"PT{self._poll_timeout_seconds}S"
        while not self._stop_event.is_set():
            now = time.monotonic()
            with self._lock:
                has_targets = bool(self._targets)
            if (
                has_targets
                and now - last_message_at >= _STALE_SUBSCRIPTION_SECONDS
            ):
                stale_resubscribes += 1
                # After repeated silent PullPoints, fall back to MOG2 (config
                # fallback_to_mog2) — NVR is not delivering NotificationMessages.
                if stale_resubscribes >= 2:
                    reason = (
                        f"PullPoint silent for {int(now - last_message_at)}s "
                        f"after {stale_resubscribes} re-subscribes"
                    )
                    LOGGER.warning(
                        "ONVIF PullPoint on %s:%s still silent (%s); "
                        "marking unsupported so cameras can use MOG2 fallback",
                        self.host,
                        self.port,
                        reason,
                    )
                    self._unsubscribe_best_effort(pullpoint, subscription)
                    if not self._stop_event.is_set():
                        self._mark_unsupported(reason)
                    break

                LOGGER.warning(
                    "ONVIF PullPoint on %s:%s received no notifications for %.0fs; "
                    "re-subscribing (stale/orphaned subscription after restart is "
                    "a common cause)",
                    self.host,
                    self.port,
                    now - last_message_at,
                )
                self._unsubscribe_best_effort(pullpoint, subscription)
                try:
                    with _suppress_onvif_probe_logs():
                        _, pullpoint, subscription = self._create_subscription(client)
                    with self._lock:
                        self._pullpoint = pullpoint
                        self._subscription = subscription
                    last_renew_at = time.monotonic()
                    last_message_at = time.monotonic()
                    renew_supported = True
                    LOGGER.info(
                        "ONVIF PullPoint re-subscribed on %s:%s",
                        self.host,
                        self.port,
                    )
                    continue
                except Exception as resub_err:  # pylint: disable=broad-exception-caught
                    if not self._stop_event.is_set():
                        self._mark_unsupported(_format_error_reason(resub_err))
                    break

            if (
                renew_supported
                and subscription is not None
                and callable(getattr(subscription, "Renew", None))
                and now - last_renew_at >= self._renew_interval_seconds
            ):
                try:
                    with _suppress_onvif_probe_logs():
                        subscription.Renew(TerminationTime="PT60S")
                    last_renew_at = time.monotonic()
                except Exception as err:  # pylint: disable=broad-exception-caught
                    if _is_unsupported_error(err):
                        renew_supported = False
                    LOGGER.debug(
                        "ONVIF PullPoint Renew skipped for %s:%s: %s",
                        self.host,
                        self.port,
                        err,
                    )

            try:
                with _suppress_onvif_probe_logs():
                    response = pullpoint.PullMessages(
                        Timeout=timeout_iso,
                        MessageLimit=self._message_limit,
                    )
            except Exception as err:  # pylint: disable=broad-exception-caught
                if self._stop_event.is_set():
                    break
                # Attempt one clean re-subscribe in case the PullPoint expired.
                LOGGER.warning(
                    "ONVIF PullMessages error for %s:%s (%s); attempting re-subscribe",
                    self.host,
                    self.port,
                    err,
                )
                try:
                    with _suppress_onvif_probe_logs():
                        _, pullpoint, subscription = self._create_subscription(client)
                    with self._lock:
                        self._pullpoint = pullpoint
                        self._subscription = subscription
                    last_renew_at = time.monotonic()
                    last_message_at = time.monotonic()
                    continue
                except Exception as resub_err:  # pylint: disable=broad-exception-caught
                    if not self._stop_event.is_set():
                        self._mark_unsupported(_format_error_reason(resub_err))
                    break

            if self._stop_event.is_set():
                break

            raw_messages = _attr_or_key(response, "NotificationMessage")
            if raw_messages:
                if not isinstance(raw_messages, (list, tuple)):
                    raw_messages = [raw_messages]
                dispatched = self.process_messages(raw_messages)
                if dispatched > 0 or raw_messages:
                    last_message_at = time.monotonic()

    def _resolve_targets(self, source_tokens: list[str]) -> list[_CameraEventTarget]:
        """Resolve which registered cameras match an event's Source tokens."""
        with self._lock:
            targets = list(self._targets.values())

        if not targets:
            return []

        if len(targets) == 1:
            target = targets[0]
            if not source_tokens:
                return [target]
            # Even with 1 camera, still match directly unless tokens explicitly name
            # a different channel index? Wait: standalone cameras often emit arbitrary
            # token strings like "VideoSource_1" even if RTSP path has no channel!
            return [target]

        # 1. Exact token match (case-sensitive, then case-insensitive)
        if source_tokens:
            exact_matches = [
                t
                for t in targets
                if any(tok in t.source_tokens for tok in source_tokens)
            ]
            if exact_matches:
                return exact_matches

            lowered_source = {tok.lower() for tok in source_tokens}
            ci_matches = [
                t
                for t in targets
                if any(tok.lower() in lowered_source for tok in t.source_tokens)
            ]
            if ci_matches:
                return ci_matches

            # 2. Numeric channel index match (e.g. "00300" -> 3, "VideoSource_3" -> 3)
            event_indices: set[int] = set()
            for tok in source_tokens:
                idx = extract_channel_index_from_token(tok)
                if idx is not None:
                    event_indices.add(idx)

            if event_indices:
                idx_matches = [
                    t
                    for t in targets
                    if t.channel_index is not None and t.channel_index in event_indices
                ]
                if idx_matches:
                    return idx_matches

        return []

    def process_messages(self, messages: Iterable[Any]) -> int:
        """Parse and dispatch a batch of ONVIF NotificationMessage payloads."""
        dispatched = 0
        for message in messages:
            topic, source_tokens, motion_state = _extract_notification_fields(message)
            if topic is None or motion_state is None:
                continue

            targets = self._resolve_targets(source_tokens)
            if not targets:
                # Rate-limit: silent drops with 16 NVR channels look like
                # "motion stopped working" in the UI.
                now = time.monotonic()
                last = getattr(self, "_last_unmatched_log_at", 0.0)
                if now - last >= _UNMATCHED_LOG_COOLDOWN_SECONDS:
                    self._last_unmatched_log_at = now
                    LOGGER.warning(
                        "Unmatched ONVIF motion event on %s:%s (topic=%s, source=%s) "
                        "— no camera channel matched; check RTSP path / channel tokens",
                        self.host,
                        self.port,
                        topic,
                        source_tokens,
                    )
                continue

            for target in targets:
                try:
                    target.callback(motion_state)
                    dispatched += 1
                except Exception as err:  # pylint: disable=broad-exception-caught
                    LOGGER.debug(
                        "Error delivering ONVIF motion event to %s: %s",
                        target.camera_identifier,
                        err,
                    )
        return dispatched
