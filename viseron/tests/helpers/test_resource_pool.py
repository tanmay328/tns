"""Test the generic refcounted SharedResourcePool."""

from __future__ import annotations

import threading

import pytest

from tns.helpers.resource_pool import SharedResourcePool


class _Counter:
    """Thread-safe call counter used as a synthetic factory/disposer probe."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.calls = 0

    def bump(self) -> int:
        with self._lock:
            self.calls += 1
            return self.calls


class TestSharedResourcePool:
    """Behavioral tests for SharedResourcePool (no real models/cameras)."""

    def test_shared_key_builds_once_and_disposes_on_last_release(self):
        """5 holders of 1 key build once; only the 5th release disposes."""
        pool: SharedResourcePool[str, str] = SharedResourcePool()
        factory = _Counter()
        disposer = _Counter()

        def make() -> str:
            factory.bump()
            return "model_v1"

        def dispose(_value: str) -> None:
            disposer.bump()

        for _ in range(5):
            assert pool.acquire("v1", make) == "model_v1"
        assert factory.calls == 1

        for _ in range(4):
            assert pool.release("v1", dispose) is False
        assert disposer.calls == 0
        assert pool.stats() == {"v1": 1}

        assert pool.release("v1", dispose) is True
        assert disposer.calls == 1
        assert pool.stats() == {}

    def test_distinct_keys_are_isolated(self):
        """Distinct keys never share, block, or evict each other."""
        pool: SharedResourcePool[str, str] = SharedResourcePool()

        pool.acquire("yolov8n.pt", lambda: "a")
        pool.acquire("custom_fight.pt", lambda: "b")
        assert pool.stats() == {"yolov8n.pt": 1, "custom_fight.pt": 1}

        assert pool.release("yolov8n.pt") is True
        assert pool.stats() == {"custom_fight.pt": 1}
        assert pool.acquire("custom_fight.pt", lambda: "should_not_build") == "b"

    def test_swap_rollback_on_factory_failure(self):
        """A failing swap keeps the old resource with its original refcount."""
        pool: SharedResourcePool[str, str] = SharedResourcePool()
        pool.acquire("old", lambda: "old_value")
        pool.acquire("old", lambda: "old_value")  # refcount 2

        def boom() -> str:
            raise RuntimeError("bad custom weights")

        with pytest.raises(RuntimeError):
            pool.swap("old", "new", boom)

        assert pool.stats() == {"old": 2}
        assert "new" not in pool.stats()

    def test_swap_success_moves_one_reference(self):
        """A successful swap acquires new and releases one old reference."""
        pool: SharedResourcePool[str, str] = SharedResourcePool()
        pool.acquire("old", lambda: "old_value")
        pool.acquire("old", lambda: "old_value")  # Camera A + B share old

        value = pool.swap("old", "new", lambda: "new_value")
        assert value == "new_value"
        assert pool.stats() == {"old": 1, "new": 1}

    def test_concurrent_acquire_same_key_builds_once(self):
        """Concurrent acquires of one key create exactly one instance."""
        pool: SharedResourcePool[str, object] = SharedResourcePool()
        factory = _Counter()
        start = threading.Barrier(8)
        results: list[object] = []
        results_lock = threading.Lock()

        def make() -> object:
            factory.bump()
            return object()

        def worker() -> None:
            start.wait()
            value = pool.acquire("shared", make)
            with results_lock:
                results.append(value)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        assert factory.calls == 1
        assert len({id(value) for value in results}) == 1
        assert pool.stats() == {"shared": 8}

    def test_double_release_is_idempotent(self):
        """Releasing more times than acquired never raises or goes negative."""
        pool: SharedResourcePool[str, str] = SharedResourcePool()
        disposer = _Counter()
        pool.acquire("k", lambda: "v")

        assert pool.release("k", lambda _v: disposer.bump()) is True
        assert pool.release("k", lambda _v: disposer.bump()) is False
        assert pool.release("absent") is False
        assert disposer.calls == 1
        assert pool.stats() == {}
