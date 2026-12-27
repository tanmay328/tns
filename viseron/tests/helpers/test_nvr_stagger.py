"""Tests for per-host RTSP probe concurrency throttling and NVR channel stagger."""

from __future__ import annotations

import json
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from tns.helpers.nvr_presets import probe_nvr_channels
from tns.helpers.rtsp_throttle import acquire_host_slot, extract_rtsp_host


def test_extract_rtsp_host_normalizes_urls_and_credentials() -> None:
    """extract_rtsp_host normalizes bare IPs, RTSP URLs with credentials, and ports."""
    assert extract_rtsp_host("192.168.1.10") == "192.168.1.10"
    assert (
        extract_rtsp_host("rtsp://admin:Pass%40123@192.168.1.10:554/Streaming/101")
        == "192.168.1.10"
    )
    assert extract_rtsp_host("NVR.LOCAL:554") == "nvr.local"
    assert extract_rtsp_host("") == "default"


def test_acquire_host_slot_caps_concurrency_at_three_per_host() -> None:
    """Launching 12 concurrent threads against one host never exceeds 3 active slots."""
    lock = threading.Lock()
    active = 0
    max_active = 0
    completed = 0

    def _worker(target: str) -> None:
        nonlocal active, max_active, completed
        with acquire_host_slot(target):
            with lock:
                active += 1
                max_active = max(max_active, active)
            time.sleep(0.03)
            with lock:
                active -= 1
                completed += 1

    targets = [
        "192.168.1.10" if idx % 2 == 0 else f"rtsp://admin:pw@192.168.1.10:554/ch{idx}"
        for idx in range(12)
    ]
    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(_worker, targets))

    assert completed == 12
    assert active == 0
    assert 1 <= max_active <= 3


def test_probe_nvr_channels_staggers_concurrency_and_caps_large_timeout() -> None:
    """probe_nvr_channels routes via acquire_host_slot and caps >8ch timeout <=3.0s."""
    lock = threading.Lock()
    active = 0
    max_active = 0
    seen_timeouts: list[float] = []

    def _fake_run(cmd, **kwargs):
        nonlocal active, max_active
        with lock:
            active += 1
            max_active = max(max_active, active)
            seen_timeouts.append(float(kwargs["timeout"]))
        time.sleep(0.02)
        with lock:
            active -= 1
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                {
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                        }
                    ]
                }
            ),
            stderr="",
        )

    with patch("tns.helpers.nvr_presets.subprocess.run", side_effect=_fake_run):
        large_res = probe_nvr_channels(
            host="192.168.10.50",
            port=554,
            stream_format="rtsp",
            path_template="/Streaming/Channels/{ch}01",
            channels=list(range(1, 13)),
            timeout_seconds=5.0,
            max_workers=12,
        )

    assert large_res["total_probed"] == 12
    assert large_res["online_count"] == 12
    assert 1 <= max_active <= 3
    assert len(seen_timeouts) == 12
    assert all(timeout <= 3.0 for timeout in seen_timeouts)

    # Small probes (<=8 channels) retain the caller-requested 5.0s timeout.
    small_timeouts: list[float] = []

    def _fake_small_run(cmd, **kwargs):
        small_timeouts.append(float(kwargs["timeout"]))
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                {"streams": [{"codec_type": "video", "codec_name": "h264"}]}
            ),
            stderr="",
        )

    with patch("tns.helpers.nvr_presets.subprocess.run", side_effect=_fake_small_run):
        small_res = probe_nvr_channels(
            host="192.168.10.51",
            port=554,
            stream_format="rtsp",
            path_template="/Streaming/Channels/{ch}01",
            channels=[1, 2, 3, 4],
            timeout_seconds=5.0,
        )

    assert small_res["total_probed"] == 4
    assert small_timeouts == [5.0, 5.0, 5.0, 5.0]


def test_probe_nvr_channels_retries_only_timeouts_with_full_timeout() -> None:
    """Channels that miss the short window are re-probed once at full timeout.

    Auth/404 failures are not retried; a channel that times out twice stays
    offline, and healthy channels are probed exactly once.
    """
    calls: list[tuple[str, float]] = []
    lock = threading.Lock()
    success_json = json.dumps(
        {"streams": [{"codec_type": "video", "codec_name": "h264", "width": 1280}]}
    )

    def _fake_run(cmd: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        url = cmd[-1]
        timeout = float(kwargs["timeout"])  # type: ignore[arg-type]
        with lock:
            calls.append((url, timeout))
        channel = url.rsplit("/", 1)[-1]
        if channel == "c3" or (channel == "c5" and timeout < 5.0):
            raise subprocess.TimeoutExpired(cmd, timeout)
        if channel == "c7":
            return subprocess.CompletedProcess(cmd, 1, "", "401 Unauthorized")
        return subprocess.CompletedProcess(cmd, 0, success_json, "")

    with patch("tns.helpers.nvr_presets.subprocess.run", side_effect=_fake_run):
        res = probe_nvr_channels(
            host="10.20.30.40",
            port=554,
            stream_format="rtsp",
            path_template="/live/c{ch}",
            channels=list(range(1, 13)),
            timeout_seconds=5.0,
        )

    by_ch = {item["channel"]: item for item in res["channels"]}
    assert [item["channel"] for item in res["channels"]] == list(range(1, 13))
    assert by_ch[5]["status"] == "online"
    assert by_ch[3]["status"] == "offline"
    assert by_ch[3]["error"] == "Connection timed out"
    assert by_ch[7]["status"] == "auth_error"
    assert res["online_count"] == 10
    assert res["auth_failed"] is True

    attempts: dict[str, list[float]] = {}
    for url, timeout in calls:
        attempts.setdefault(url.rsplit("/", 1)[-1], []).append(timeout)
    assert attempts["c3"] == [3.0, 5.0]
    assert attempts["c5"] == [3.0, 5.0]
    assert attempts["c7"] == [3.0]
    assert all(len(v) == 1 for k, v in attempts.items() if k not in {"c3", "c5"})
