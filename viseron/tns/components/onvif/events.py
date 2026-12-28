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
    from zeep import Plugin as ZeepPlugin
    from zeep.exceptions import Fault as ZeepFault
except ImportError:
    ZeepPlugin = object  # type: ignore[assignment, misc]
    ZeepFault = None  # type: ignore[assignment, misc]

try:
    from onvif import ONVIFOperationException  # type: ignore[attr-defined]
except ImportError:

    class ONVIFOperationException(Exception):  # type: ignore[no-redef]
        """Fallback exception when onvif-python is not installed."""


from tns.helpers.nvr_presets import MAX_CHANNEL_NUMBER

if TYPE_CHECKING:
    from collections.abc import Iterator

    from onvif import ONVIFClient  # type: ignore[attr-defined]

LOGGER = logging.getLogger(__name__)

_DEFAULT_POLL_TIMEOUT_SECONDS = 5
_DEFAULT_MESSAGE_LIMIT = 64
_DEFAULT_RENEW_INTERVAL_SECONDS = 45.0
_DEFAULT_UNSUBSCRIBE_TIMEOUT_SECONDS = 2.0
_THREAD_JOIN_TIMEOUT_SECONDS = 2.5
_MIN_CHANNEL_TOKEN_DIGITS_HUNDREDS = 3
# Quiet for this long: open a new subscription, in case a recorder dropped it.
_STALE_SUBSCRIPTION_SECONDS = 90.0
# Most devices send the present state right after subscribing.
_GREETING_SECONDS = 15.0
_GREETINGS_EXPECTED = 3
_MAX_SILENT_RENEWALS = 2
# Never an event from the device at all, or only from its other channels.
_NEVER_HEARD_SECONDS = 180.0
_SILENT_CHANNEL_SECONDS = 1800.0
_QUICK_RETRY_SECONDS = 5.0
_RETRY_SECONDS = 30.0
_MAX_RETRY_SECONDS = 1800.0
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

_TOPIC_TAG = "{http://docs.oasis-open.org/wsn/b-2}Topic"
_TOPIC_ATTRIBUTE = "tns_text"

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


class TopicTextPlugin(ZeepPlugin):  # type: ignore[misc]
    """Keep the text of event topics, which tells what an event is about.

    The schema allows both text and elements in a topic, and zeep only keeps the
    elements. Attributes survive, so the text travels as one.
    """

    def ingress(self, envelope: Any, http_headers: Any, _operation: Any) -> Any:
        """Copy the text of all topics in an answer."""
        for topic in envelope.iter(_TOPIC_TAG):
            if topic.text and topic.text.strip():
                topic.set(_TOPIC_ATTRIBUTE, topic.text.strip())
        return envelope, http_headers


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
        attributes = _attr_or_key(raw_topic, "_attr_1")
        if isinstance(attributes, dict) and _TOPIC_ATTRIBUTE in attributes:
            val = attributes[_TOPIC_ATTRIBUTE]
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
    if isinstance(payload, (list, tuple)):
        payload = next((item for item in payload if _is_xml_element(item)), None)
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
            if 1 <= num <= MAX_CHANNEL_NUMBER:
                return num
    return None


def channel_candidates_from_token(token: str | None) -> list[int]:
    """Return the channel numbers a token may mean, the most likely one first.

    ``VideoSource_3`` is channel 3, but in ``00300`` or ``301`` the last two digits
    count streams. With more than 100 channels only the other tokens and cameras of
    the recorder tell which one is meant.
    """
    cleaned = (token or "").strip()
    match = _TOKEN_PREFIX_CHANNEL_RE.search(cleaned) or _TRAILING_DIGITS_RE.search(
        cleaned
    )
    if match is None:
        return []
    digits = match.group(1)
    numbers = [int(digits)]
    if len(digits) >= _MIN_CHANNEL_TOKEN_DIGITS_HUNDREDS:
        hundreds = int(digits[:-2])
        numbers.insert(0 if digits.endswith("00") else 1, hundreds)
    return [num for num in numbers if 1 <= num <= MAX_CHANNEL_NUMBER]


def extract_channel_index_from_token(token: str | None) -> int | None:
    """Extract 1-based channel number from an ONVIF source/configuration token."""
    return next(iter(channel_candidates_from_token(token)), None)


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
    registered_at: float = field(default_factory=time.monotonic)
    heard: bool = False
    pc_analyses: bool = False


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
        self._listening_since: float | None = None
        self._last_event_at: float | None = None
        self._answered = False
        self._greetings = 0
        self._silent_renewals = 0
        self._plain_numbers = False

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
            target = _CameraEventTarget(
                camera_identifier=camera_identifier,
                callback=callback,
                on_unsupported=on_unsupported,
                channel_token=channel_token.strip() if channel_token else None,
                source_tokens=tokens,
                channel_index=resolved_index,
            )
            self._targets[camera_identifier] = target
            if self._events_supported is False:
                target.pc_analyses = True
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
            return len(self._targets) == 0

    def start(self) -> None:
        """Start background PullPoint worker thread if not already running."""
        with self._lock:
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

    def _let_pc_analyse(self, targets: list[_CameraEventTarget], reason: str) -> None:
        """Tell cameras once that the PC has to look for motion for now."""
        with self._lock:
            pending = [target for target in targets if not target.pc_analyses]
            for target in pending:
                target.pc_analyses = True
        for target in pending:
            try:
                target.on_unsupported(reason)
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
        """Keep one subscription open for all cameras on this host.

        Whatever goes wrong, listening goes on. The PC only stands in for a camera
        until its next event arrives.
        """
        failures = 0
        while not self._stop_event.is_set():
            self._answered = False
            started = time.monotonic()
            error: Exception | None = None
            try:
                with _suppress_onvif_probe_logs():
                    client = self._client_factory()
                    _, pullpoint, subscription = self._create_subscription(client)
            except Exception as err:  # pylint: disable=broad-exception-caught
                error = err
            else:
                if not self._subscribed(pullpoint, subscription):
                    return
                error = self._listen(pullpoint, subscription)
                if error is None or self._answered:
                    # Too old, or expired because the device cannot renew
                    failures = 0
                    lasted = time.monotonic() - started
                    if error is not None and lasted < _QUICK_RETRY_SECONDS:
                        self._stop_event.wait(_QUICK_RETRY_SECONDS)
                    continue

            if self._stop_event.is_set():
                return
            failures += 1
            if failures == 1 and self._last_event_at is not None:
                self._stop_event.wait(_QUICK_RETRY_SECONDS)
                continue
            reason = _format_error_reason(error)
            with self._lock:
                self._events_supported = False
                self._unsupported_reason = reason
                silent = list(self._targets.values())
            self._let_pc_analyse(silent, reason)
            self._stop_event.wait(
                min(
                    _RETRY_SECONDS * 2 ** min(failures - 1, 10),
                    _MAX_RETRY_SECONDS,
                )
            )

    def _subscribed(self, pullpoint: Any, subscription: Any) -> bool:
        """Remember the open subscription; False when stopped in the meantime."""
        with self._lock:
            stopped = self._stop_event.is_set()
            first = not self._events_supported
            if not stopped:
                self._events_supported = True
                self._unsupported_reason = None
                self._pullpoint = pullpoint
                self._subscription = subscription
                if self._listening_since is None:
                    self._listening_since = time.monotonic()
            target_count = len(self._targets)
        if stopped:
            self._unsubscribe_best_effort(pullpoint, subscription)
            return False
        LOGGER.log(
            logging.INFO if first else logging.DEBUG,
            "ONVIF PullPoint subscribed on %s:%s (%d camera(s))",
            self.host,
            self.port,
            target_count,
        )
        return True

    def _listen(self, pullpoint: Any, subscription: Any) -> Exception | None:
        """Pass on events until the subscription fails or has been silent for long."""
        subscribed_at = last_renew_at = time.monotonic()
        last_message_at: float | None = None
        greeted = False
        renew = getattr(subscription, "Renew", None)
        while not self._stop_event.is_set():
            now = time.monotonic()
            if now - (last_message_at or subscribed_at) >= _STALE_SUBSCRIPTION_SECONDS:
                # Quiet is normal, but a recorder may also have dropped the
                # subscription without saying so. A new one costs nothing.
                self._note_silence(greeted=greeted)
                self._unsubscribe_best_effort(pullpoint, subscription)
                return None
            self._find_silent_cameras(now)

            if callable(renew) and now - last_renew_at >= self._renew_interval_seconds:
                last_renew_at = now
                try:
                    with _suppress_onvif_probe_logs():
                        renew(TerminationTime="PT60S")
                except Exception as err:  # pylint: disable=broad-exception-caught
                    if _is_unsupported_error(err):
                        renew = None
                    LOGGER.debug(
                        "ONVIF PullPoint Renew skipped for %s:%s: %s",
                        self.host,
                        self.port,
                        err,
                    )

            try:
                with _suppress_onvif_probe_logs():
                    response = pullpoint.PullMessages(
                        Timeout=f"PT{self._poll_timeout_seconds}S",
                        MessageLimit=self._message_limit,
                    )
            except Exception as err:  # pylint: disable=broad-exception-caught
                LOGGER.debug(
                    "ONVIF PullMessages error for %s:%s: %s", self.host, self.port, err
                )
                return err
            if self._stop_event.is_set():
                break

            self._answered = True
            raw_messages = _attr_or_key(response, "NotificationMessage")
            if raw_messages:
                if not isinstance(raw_messages, (list, tuple)):
                    raw_messages = [raw_messages]
                last_message_at = time.monotonic()
                if last_message_at - subscribed_at < _GREETING_SECONDS:
                    greeted = True
                self.process_messages(raw_messages)
        return None

    def _note_silence(self, *, greeted: bool) -> None:
        """Notice a device that no longer greets a new subscription as it used to."""
        if greeted:
            self._greetings += 1
            self._silent_renewals = 0
            return
        if self._greetings < _GREETINGS_EXPECTED:
            # An event may also have come by chance
            self._greetings = 0
            return
        self._silent_renewals += 1
        if self._silent_renewals < _MAX_SILENT_RENEWALS:
            return
        with self._lock:
            silent = list(self._targets.values())
        self._let_pc_analyse(silent, "the device stopped sending events")

    def _find_silent_cameras(self, now: float) -> None:
        """Let the PC analyse cameras that have never sent an event."""
        with self._lock:
            since = self._listening_since or now
            patience = (
                _NEVER_HEARD_SECONDS
                if self._last_event_at is None
                else _SILENT_CHANNEL_SECONDS
            )
            silent = [
                target
                for target in self._targets.values()
                if not target.heard
                and now - max(since, target.registered_at) >= patience
            ]
        self._let_pc_analyse(silent, "no motion event received so far")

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
            known = {t.channel_index for t in targets if t.channel_index is not None}
            for tok in source_tokens:
                candidates = channel_candidates_from_token(tok)
                if len(candidates) == 1 and not re.search(r"0\d+$", tok):
                    # This recorder counts its channels one by one
                    self._plain_numbers = True
                if self._plain_numbers:
                    candidates.sort(reverse=True)
                for number in candidates:
                    if number in known:
                        return [t for t in targets if t.channel_index == number]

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

            self._last_event_at = time.monotonic()
            for target in targets:
                target.heard = True
                target.pc_analyses = False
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
