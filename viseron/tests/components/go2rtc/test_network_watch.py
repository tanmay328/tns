"""Tests for the go2rtc host-address watcher (WebRTC rebinding on IP change)."""

from __future__ import annotations

import socket
from collections.abc import Iterator
from contextlib import contextmanager
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest

from tns.components.go2rtc import (
    Go2RTC,
    local_webrtc_addresses,
    network_watch_interval,
    webrtc_binds_per_interface,
)
from tns.components.go2rtc.const import (
    COMPONENT,
    DEFAULT_GO2RTC_NETWORK_WATCH_SEC,
    ENV_GO2RTC_NETWORK_WATCH_SEC,
    GO2RTC_NETWORK_CHANGE_CONFIRMATIONS,
)

OLD = frozenset({"10.0.0.5"})
NEW = frozenset({"10.0.1.7"})


@contextmanager
def running_go2rtc(
    tmp_path: Path, addresses: frozenset[str], config: dict | None = None
) -> Iterator[Go2RTC]:
    """Yield a Go2RTC whose subprocess and HTTP API are mocked."""
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")
    proc = MagicMock()
    proc.poll.return_value = None
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(tmp_path / "go2rtc.yaml")),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(tmp_path / "go2rtc.log")),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch("tns.components.go2rtc.RestartablePopen", return_value=proc),
        patch(
            "tns.components.go2rtc.requests.get",
            return_value=Mock(status_code=HTTPStatus.OK),
        ),
        patch("tns.components.go2rtc.local_webrtc_addresses", return_value=addresses),
        patch.dict("os.environ", {ENV_GO2RTC_NETWORK_WATCH_SEC: "0"}),
    ):
        go2rtc = Go2RTC(Mock(data={}), {COMPONENT: config or {}})
        try:
            yield go2rtc
        finally:
            go2rtc.stop()


def _confirm(go2rtc: Go2RTC, addresses: frozenset[str]) -> list[bool]:
    return [
        go2rtc.check_network_change(addresses)
        for _ in range(GO2RTC_NETWORK_CHANGE_CONFIRMATIONS)
    ]


def test_restarts_once_after_a_persistent_address_change(tmp_path: Path) -> None:
    """A new address set that persists triggers exactly one go2rtc restart."""
    with running_go2rtc(tmp_path, OLD) as go2rtc:
        with patch.object(go2rtc, "restart") as restart:
            results = _confirm(go2rtc, NEW)
            assert results[-1] is True
            assert not any(results[:-1])
            restart.assert_called_once()
            # The new set is now the baseline: no further restarts.
            assert not any(_confirm(go2rtc, NEW))
            restart.assert_called_once()


def test_unchanged_or_blipping_addresses_never_restart(tmp_path: Path) -> None:
    """Same addresses, a one-check blip, or all adapters down never restart."""
    with running_go2rtc(tmp_path, OLD) as go2rtc:
        with patch.object(go2rtc, "restart") as restart:
            assert not go2rtc.check_network_change(OLD)
            # One check on a new IP, then back to the original: pending reset.
            assert not go2rtc.check_network_change(NEW)
            assert not go2rtc.check_network_change(OLD)
            assert not go2rtc.check_network_change(NEW)
            # Every adapter down (wifi dropped): wait, never restart into nothing.
            assert not any(_confirm(go2rtc, frozenset()))
            restart.assert_not_called()


def test_no_restart_while_stopping(tmp_path: Path) -> None:
    """A watcher tick during shutdown does nothing."""
    with running_go2rtc(tmp_path, OLD) as go2rtc:
        with patch.object(go2rtc, "restart") as restart:
            go2rtc.stop()
            assert not any(_confirm(go2rtc, NEW))
            restart.assert_not_called()


def test_watcher_thread_only_runs_when_go2rtc_picks_bind_ips(tmp_path: Path) -> None:
    """An explicit WebRTC listen host or a 0 interval leaves the watcher off."""
    with running_go2rtc(tmp_path, OLD) as go2rtc:
        assert go2rtc._network_watch_thread is None  # interval 0 in the fixture

    with (
        running_go2rtc(
            tmp_path, OLD, {"webrtc": {"listen": "192.168.1.10:8555"}}
        ) as go2rtc,
        patch.dict("os.environ", {ENV_GO2RTC_NETWORK_WATCH_SEC: "30"}),
    ):
        go2rtc._start_network_watch()
        assert go2rtc._network_watch_thread is None

    with (
        running_go2rtc(tmp_path, OLD) as go2rtc,
        patch.dict("os.environ", {ENV_GO2RTC_NETWORK_WATCH_SEC: "30"}),
    ):
        go2rtc._start_network_watch()
        thread = go2rtc._network_watch_thread
        assert thread is not None
        assert thread.daemon
        go2rtc.stop()
        thread.join(timeout=2)
        assert not thread.is_alive()


@pytest.mark.parametrize(
    ("config", "expected"),
    [
        ({}, True),
        ({"webrtc": {}}, True),
        ({"webrtc": {"listen": ":8555"}}, True),
        ({"webrtc": {"listen": ":8555/tcp"}}, True),
        ({"webrtc": {"listen": "0.0.0.0:8555"}}, False),
        ({"webrtc": {"listen": "192.168.1.10:8555"}}, False),
    ],
)
def test_webrtc_binds_per_interface(config: dict, expected: bool) -> None:
    """Only an empty listen host means go2rtc enumerates interface IPs."""
    assert webrtc_binds_per_interface(config) is expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, DEFAULT_GO2RTC_NETWORK_WATCH_SEC),
        ("", DEFAULT_GO2RTC_NETWORK_WATCH_SEC),
        ("0", 0.0),
        ("5", 5.0),
        ("-3", 0.0),
        ("soon", DEFAULT_GO2RTC_NETWORK_WATCH_SEC),
    ],
)
def test_network_watch_interval(raw: str | None, expected: float) -> None:
    """The interval comes from the environment with a safe default."""
    env = {} if raw is None else {ENV_GO2RTC_NETWORK_WATCH_SEC: raw}
    with patch.dict("os.environ", env, clear=False):
        if raw is None:
            with patch("tns.components.go2rtc.os.getenv", return_value=None):
                assert network_watch_interval() == expected
        else:
            assert network_watch_interval() == expected


def test_local_webrtc_addresses_filters_to_usable_ipv4() -> None:
    """Up, non-loopback, non-link-local IPv4 only; IPv6 and down NICs ignored."""

    def addr(family: int, address: str) -> SimpleNamespace:
        return SimpleNamespace(family=family, address=address)

    interfaces = {
        "lan": [
            addr(socket.AF_INET, "192.168.10.46"),
            addr(socket.AF_INET6, "2001:db8::1"),
        ],
        "hostonly": [addr(socket.AF_INET, "192.168.56.1")],
        "lo": [addr(socket.AF_INET, "127.0.0.1")],
        "apipa": [addr(socket.AF_INET, "169.254.10.2")],
        "down": [addr(socket.AF_INET, "10.9.9.9")],
    }
    stats = {
        "lan": SimpleNamespace(isup=True),
        "hostonly": SimpleNamespace(isup=True),
        "lo": SimpleNamespace(isup=True),
        "apipa": SimpleNamespace(isup=True),
        "down": SimpleNamespace(isup=False),
    }
    with (
        patch("tns.components.go2rtc.psutil.net_if_addrs", return_value=interfaces),
        patch("tns.components.go2rtc.psutil.net_if_stats", return_value=stats),
    ):
        assert local_webrtc_addresses() == frozenset({"192.168.10.46", "192.168.56.1"})


def test_local_webrtc_addresses_survives_psutil_errors() -> None:
    """An enumeration failure reads as 'no addresses', which never restarts."""
    with patch(
        "tns.components.go2rtc.psutil.net_if_stats", side_effect=OSError("denied")
    ):
        assert local_webrtc_addresses() == frozenset()
