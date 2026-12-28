"""Tests for native go2rtc binary discovery and subprocess supervision."""

from __future__ import annotations

import logging
import subprocess as sp
import threading
import time
from http import HTTPStatus
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import pytest
import requests
from ruamel.yaml import YAML

from tns.components.go2rtc import (
    STREAMS_CACHE_TTL_SECONDS,
    CONFIG_SCHEMA,
    Go2RTC,
    find_go2rtc_binary,
    setup,
    unload,
)
from tns.components.go2rtc.const import (
    COMPONENT,
    ENV_GO2RTC_BIN,
    GO2RTC_API_PORT,
    GO2RTC_API_URL,
)
from tns.const import TNS_SIGNAL_LAST_WRITE
from tns.exceptions import ComponentNotReady, DataStreamNotLoaded
from tns.helpers.config_validation import validate_config


def test_find_go2rtc_binary_env_override_valid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Valid TNS_GO2RTC_BIN takes precedence over bundled binaries and PATH."""
    custom_bin = tmp_path / "custom-go2rtc"
    custom_bin.write_text("", encoding="utf-8")
    monkeypatch.setenv(ENV_GO2RTC_BIN, str(custom_bin))

    with patch("tns.components.go2rtc.shutil.which", return_value="/usr/bin/go2rtc"):
        assert find_go2rtc_binary() == str(custom_bin)


def test_find_go2rtc_binary_env_override_invalid(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Invalid TNS_GO2RTC_BIN logs an error and returns None without fallback."""
    missing = tmp_path / "does-not-exist"
    monkeypatch.setenv(ENV_GO2RTC_BIN, str(missing))

    with (
        caplog.at_level(logging.ERROR),
        patch("tns.components.go2rtc.shutil.which", return_value="/usr/bin/go2rtc"),
    ):
        assert find_go2rtc_binary() is None

    assert ENV_GO2RTC_BIN in caplog.text
    assert str(missing) in caplog.text


@pytest.mark.parametrize(
    ("windows_platform", "expected_name"),
    [
        (True, "go2rtc.exe"),
        (False, "go2rtc"),
    ],
)
def test_find_go2rtc_binary_bundled_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    windows_platform: bool,
    expected_name: str,
) -> None:
    """Bundled candidate directories resolve platform binary before PATH."""
    monkeypatch.delenv(ENV_GO2RTC_BIN, raising=False)
    fake_exe = tmp_path / "venv" / "Scripts" / "python"
    fake_exe.parent.mkdir(parents=True)
    bundled = fake_exe.parent / "bin" / expected_name
    bundled.parent.mkdir(parents=True)
    bundled.write_text("", encoding="utf-8")

    fake_pkg = SimpleNamespace(__file__=str(tmp_path / "pkg" / "tns" / "__init__.py"))

    with (
        patch("tns.components.go2rtc.is_windows", return_value=windows_platform),
        patch("tns.components.go2rtc.sys.executable", str(fake_exe)),
        patch("tns.components.go2rtc.tns", fake_pkg),
        patch("tns.components.go2rtc.CONFIG_DIR", str(tmp_path / "cfg")),
        patch("tns.components.go2rtc.shutil.which", return_value="/usr/bin/go2rtc"),
    ):
        assert find_go2rtc_binary() == str(bundled)


def test_find_go2rtc_binary_path_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Falls back to shutil.which('go2rtc') when no bundled binary is present."""
    monkeypatch.delenv(ENV_GO2RTC_BIN, raising=False)
    fake_exe = tmp_path / "python"
    fake_pkg = SimpleNamespace(__file__=str(tmp_path / "pkg" / "tns" / "__init__.py"))

    with (
        patch("tns.components.go2rtc.is_windows", return_value=False),
        patch("tns.components.go2rtc.sys.executable", str(fake_exe)),
        patch("tns.components.go2rtc.tns", fake_pkg),
        patch("tns.components.go2rtc.CONFIG_DIR", str(tmp_path / "cfg")),
        patch(
            "tns.components.go2rtc.shutil.which", return_value="/usr/local/bin/go2rtc"
        ) as mock_which,
    ):
        assert find_go2rtc_binary() == "/usr/local/bin/go2rtc"
        mock_which.assert_called_once_with("go2rtc")


def test_start_missing_binary_raises_component_not_ready(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Missing binary raises ComponentNotReady without leaking log file handles."""
    vis = Mock(data={})
    config_path = tmp_path / "temp" / "go2rtc.yaml"
    log_path = tmp_path / "config" / "go2rtc.log"

    with (
        caplog.at_level(logging.ERROR),
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=None),
        pytest.raises(ComponentNotReady, match="go2rtc binary not found"),
    ):
        Go2RTC(vis, {COMPONENT: {}})

    assert ENV_GO2RTC_BIN in caplog.text
    assert not log_path.exists()


def test_start_spawn_failure_closes_log_file(tmp_path: Path) -> None:
    """If RestartablePopen fails to spawn, the opened log file is closed cleanly."""
    vis = Mock(data={})
    config_path = tmp_path / "temp" / "go2rtc.yaml"
    log_path = tmp_path / "config" / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch(
            "tns.components.go2rtc.RestartablePopen",
            side_effect=OSError("spawn failed"),
        ) as mock_popen,
        pytest.raises(OSError, match="spawn failed"),
    ):
        Go2RTC(vis, {COMPONENT: {}})

    log_handle = mock_popen.call_args.kwargs["stdout"]
    assert log_handle.closed


def test_setup_writes_config_spawns_process_waits_ready_and_registers_shutdown(
    tmp_path: Path,
) -> None:
    """setup() writes config, supervises go2rtc, polls readiness, and hooks shutdown."""
    vis = Mock(data={})
    config_path = tmp_path / "temp" / "go2rtc.yaml"
    log_path = tmp_path / "config" / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None
    mock_ok = Mock(status_code=HTTPStatus.OK)
    options = {"streams": {"front": "rtsp://camera/live"}}

    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch(
            "tns.components.go2rtc.RestartablePopen", return_value=mock_proc
        ) as mock_popen,
        patch(
            "tns.components.go2rtc.requests.get",
            side_effect=[
                requests.ConnectionError("starting"),
                mock_ok,
                _streams_response(["front"]),
            ],
        ) as mock_get,
        patch("tns.components.go2rtc.time.sleep"),
    ):
        assert setup(vis, validate_config(CONFIG_SCHEMA, {"go2rtc": options}))
        go2rtc = vis.data[COMPONENT]

        loaded_yaml = YAML().load(config_path.read_text(encoding="utf-8"))
        assert loaded_yaml["streams"] == {"front": "rtsp://camera/live#timeout=15"}

        mock_popen.assert_called_once()
        popen_args, popen_kwargs = mock_popen.call_args
        assert popen_args[0] == [str(fake_bin), "--config", str(config_path)]
        assert popen_kwargs["name"] == "tns_go2rtc"
        assert popen_kwargs["stage"] == TNS_SIGNAL_LAST_WRITE
        assert popen_kwargs["stderr"] == sp.STDOUT
        assert popen_kwargs["stdout"].name == str(log_path)
        create_no_window = getattr(sp, "CREATE_NO_WINDOW", None)
        if create_no_window is not None:
            assert popen_kwargs["creationflags"] == create_no_window

        # Two readiness polls, then the stream list is loaded once up front so
        # the first /cameras request never waits on go2rtc.
        assert mock_get.call_count == 3
        mock_get.assert_any_call(f"{GO2RTC_API_URL}/api/streams", timeout=1)
        mock_get.assert_called_with(f"{GO2RTC_API_URL}/api/streams", timeout=2)
        assert go2rtc.configured_cameras() == ["front"]
        vis.register_signal_handler.assert_called_once_with(
            TNS_SIGNAL_LAST_WRITE, go2rtc.stop
        )

        # Calling start() again while process is running is a no-op
        go2rtc.start()
        assert mock_popen.call_count == 1

        unload(vis)
        assert popen_kwargs["stdout"].closed


def test_wait_for_ready_returns_false_on_early_exit(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """Readiness polling aborts immediately if go2rtc exits prematurely."""
    vis = Mock(data={})
    config_path = tmp_path / "go2rtc.yaml"
    log_path = tmp_path / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.poll.return_value = 1

    with (
        caplog.at_level(logging.ERROR),
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch("tns.components.go2rtc.RestartablePopen", return_value=mock_proc),
        patch("tns.components.go2rtc.requests.get") as mock_get,
        patch("tns.components.go2rtc.time.sleep") as mock_sleep,
    ):
        go2rtc = Go2RTC(vis, {COMPONENT: {}})
        try:
            mock_get.assert_not_called()
            mock_sleep.assert_not_called()
            assert "exited prematurely with code 1" in caplog.text
        finally:
            go2rtc.stop()


def test_setup_tolerates_data_stream_not_loaded(tmp_path: Path) -> None:
    """setup() ignores DataStreamNotLoaded when running without data_stream."""
    vis = Mock(data={})
    vis.register_signal_handler.side_effect = DataStreamNotLoaded
    config_path = tmp_path / "go2rtc.yaml"
    log_path = tmp_path / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None

    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch("tns.components.go2rtc.RestartablePopen", return_value=mock_proc),
        patch(
            "tns.components.go2rtc.requests.get",
            return_value=Mock(status_code=HTTPStatus.OK),
        ),
    ):
        assert setup(vis, validate_config(CONFIG_SCHEMA, {"go2rtc": {}}))
        unload(vis)


def test_restart_http_success_and_subprocess_fallback(tmp_path: Path) -> None:
    """restart() uses POST /api/restart when alive and falls back to proc.restart()."""
    vis = Mock(data={})
    config_path = tmp_path / "go2rtc.yaml"
    log_path = tmp_path / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None

    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch("tns.components.go2rtc.RestartablePopen", return_value=mock_proc),
        patch(
            "tns.components.go2rtc.requests.get",
            return_value=Mock(status_code=HTTPStatus.OK),
        ) as mock_get,
        patch("tns.components.go2rtc.requests.post") as mock_post,
        patch("tns.components.go2rtc.is_windows", return_value=False) as windows,
    ):
        go2rtc = Go2RTC(vis, {COMPONENT: {}})
        try:
            mock_post.return_value = Mock(status_code=HTTPStatus.OK)
            go2rtc.restart()
            mock_post.assert_called_once_with(
                f"{GO2RTC_API_URL}/api/restart", timeout=5
            )
            mock_proc.restart.assert_not_called()

            # On Windows it says OK too, but keeps the addresses it started with
            windows.return_value = True
            mock_post.reset_mock()
            go2rtc.restart()
            mock_post.assert_not_called()
            mock_proc.restart.assert_called_once()
            mock_proc.restart.reset_mock()
            windows.return_value = False

            mock_post.reset_mock()
            mock_get.reset_mock()
            mock_post.side_effect = requests.ConnectionError("connection refused")
            go2rtc.restart()
            mock_proc.restart.assert_called_once()
            mock_get.assert_any_call(f"{GO2RTC_API_URL}/api/streams", timeout=1)

            mock_post.reset_mock()
            mock_proc.restart.reset_mock()
            mock_get.reset_mock()
            mock_post.side_effect = None
            mock_post.return_value = Mock(
                status_code=HTTPStatus.INTERNAL_SERVER_ERROR, text="boom"
            )
            go2rtc.restart()
            mock_proc.restart.assert_called_once()
            mock_get.assert_any_call(f"{GO2RTC_API_URL}/api/streams", timeout=1)
        finally:
            go2rtc.stop()


def _cached_go2rtc(tmp_path: Path) -> Go2RTC:
    vis = Mock(data={})
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(tmp_path / "go2rtc.yaml")),
        patch("tns.components.go2rtc.Go2RTC.restart"),
    ):
        go2rtc = Go2RTC(vis, {COMPONENT: {}})
    go2rtc._process = Mock(poll=Mock(return_value=None))
    return go2rtc


def _streams_response(names: list[str]) -> Mock:
    response = Mock()
    response.json.return_value = {name: {} for name in names}
    return response


def test_configured_cameras_handles_success_and_error(tmp_path: Path) -> None:
    """configured_cameras() returns camera keys and handles RequestException."""
    go2rtc = _cached_go2rtc(tmp_path)

    with patch(
        "tns.components.go2rtc.requests.get",
        return_value=_streams_response(["front", "back"]),
    ) as mock_get:
        assert go2rtc.configured_cameras() == ["front", "back"]
        mock_get.assert_called_once_with(f"{GO2RTC_API_URL}/api/streams", timeout=2)

    # No list yet and go2rtc times out: nothing is live.
    fresh = _cached_go2rtc(tmp_path)
    with patch(
        "tns.components.go2rtc.requests.get",
        side_effect=requests.Timeout("timed out"),
    ):
        assert fresh.configured_cameras() == []

    # A dead go2rtc is not polled, so shutdown does not spam connection errors.
    go2rtc._process.poll.return_value = 1
    with patch("tns.components.go2rtc.requests.get") as mock_get:
        assert go2rtc.configured_cameras() == []
        mock_get.assert_not_called()


def test_configured_cameras_is_cached_for_every_camera(tmp_path: Path) -> None:
    """One /cameras request reads the list once per camera: one HTTP call total."""
    go2rtc = _cached_go2rtc(tmp_path)
    with patch(
        "tns.components.go2rtc.requests.get",
        return_value=_streams_response(["cam_1", "cam_2"]),
    ) as mock_get:
        for _ in range(32):
            assert go2rtc.configured_cameras() == ["cam_1", "cam_2"]
    mock_get.assert_called_once()


def test_stale_list_is_served_while_refreshing_off_thread(tmp_path: Path) -> None:
    """A stale list answers immediately; a single background thread refreshes it."""
    go2rtc = _cached_go2rtc(tmp_path)
    with patch(
        "tns.components.go2rtc.requests.get",
        return_value=_streams_response(["cam_1"]),
    ):
        go2rtc.configured_cameras()

    go2rtc._streams_cache_at -= STREAMS_CACHE_TTL_SECONDS + 1
    release = threading.Event()
    calls: list[str] = []

    def slow_get(*_args, **_kwargs):
        calls.append(threading.current_thread().name)
        release.wait(5)
        return _streams_response(["cam_1", "cam_new"])

    with patch("tns.components.go2rtc.requests.get", side_effect=slow_get):
        assert go2rtc.configured_cameras() == ["cam_1"]
        assert go2rtc.configured_cameras() == ["cam_1"]
        release.set()
        deadline = time.monotonic() + 5
        while go2rtc._streams_refreshing and time.monotonic() < deadline:
            time.sleep(0.01)

    assert calls == ["tns_go2rtc_streams_refresh"]
    assert go2rtc.configured_cameras() == ["cam_1", "cam_new"]


def test_failed_refresh_keeps_last_list(tmp_path: Path) -> None:
    """One failed API call must not make every camera look offline."""
    go2rtc = _cached_go2rtc(tmp_path)
    with patch(
        "tns.components.go2rtc.requests.get",
        return_value=_streams_response(["cam_1"]),
    ):
        go2rtc.configured_cameras()
    with patch(
        "tns.components.go2rtc.requests.get",
        side_effect=requests.ConnectionError("reset"),
    ):
        assert go2rtc._refresh_streams_cache() == ["cam_1"]
    assert go2rtc.configured_cameras() == ["cam_1"]


def test_config_layout_can_be_edited_by_go2rtc(tmp_path: Path) -> None:
    """List items are indented; go2rtc refuses live updates otherwise."""
    go2rtc = _cached_go2rtc(tmp_path)
    go2rtc._config[COMPONENT] = {"streams": {"cam_1": ["rtsp://a"]}}
    config_path = tmp_path / "go2rtc.yaml"
    with patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)):
        go2rtc._create_config()
    assert config_path.read_text(encoding="utf-8").splitlines() == [
        "streams:",
        "  cam_1:",
        "    - rtsp://a#timeout=15",
        "api:",
        f"  listen: 127.0.0.1:{GO2RTC_API_PORT}",
        "rtsp:",
        "  listen: 127.0.0.1:8554",
    ]


def test_live_stream_sync_refreshes_list_for_hot_add(tmp_path: Path) -> None:
    """A hot-added camera is live right away, not after the cache ages out."""
    go2rtc = _cached_go2rtc(tmp_path)
    with patch(
        "tns.components.go2rtc.requests.get",
        return_value=_streams_response(["cam_1"]),
    ):
        go2rtc.configured_cameras()

    new_config = {"streams": {"cam_1": "rtsp://a", "cam_2": "rtsp://b"}}
    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(tmp_path / "go2rtc.yaml")),
        patch("tns.components.go2rtc.requests.put", return_value=Mock()),
        patch(
            "tns.components.go2rtc.requests.get",
            return_value=_streams_response(["cam_1", "cam_2"]),
        ),
    ):
        assert go2rtc.sync_streams_live(new_config) is True
    assert go2rtc.configured_cameras() == ["cam_1", "cam_2"]


def test_unload_and_stop_terminate_and_close_log(tmp_path: Path) -> None:
    """unload(vis) terminates subprocess with timeout wait and closes log handle."""
    unsubscribe = Mock()
    vis = Mock(data={})
    vis.register_signal_handler.return_value = unsubscribe

    config_path = tmp_path / "go2rtc.yaml"
    log_path = tmp_path / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None

    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch(
            "tns.components.go2rtc.RestartablePopen", return_value=mock_proc
        ) as mock_popen,
        patch(
            "tns.components.go2rtc.requests.get",
            return_value=Mock(status_code=HTTPStatus.OK),
        ),
    ):
        setup(vis, validate_config(CONFIG_SCHEMA, {"go2rtc": {}}))

    log_handle = mock_popen.call_args.kwargs["stdout"]
    unload(vis)

    assert COMPONENT not in vis.data
    unsubscribe.assert_called_once()
    mock_proc.terminate.assert_called_once()
    mock_proc.communicate.assert_called_once_with(timeout=5)
    mock_proc.kill.assert_not_called()
    assert log_handle.closed

    # Subsequent unload when already popped is a safe no-op
    unload(vis)


def test_stop_kills_process_on_communicate_timeout(tmp_path: Path) -> None:
    """stop() escalates to proc.kill() when communicate(timeout=5) expires."""
    vis = Mock(data={})
    config_path = tmp_path / "go2rtc.yaml"
    log_path = tmp_path / "go2rtc.log"
    fake_bin = tmp_path / "go2rtc"
    fake_bin.write_text("", encoding="utf-8")

    mock_proc = MagicMock()
    mock_proc.poll.return_value = None
    mock_proc.communicate.side_effect = [
        sp.TimeoutExpired(cmd="go2rtc", timeout=5),
        (None, None),
    ]

    with (
        patch("tns.components.go2rtc.GO2RTC_CONFIG", str(config_path)),
        patch("tns.components.go2rtc.GO2RTC_LOG_PATH", str(log_path)),
        patch("tns.components.go2rtc.find_go2rtc_binary", return_value=str(fake_bin)),
        patch(
            "tns.components.go2rtc.RestartablePopen", return_value=mock_proc
        ) as mock_popen,
        patch(
            "tns.components.go2rtc.requests.get",
            return_value=Mock(status_code=HTTPStatus.OK),
        ),
    ):
        go2rtc = Go2RTC(vis, {COMPONENT: {}})

    log_handle = mock_popen.call_args.kwargs["stdout"]
    go2rtc.stop()

    mock_proc.terminate.assert_called_once()
    assert mock_proc.communicate.call_count == 2
    mock_proc.communicate.assert_any_call(timeout=5)
    mock_proc.communicate.assert_any_call()
    mock_proc.kill.assert_called_once()
    assert log_handle.closed


def test_terminate_stale_go2rtc_processes_only_kills_matching_config(
    tmp_path: Path,
) -> None:
    """Only orphaned go2rtc processes running TNS's config path are terminated."""
    from tns.components.go2rtc import (  # noqa: PLC0415
        _terminate_stale_go2rtc_processes,
    )

    tns_cfg = str(tmp_path / "go2rtc.yaml")
    other_cfg = str(tmp_path / "other.yaml")

    matching = MagicMock()
    matching.pid = 1001
    matching.info = {
        "pid": 1001,
        "name": "go2rtc.exe",
        "cmdline": ["go2rtc.exe", "--config", tns_cfg],
    }

    unrelated = MagicMock()
    unrelated.pid = 1002
    unrelated.info = {
        "pid": 1002,
        "name": "go2rtc.exe",
        "cmdline": ["go2rtc.exe", "--config", other_cfg],
    }

    with (
        patch(
            "tns.components.go2rtc.psutil.process_iter",
            return_value=[matching, unrelated],
        ),
        patch(
            "tns.components.go2rtc.psutil.wait_procs",
            return_value=([matching], []),
        ),
    ):
        _terminate_stale_go2rtc_processes(tns_cfg)

    matching.terminate.assert_called_once()
    unrelated.terminate.assert_not_called()
