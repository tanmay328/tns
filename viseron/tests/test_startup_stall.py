"""Tests for the message about a start that takes long."""

from __future__ import annotations

import logging
import threading
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from tns import _arm_startup_stall_watchdog
from tns.domain_registry import DomainState


@pytest.mark.parametrize(
    ("names", "expected", "dumps"),
    [
        (["Gate"], "Waiting for 1 camera (Gate)", 1),
        (["Gate", "Yard"], "Waiting for 2 cameras (Gate, Yard)", 1),
        ([], "likely a deadlock", 2),
    ],
)
def test_a_long_start_names_the_cameras(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    names: list[str],
    expected: str,
    dumps: int,
) -> None:
    """A deadlock is only suspected when no camera explains the wait."""
    monkeypatch.setenv("TNS_STARTUP_STALL_DUMP_SEC", "0.01")
    monkeypatch.setenv("TNS_STARTUP_STALL_REDUMP_SEC", "0.01")
    monkeypatch.setenv("TNS_STARTUP_STALL_MAX_DUMPS", "2")
    entries: list[Any] = [
        SimpleNamespace(domain="camera", identifier=name, config={name: {"name": name}})
        for name in names
    ]
    entries.append(SimpleNamespace(domain="nvr", identifier="x", config={}))

    def get_by_state(state: DomainState) -> list[Any]:
        assert state is DomainState.LOADING
        return entries

    vis: Any = SimpleNamespace(
        initialized_event=threading.Event(),
        shutdown_event=threading.Event(),
        domain_registry=SimpleNamespace(get_by_state=get_by_state),
    )
    caplog.set_level(logging.WARNING)
    with patch("tns._dump_all_thread_stacks") as dump:
        _arm_startup_stall_watchdog(vis)
        for thread in threading.enumerate():
            if thread.name == "tns_startup_stall_watchdog":
                thread.join(5)
    assert dump.call_count == dumps
    assert expected in caplog.messages[0]
