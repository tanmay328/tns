"""Tests for request-class executor pools and the fire-and-forget helper."""

from __future__ import annotations

import asyncio
import contextlib
import threading

import pytest

from tns.components.webserver import (
    _create_request_pools,
    _resolve_pool_size,
    run_background,
)


def test_resolve_pool_size_env_override_and_bounds(monkeypatch):
    """Env override wins; otherwise the size is clamped to [floor, cap]."""
    monkeypatch.setenv("TNS_TEST_POOL", "7")
    assert _resolve_pool_size("TNS_TEST_POOL", 2, 4) == 7

    monkeypatch.delenv("TNS_TEST_POOL", raising=False)
    size = _resolve_pool_size("TNS_TEST_POOL", 2, 4)
    assert 2 <= size <= 4

    monkeypatch.setenv("TNS_TEST_POOL", "not-an-int")
    fallback = _resolve_pool_size("TNS_TEST_POOL", 3, 5)
    assert 3 <= fallback <= 5


def test_create_request_pools_named_and_shutdown():
    """The expected named pools are created and shut down cleanly."""
    pools = _create_request_pools()
    try:
        assert set(pools) == {"hls_live", "media_api", "config_api"}
        for pool in pools.values():
            assert pool._max_workers >= 1  # noqa: SLF001
    finally:
        for pool in pools.values():
            pool.shutdown(wait=False, cancel_futures=True)

    # After shutdown, submitting is rejected (clean teardown, no silent hang).
    with pytest.raises(RuntimeError):
        pools["hls_live"].submit(lambda: None)


def test_hls_live_pool_responsive_while_media_saturated():
    """A saturated media_api pool does not delay an hls_live task."""
    pools = _create_request_pools()
    gate = threading.Event()
    try:
        media = pools["media_api"]
        # Saturate every media_api worker with a blocked task.
        for _ in range(media._max_workers):  # noqa: SLF001
            media.submit(gate.wait)

        result: list[str] = []
        done = threading.Event()

        def quick() -> None:
            result.append("ok")
            done.set()

        pools["hls_live"].submit(quick)
        # hls_live must run promptly despite media_api being fully blocked.
        assert done.wait(timeout=3)
        assert result == ["ok"]
    finally:
        gate.set()
        for pool in pools.values():
            pool.shutdown(wait=False, cancel_futures=True)


def test_run_background_tracks_and_discards():
    """run_background registers a task and discards it on completion."""

    async def _scenario() -> None:
        registry: set[asyncio.Task] = set()
        started = asyncio.Event()

        async def _work() -> None:
            started.set()
            await asyncio.sleep(0.01)

        task = run_background(_work(), registry)
        assert task in registry
        await started.wait()
        await task
        # done_callback runs on the loop; yield once so it fires.
        await asyncio.sleep(0)
        assert task not in registry

    asyncio.run(_scenario())


def test_run_background_discards_on_exception():
    """A failing background task is still discarded from the registry."""

    async def _scenario() -> None:
        registry: set[asyncio.Task] = set()

        async def _boom() -> None:
            raise RuntimeError("background failure")

        task = run_background(_boom(), registry)
        with contextlib.suppress(RuntimeError):
            await task
        await asyncio.sleep(0)
        assert task not in registry

    asyncio.run(_scenario())
