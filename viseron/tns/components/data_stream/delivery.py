"""Delivery of published data to subscribers."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, cast

from tns.components.data_stream.const import (
    CALLBACK_WORKERS,
    DROP_WARNING_INTERVAL,
    SUBSCRIBER_QUEUE_MAXSIZE,
)
from tns.components.data_stream.subscriber import SubscriberKind, describe
from tns.helpers import pop_if_full
from tns.watchdog.thread_watchdog import RestartableThread

if TYPE_CHECKING:
    from collections.abc import Callable

    from tornado.ioloop import IOLoop

    from tns.components.data_stream.subscriber import Subscriber

LOGGER = logging.getLogger(__name__)


class SerialDelivery:
    """Deliver one subscriber's messages in publish order on a shared pool.

    The backlog is bounded by the subscriber's :class:`ResourceBudget`, so a
    subscriber that cannot keep up handles its own overload per its drop policy
    rather than stalling the bus for everyone else:

    - ``drop_oldest`` (default): discard the oldest queued item(s) to make room
      so the freshest frame always wins — correct for live analytics/preview.
    - ``drop_newest``: reject the incoming item when the backlog is full.
    - ``block``: never drop (bounded/unbounded accumulation) — only for
      must-not-drop subscribers (publishers/control), via
      ``ResourceBudget.unlimited()``.

    When ``max_latency_ms`` is set, items older than the budget are dropped
    before the callback runs (stale frames only deepen the backlog). Drop and
    latency counters are exposed for the subscriber's ``AttachmentHealth``.
    """

    __slots__ = (
        "_backlog",
        "_drop_policy",
        "_dropped",
        "_executor",
        "_frames_in",
        "_invoke",
        "_last_latency_ms",
        "_last_warning",
        "_lock",
        "_max_latency_s",
        "_maxsize",
        "_running",
        "_subscriber",
    )

    def __init__(
        self,
        executor: ThreadPoolExecutor,
        subscriber: Subscriber,
        invoke: Callable[[Subscriber, Any], None],
        maxsize: int = SUBSCRIBER_QUEUE_MAXSIZE,
    ) -> None:
        self._executor = executor
        self._subscriber = subscriber
        self._invoke = invoke

        budget = getattr(subscriber, "budget", None)
        drop_policy = "drop_oldest"
        max_latency_s: float | None = None
        if budget is not None:
            # max_frames_in_flight == 0 means unbounded (never drop on size).
            if budget.max_frames_in_flight == 0:
                maxsize = 0
            else:
                maxsize = max(1, int(budget.max_frames_in_flight))
            drop_policy = budget.drop_policy
            if budget.max_latency_ms is not None:
                max_latency_s = float(budget.max_latency_ms) / 1000.0

        self._maxsize = maxsize
        self._drop_policy = drop_policy
        self._max_latency_s = max_latency_s
        # Unbounded only for an explicit block/0 budget; otherwise bound the deque.
        deque_max = maxsize if maxsize > 0 else None
        self._backlog: deque[tuple[float, Any]] = deque(maxlen=deque_max)
        self._lock = threading.Lock()
        self._running = False
        self._dropped = 0
        self._frames_in = 0
        self._last_latency_ms = 0.0
        self._last_warning = 0.0

    @property
    def frames_in(self) -> int:
        """Total items submitted to this delivery."""
        return self._frames_in

    @property
    def frames_dropped(self) -> int:
        """Total items dropped (size cap or stale past max_latency)."""
        return self._dropped

    @property
    def last_latency_ms(self) -> float:
        """Processing latency of the most recently delivered item, in ms."""
        return self._last_latency_ms

    def submit(self, data: Any) -> None:
        """Queue data for delivery, starting a drain task if one is not running."""
        with self._lock:
            self._frames_in += 1
            at_capacity = self._maxsize > 0 and len(self._backlog) >= self._maxsize
            if at_capacity and self._drop_policy == "drop_newest":
                # Reject the incoming item; keep the existing (older) backlog.
                self._dropped += 1
                self._warn_dropped()
                return
            if at_capacity:
                # drop_oldest / block-with-bound: the bounded deque evicts the
                # oldest on append; count that eviction as a drop.
                self._dropped += 1
                self._warn_dropped()
            self._backlog.append((time.monotonic(), data))
            if self._running:
                return
            self._running = True

        try:
            self._executor.submit(self._drain)
        except RuntimeError:  # Executor already shut down
            with self._lock:
                self._running = False

    def _warn_dropped(self) -> None:
        """Warn about a saturated backlog, at most once per interval."""
        now = time.time()
        if now - self._last_warning < DROP_WARNING_INTERVAL:
            return
        self._last_warning = now
        LOGGER.warning(
            "Subscriber %s on data topic %s is too slow, dropped %s messages so far",
            describe(self._subscriber),
            self._subscriber.data_topic,
            self._dropped,
        )

    def _drain(self) -> None:
        while True:
            with self._lock:
                if not self._backlog:
                    self._running = False
                    return
                enqueued_at, data = self._backlog.popleft()
                if (
                    self._max_latency_s is not None
                    and (time.monotonic() - enqueued_at) > self._max_latency_s
                ):
                    # Stale frame: drop before the callback runs.
                    self._dropped += 1
                    continue

            started = time.monotonic()
            try:
                self._invoke(self._subscriber, data)
            except Exception:  # pylint: disable=broad-except
                LOGGER.exception(
                    f"Error in subscriber {describe(self._subscriber)} "
                    f"on data topic {self._subscriber.data_topic}"
                )
            finally:
                self._last_latency_ms = (time.monotonic() - started) * 1000.0


def _mark_internal_pool_thread() -> None:
    """Tag DataStream pool threads so shutdown stages do not time out on them."""
    threading.current_thread().__stage__ = None  # type: ignore[attr-defined]


class Dispatcher:
    """Route published data to a subscriber using its resolved delivery kind."""

    def __init__(self, workers: int = CALLBACK_WORKERS) -> None:
        self._executor = ThreadPoolExecutor(
            max_workers=workers,
            thread_name_prefix="data_stream_callback",
            initializer=_mark_internal_pool_thread,
        )

    def deliver(self, subscriber: Subscriber, data: Any) -> None:
        """Deliver data to a single subscriber."""
        kind = subscriber.kind

        if kind is SubscriberKind.QUEUE:
            pop_if_full(subscriber.callback, data)  # type: ignore[arg-type]
            return

        if kind is SubscriberKind.TORNADO_QUEUE:
            ioloop = cast("IOLoop", subscriber.ioloop)
            ioloop.add_callback(pop_if_full, subscriber.callback, data)
            return

        if kind in (SubscriberKind.IOLOOP_CALLBACK, SubscriberKind.IOLOOP_COROUTINE):
            ioloop = cast("IOLoop", subscriber.ioloop)
            ioloop.add_callback(run_in_ioloop, subscriber, data)
            return

        if kind is SubscriberKind.SIGNAL_CALLBACK:
            self._run_in_signal_thread(subscriber, data)
            return

        if subscriber.delivery is None:
            subscriber.delivery = SerialDelivery(
                self._executor, subscriber, _invoke_callback
            )
        subscriber.delivery.submit(data)

    @staticmethod
    def _run_in_signal_thread(subscriber: Subscriber, data: Any) -> None:
        """Run a signal handler in its own non-daemon thread.

        TNS.shutdown enumerates live threads and joins the ones tagged with
        the stage it is currently draining, so these must not share the pool.
        """
        args = () if data is None else (data,)
        thread = RestartableThread(
            name=subscriber.thread_name,
            target=subscriber.callback,
            args=args,
            daemon=False,
            register=False,
            stage=subscriber.stage,
        )
        thread.start()

    def shutdown(self) -> None:
        """Stop accepting new callback deliveries and drain worker threads."""
        self._executor.shutdown(wait=True)


def _invoke_callback(subscriber: Subscriber, data: Any) -> None:
    """Call a plain callable subscriber."""
    if data is None:
        subscriber.callback()  # type: ignore[operator]
        return
    subscriber.callback(data)  # type: ignore[operator]


async def run_in_ioloop(subscriber: Subscriber, data: Any) -> None:
    """Run a callback on the subscriber's ioloop."""
    callback = subscriber.callback
    try:
        if subscriber.kind is SubscriberKind.IOLOOP_COROUTINE:
            if data is None:
                await callback()  # type: ignore[operator]
            else:
                await callback(data)  # type: ignore[operator]
            return

        def _wrapper() -> None:
            if data is None:
                callback()  # type: ignore[operator]
                return
            callback(data)  # type: ignore[operator]

        await cast("IOLoop", subscriber.ioloop).run_in_executor(None, _wrapper)
    except Exception:  # pylint: disable=broad-except
        LOGGER.exception(
            f"Error in subscriber {describe(subscriber)} "
            f"on data topic {subscriber.data_topic}"
        )
