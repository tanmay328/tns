"""Tests for the order in which TNS shuts down."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from tns import wait_for_threads_and_processes_to_exit
from tns.components.storage.tier_handler import TierObserverManager
from tns.const import TNS_SIGNAL_LAST_WRITE, TNS_SIGNAL_SHUTDOWN, TNS_SIGNAL_STOPPING
from tns.domains.camera import recorder

if TYPE_CHECKING:
    from pathlib import Path

    from _pytest.logging import LogCaptureFixture

    from tests.conftest import MockTNS


@pytest.fixture(autouse=True)
def _no_other_threads():
    """Only the threads of a test count, not what other tests left behind."""
    others = set(threading.enumerate())
    everything = threading.enumerate
    with patch(
        "tns.threading.enumerate",
        lambda: [thread for thread in everything() if thread not in others],
    ):
        yield


def test_slow_part_does_not_keep_the_database_from_closing(vis: MockTNS) -> None:
    """The database is closed although a part needs longer than its 5 seconds."""
    order: list[str] = []
    release = threading.Event()

    def slow_part() -> None:
        release.wait(30)

    def publish(topic: str, *_args: object) -> None:
        order.append(topic)
        if topic.endswith(TNS_SIGNAL_STOPPING):
            threading.Thread(target=slow_part, name="slow_part").start()

    vis.data["data_stream"].publish_data.side_effect = publish
    vis.register_last_shutdown_step(lambda: order.append("database"))
    try:
        vis.shutdown()
    finally:
        release.set()

    assert order[-1] == "database"
    assert [topic.rsplit("/", 1)[-1] for topic in order[:-1]] == [
        TNS_SIGNAL_SHUTDOWN,
        TNS_SIGNAL_LAST_WRITE,
        TNS_SIGNAL_STOPPING,
    ]


def test_shutdown_waits_for_a_slow_database(vis: MockTNS) -> None:
    """A last step has no time limit: shutdown returns only when it is done."""
    closed = threading.Event()

    def close() -> None:
        time.sleep(0.5)
        closed.set()

    vis.register_last_shutdown_step(close)
    vis.shutdown()
    assert closed.is_set()


def test_failing_parts_do_not_skip_the_database(
    vis: MockTNS, caplog: LogCaptureFixture
) -> None:
    """Errors in a stage or in another last step do not leave the database open."""
    close = MagicMock()
    vis.register_last_shutdown_step(close)
    vis.register_last_shutdown_step(MagicMock(side_effect=OSError("broken step")))
    with (
        patch.object(vis, "_stop_remaining_cameras", side_effect=ValueError("camera")),
        pytest.raises(ValueError, match="camera"),
    ):
        vis.shutdown()

    close.assert_called_once()
    assert "broken step" in caplog.text


def test_thumbnail_threads_are_waited_for_in_their_own_stage(vis: MockTNS) -> None:
    """They are told to stop at the last write, so nobody waits for them before."""
    recorder.shutdown_thumbnail_executor(wait=True)
    executor = recorder._get_thumbnail_executor()
    try:
        assert isinstance(executor, ThreadPoolExecutor)
        executor.submit(int).result(timeout=5)
        start = time.monotonic()
        wait_for_threads_and_processes_to_exit(
            vis, vis.data["data_stream"], TNS_SIGNAL_SHUTDOWN
        )
        assert time.monotonic() - start < 3
    finally:
        recorder.shutdown_thumbnail_executor(wait=True)


def test_file_watchers_are_stopped_at_the_same_time(tmp_path: Path) -> None:
    """With many cameras they end together and not one after the other."""
    count = 3
    together = threading.Barrier(count)
    met: list[int] = []
    observers = []
    manager = TierObserverManager()
    for number in range(count):
        observer = MagicMock()
        observer.stop.side_effect = lambda: met.append(together.wait(timeout=5))
        observers.append(observer)
        with patch(
            "tns.components.storage.tier_handler._build_and_start_observer",
            return_value=observer,
        ):
            folder = str(tmp_path / str(number))
            manager.register(
                MagicMock(), watch_root=folder, handler_path=folder, poll=False
            )

    manager.stop_all()

    assert sorted(met) == list(range(count))
    for observer in observers:
        observer.join.assert_called_once()
    assert manager.bucket_count == 0
