"""Backpressure tests for budget-driven SerialDelivery."""

from __future__ import annotations

import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from tns.components.data_stream.delivery import SerialDelivery, _invoke_callback
from tns.components.data_stream.subscriber import create_subscriber
from tns.lifecycle_contract import ResourceBudget


def _subscriber(callback, budget):
    return create_subscriber(
        unique_id=uuid.uuid4(),
        data_topic="test/topic",
        callback=callback,
        ioloop=None,
        stage=None,
        budget=budget,
    )


def test_drop_oldest_keeps_freshest_within_cap():
    """A slow subscriber never grows past the cap and keeps the freshest frames."""
    delivered: list[int] = []
    started = threading.Event()
    gate = threading.Event()

    def callback(item: int) -> None:
        delivered.append(item)
        if item == 0:
            started.set()
            gate.wait(timeout=5)

    budget = ResourceBudget(max_frames_in_flight=2, drop_policy="drop_oldest")
    sub = _subscriber(callback, budget)
    executor = ThreadPoolExecutor(max_workers=2)
    delivery = SerialDelivery(executor, sub, _invoke_callback)
    try:
        delivery.submit(0)
        assert started.wait(timeout=5)  # drain is blocked inside item 0

        for item in range(1, 6):
            delivery.submit(item)
        # Backlog capped at 2 → only the two freshest (4, 5) survive.
        gate.set()

        deadline = time.monotonic() + 5
        while len(delivered) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)

        assert delivered == [0, 4, 5]
        assert delivery.frames_in == 6
        assert delivery.frames_dropped == 3
        assert delivery.last_latency_ms >= 0.0
    finally:
        gate.set()
        executor.shutdown(wait=True)


def test_drop_newest_rejects_incoming_when_full():
    """drop_newest keeps the existing backlog and rejects new items when full."""
    delivered: list[int] = []
    started = threading.Event()
    gate = threading.Event()

    def callback(item: int) -> None:
        delivered.append(item)
        if item == 0:
            started.set()
            gate.wait(timeout=5)

    budget = ResourceBudget(max_frames_in_flight=2, drop_policy="drop_newest")
    sub = _subscriber(callback, budget)
    executor = ThreadPoolExecutor(max_workers=2)
    delivery = SerialDelivery(executor, sub, _invoke_callback)
    try:
        delivery.submit(0)
        assert started.wait(timeout=5)
        for item in range(1, 6):
            delivery.submit(item)
        gate.set()

        deadline = time.monotonic() + 5
        while len(delivered) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)

        # Oldest two kept (1, 2); 3,4,5 rejected.
        assert delivered == [0, 1, 2]
        assert delivery.frames_dropped == 3
    finally:
        gate.set()
        executor.shutdown(wait=True)


def test_stale_frames_dropped_before_callback():
    """Items older than max_latency_ms are dropped before invoking the callback."""
    delivered: list[int] = []
    started = threading.Event()
    gate = threading.Event()

    def callback(item: int) -> None:
        delivered.append(item)
        if item == 0:
            started.set()
            gate.wait(timeout=5)

    budget = ResourceBudget(max_frames_in_flight=10, max_latency_ms=50.0)
    sub = _subscriber(callback, budget)
    executor = ThreadPoolExecutor(max_workers=2)
    delivery = SerialDelivery(executor, sub, _invoke_callback)
    try:
        delivery.submit(0)
        assert started.wait(timeout=5)
        delivery.submit(1)  # enqueued while item 0 blocks
        time.sleep(0.15)  # let item 1 age past 50 ms
        gate.set()

        deadline = time.monotonic() + 5
        while delivery.frames_dropped < 1 and time.monotonic() < deadline:
            time.sleep(0.01)

        assert delivered == [0]  # stale item 1 never delivered
        assert delivery.frames_dropped >= 1
    finally:
        gate.set()
        executor.shutdown(wait=True)


def test_fast_sibling_unaffected_by_slow_subscriber():
    """On a shared pool, a fast subscriber delivers while a slow one is blocked."""
    gate = threading.Event()
    slow_started = threading.Event()
    fast_delivered: list[int] = []

    def slow_callback(_item: int) -> None:
        slow_started.set()
        gate.wait(timeout=5)

    def fast_callback(item: int) -> None:
        fast_delivered.append(item)

    executor = ThreadPoolExecutor(max_workers=4)
    slow_sub = _subscriber(slow_callback, ResourceBudget(max_frames_in_flight=4))
    fast_sub = _subscriber(fast_callback, ResourceBudget(max_frames_in_flight=4))
    slow = SerialDelivery(executor, slow_sub, _invoke_callback)
    fast = SerialDelivery(executor, fast_sub, _invoke_callback)
    try:
        slow.submit(0)
        assert slow_started.wait(timeout=5)

        for item in range(3):
            fast.submit(item)

        deadline = time.monotonic() + 5
        while len(fast_delivered) < 3 and time.monotonic() < deadline:
            time.sleep(0.01)

        # Fast subscriber completed while the slow one is still blocked.
        assert fast_delivered == [0, 1, 2]
        assert not gate.is_set()
    finally:
        gate.set()
        executor.shutdown(wait=True)
