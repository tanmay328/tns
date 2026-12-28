"""go2rtc component."""

from __future__ import annotations

import ipaddress
import logging
import os
import shutil
import socket
import subprocess as sp
import sys
import threading
import time
from http import HTTPStatus
from typing import TYPE_CHECKING, Any, TextIO

import psutil
import requests
from pydantic import Field
from ruamel.yaml import YAML

import tns
from tns.const import CONFIG_DIR, TNS_SIGNAL_LAST_WRITE
from tns.exceptions import ComponentNotReady, DataStreamNotLoaded
from tns.helpers.config_model import ComponentRoot
from tns.helpers.go2rtc_streams import is_same_source, with_time_limit
from tns.helpers.platform import is_windows
from tns.watchdog.subprocess_watchdog import RestartablePopen

from .const import (
    COMPONENT,
    DEFAULT_GO2RTC_NETWORK_WATCH_SEC,
    DEFAULT_GO2RTC_RTSP_PORT,
    DESC_COMPONENT,
    ENV_GO2RTC_BIN,
    ENV_GO2RTC_NETWORK_WATCH_SEC,
    ENV_GO2RTC_RESTREAM,
    ENV_GO2RTC_RTSP_PORT,
    GO2RTC_API_PORT,
    GO2RTC_API_URL,
    GO2RTC_CONFIG,
    GO2RTC_LOG_PATH,
    GO2RTC_NETWORK_CHANGE_CONFIRMATIONS,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import TNS

LOGGER = logging.getLogger(__name__)

_READY_TIMEOUT_SECONDS = 10.0
_READY_POLL_INTERVAL_SECONDS = 0.2
_STOP_TIMEOUT_SECONDS = 5
# Camera.as_dict() reads live_stream_available for every camera on every
# /cameras request, on the Tornado loop. Serving a cached stream list (refreshed
# off-thread once it is this old) keeps blocking HTTP off the event loop.
STREAMS_CACHE_TTL_SECONDS = 2.0


class Go2RTCRoot(ComponentRoot):
    """Config with the go2rtc component at the root."""

    go2rtc: dict[Any, Any] = Field(description=DESC_COMPONENT)


CONFIG_SCHEMA = Go2RTCRoot


def _terminate_stale_go2rtc_processes(config_path: str) -> None:
    """Terminate orphaned go2rtc processes started with the same TNS config."""
    norm_config = os.path.normcase(os.path.normpath(config_path))
    stale_procs: list[psutil.Process] = []
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            name = (proc.info.get("name") or "").lower()
            if "go2rtc" not in name:
                continue
            cmdline = proc.info.get("cmdline") or []
            if any(
                os.path.normcase(os.path.normpath(arg)) == norm_config
                for arg in cmdline
                if arg
            ):
                stale_procs.append(proc)
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            continue

    if not stale_procs:
        return

    for proc in stale_procs:
        LOGGER.warning(
            "Terminating stale go2rtc process (pid=%s) holding %s",
            proc.pid,
            config_path,
        )
        try:
            proc.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass

    _, alive = psutil.wait_procs(stale_procs, timeout=3)
    for proc in alive:
        try:
            proc.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            pass


def find_go2rtc_binary() -> str | None:
    """Locate the native go2rtc executable across Windows and POSIX hosts."""
    env_path = os.getenv(ENV_GO2RTC_BIN)
    if env_path:
        if os.path.isfile(env_path):
            return env_path
        LOGGER.error(
            "%s is set to '%s', but the file does not exist",
            ENV_GO2RTC_BIN,
            env_path,
        )
        return None

    binary_name = "go2rtc.exe" if is_windows() else "go2rtc"
    exe_dir = os.path.dirname(sys.executable)
    tns_dir = os.path.dirname(tns.__file__) if tns.__file__ else ""

    candidate_dirs = [
        exe_dir,
        os.path.join(exe_dir, "bin"),
    ]
    if tns_dir:
        candidate_dirs.extend(
            [
                os.path.join(tns_dir, "bin"),
                os.path.abspath(os.path.join(tns_dir, "..", "..", "native", "bin")),
            ]
        )
    candidate_dirs.append(os.path.join(CONFIG_DIR, "bin"))

    for candidate_dir in candidate_dirs:
        candidate = os.path.join(candidate_dir, binary_name)
        if os.path.isfile(candidate):
            return candidate

    return shutil.which("go2rtc")


def local_webrtc_addresses() -> frozenset[str]:
    """Return the host IPv4 addresses go2rtc binds WebRTC UDP sockets to.

    go2rtc enumerates interface IPs once at startup and binds one UDP socket per
    IP when its WebRTC listen address has no host, so a DHCP/wifi address change
    leaves it on the old IP until it restarts. IPv6 is left out on purpose:
    privacy addresses rotate on their own and would cause needless restarts.
    """
    try:
        stats = psutil.net_if_stats()
        interfaces = psutil.net_if_addrs()
    except (OSError, RuntimeError):
        return frozenset()
    addresses: set[str] = set()
    for name, entries in interfaces.items():
        stat = stats.get(name)
        if stat is None or not stat.isup:
            continue
        for entry in entries:
            if entry.family != socket.AF_INET:
                continue
            try:
                ip = ipaddress.ip_address(entry.address)
            except ValueError:
                continue
            if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
                continue
            addresses.add(str(ip))
    return frozenset(addresses)


def network_watch_interval() -> float:
    """Return the host-address watch interval in seconds (0 disables it)."""
    raw = (os.getenv(ENV_GO2RTC_NETWORK_WATCH_SEC) or "").strip()
    if not raw:
        return DEFAULT_GO2RTC_NETWORK_WATCH_SEC
    try:
        return max(0.0, float(raw))
    except ValueError:
        LOGGER.warning(
            "Ignoring invalid %s=%r; using %.0fs",
            ENV_GO2RTC_NETWORK_WATCH_SEC,
            raw,
            DEFAULT_GO2RTC_NETWORK_WATCH_SEC,
        )
        return DEFAULT_GO2RTC_NETWORK_WATCH_SEC


def webrtc_binds_per_interface(go2rtc_config: dict[str, Any]) -> bool:
    """Return whether go2rtc picks WebRTC bind IPs itself (no explicit host)."""
    webrtc = go2rtc_config.get("webrtc") if isinstance(go2rtc_config, dict) else None
    listen = webrtc.get("listen") if isinstance(webrtc, dict) else None
    if listen is None:
        return True
    host = str(listen).strip().split("/", 1)[0].rsplit(":", 1)[0]
    return host == ""


def _is_open_to_network(listen: Any) -> bool:
    """Return whether other computers can reach a go2rtc listen address."""
    address = str(listen or "").strip()
    if not address:
        return False
    host = address.rsplit(":", 1)[0].strip("[]")
    if host.lower() == "localhost":
        return False
    try:
        return not ipaddress.ip_address(host).is_loopback
    except ValueError:
        return True


def setup(vis: TNS, config: Go2RTCRoot) -> bool:
    """Set up the go2rtc component."""
    go2rtc = Go2RTC(vis, {COMPONENT: config.go2rtc})
    vis.data[COMPONENT] = go2rtc
    try:
        unsubscribe = vis.register_signal_handler(TNS_SIGNAL_LAST_WRITE, go2rtc.stop)
        go2rtc.set_shutdown_unsubscribe(unsubscribe)
    except DataStreamNotLoaded:
        LOGGER.debug(
            "DataStream not loaded; skipping go2rtc shutdown signal registration"
        )

    return True


def unload(vis: TNS) -> None:
    """Unload the go2rtc component."""
    go2rtc: Go2RTC | None = vis.data.pop(COMPONENT, None)
    if go2rtc is not None:
        go2rtc.stop()


class Go2RTC:
    """Manage native go2rtc configuration and subprocess lifecycle."""

    def __init__(self, vis: TNS, config: dict[str, Any]) -> None:
        """Initialize go2rtc."""
        self._vis = vis
        self._config = config
        self._lock = threading.Lock()
        self._process: RestartablePopen | None = None
        self._log_file: TextIO | None = None
        self._stopping = False
        self._unsubscribe_shutdown: Callable[[], None] | None = None
        self._network_baseline: frozenset[str] = frozenset()
        self._network_candidate: frozenset[str] | None = None
        self._network_candidate_hits = 0
        self._network_watch_stop = threading.Event()
        self._network_watch_thread: threading.Thread | None = None
        self._streams_cache: list[str] | None = None
        self._streams_cache_at = 0.0
        self._streams_refreshing = False
        self._open_listen_warned: set[tuple[str, str]] = set()

        self._create_config()
        self.restart()

    def set_shutdown_unsubscribe(self, unsubscribe: Callable[[], None]) -> None:
        """Store the shutdown signal unsubscribe callback."""
        with self._lock:
            if self._stopping:
                unsubscribe()
                return
            self._unsubscribe_shutdown = unsubscribe

    def _config_for_go2rtc(self) -> dict[Any, Any]:
        """Return the user's go2rtc options, reachable only from this PC by default.

        go2rtc has no login and listens on every address unless told otherwise,
        which shows all cameras and their passwords to the network. Viewers go
        through the TNS web server; only WebRTC (8555) stays open, for video that
        TNS has already authorized.
        """
        config = dict(self._config[COMPONENT])
        rtsp_port = self.rtsp_port
        defaults = {
            "api": f"127.0.0.1:{GO2RTC_API_PORT}",
            "rtsp": f"127.0.0.1:{rtsp_port}" if rtsp_port else "",
        }
        for section, default in defaults.items():
            options = config.get(section)
            if options is None:
                options = {}
            if not isinstance(options, dict):
                continue
            listen = options.get("listen")
            if listen is None:
                config[section] = {**options, "listen": default}
                continue
            key = (section, str(listen))
            if _is_open_to_network(listen) and key not in self._open_listen_warned:
                self._open_listen_warned.add(key)
                LOGGER.warning(
                    "go2rtc: %s: listen: '%s' in config.yaml lets other computers "
                    "reach all cameras without a TNS login. Remove it to allow "
                    "only this PC",
                    section,
                    listen,
                )
        if isinstance(streams := config.get("streams"), dict):
            config["streams"] = {
                name: [with_time_limit(source) for source in sources]
                if isinstance(sources, list)
                else with_time_limit(sources)
                for name, sources in streams.items()
            }
        return config

    def _create_config(self) -> None:
        config_dir = os.path.dirname(GO2RTC_CONFIG)
        if config_dir:
            os.makedirs(config_dir, exist_ok=True)
        yaml = YAML()
        # go2rtc edits this file itself on every stream update, and refuses when
        # list items are not indented; TNS then has to restart it, which drops
        # live view on every camera.
        yaml.indent(mapping=2, sequence=4, offset=2)
        with open(GO2RTC_CONFIG, "w", encoding="utf-8") as config_file:
            yaml.dump(self._config_for_go2rtc(), config_file)

    def _wait_for_ready(
        self, proc: RestartablePopen, timeout: float = _READY_TIMEOUT_SECONDS
    ) -> bool:
        """Wait briefly for the go2rtc HTTP API to accept requests."""
        deadline = time.monotonic() + timeout
        streams_url = f"{GO2RTC_API_URL}/api/streams"
        while not self._stopping and time.monotonic() < deadline:
            if proc.poll() is not None:
                LOGGER.error(
                    "go2rtc process exited prematurely with code %s",
                    proc.poll(),
                )
                return False
            try:
                response = requests.get(streams_url, timeout=1)
                if response.status_code == HTTPStatus.OK:
                    LOGGER.debug("go2rtc API is ready at %s", GO2RTC_API_URL)
                    return True
            except requests.RequestException:
                pass
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            time.sleep(min(_READY_POLL_INTERVAL_SECONDS, remaining))

        if not self._stopping:
            LOGGER.warning(
                "Timed out waiting %.1fs for go2rtc API readiness at %s",
                timeout,
                GO2RTC_API_URL,
            )
        return False

    def start(self) -> None:
        """Start go2rtc natively via RestartablePopen and wait for API readiness."""
        with self._lock:
            if self._stopping:
                return
            if self._process is not None and self._process.poll() is None:
                return

            binary = find_go2rtc_binary()
            if not binary:
                LOGGER.error(
                    "go2rtc binary not found. Install go2rtc on PATH, bundle it "
                    "into '%s', or set %s to the binary path.",
                    os.path.join(CONFIG_DIR, "bin"),
                    ENV_GO2RTC_BIN,
                )
                raise ComponentNotReady("go2rtc binary not found")

            _terminate_stale_go2rtc_processes(GO2RTC_CONFIG)

            if self._log_file is not None:
                try:
                    self._log_file.close()
                except OSError:
                    LOGGER.debug("Failed closing previous go2rtc log", exc_info=True)
                self._log_file = None

            log_dir = os.path.dirname(GO2RTC_LOG_PATH)
            if log_dir:
                os.makedirs(log_dir, exist_ok=True)

            log_file = open(GO2RTC_LOG_PATH, "a", encoding="utf-8")
            try:
                popen_kwargs: dict[str, Any] = {
                    "name": "tns_go2rtc",
                    "stage": TNS_SIGNAL_LAST_WRITE,
                    "stdout": log_file,
                    "stderr": sp.STDOUT,
                }
                create_no_window = getattr(sp, "CREATE_NO_WINDOW", None)
                if is_windows() and create_no_window is not None:
                    popen_kwargs["creationflags"] = create_no_window

                proc = RestartablePopen(
                    [binary, "--config", GO2RTC_CONFIG],
                    **popen_kwargs,
                )
            except Exception:
                log_file.close()
                raise

            self._log_file = log_file
            self._process = proc
            self._network_baseline = local_webrtc_addresses()
            self._network_candidate = None
            self._network_candidate_hits = 0

        if self._wait_for_ready(proc):
            self._refresh_streams_cache()
        self._start_network_watch()

    def configured_cameras(self) -> list[str]:
        """Return a list of configured cameras.

        During shutdown (or when go2rtc is already dead) skip the HTTP call so
        Ctrl+C does not spam ConnectionRefused ERROR tracebacks while the UI
        still polls ``/api/v1/camera/...``.
        """
        with self._lock:
            stopping = self._stopping
            proc = self._process
            cached = self._streams_cache
            stale = (
                time.monotonic() - self._streams_cache_at >= STREAMS_CACHE_TTL_SECONDS
            )
            start_refresh = (
                cached is not None and stale and not self._streams_refreshing
            )
            if start_refresh:
                self._streams_refreshing = True
        if stopping or proc is None or proc.poll() is not None:
            if start_refresh:
                with self._lock:
                    self._streams_refreshing = False
            return []

        if cached is None:
            return self._refresh_streams_cache()
        if start_refresh:
            threading.Thread(
                target=self._refresh_streams_cache,
                name="tns_go2rtc_streams_refresh",
                daemon=True,
            ).start()
        return list(cached)

    def _refresh_streams_cache(self) -> list[str]:
        """Fetch the go2rtc stream list and store it for configured_cameras().

        A failed fetch keeps the previous list (one slow or failed API call
        must not make every camera look offline) and returns it.
        """
        try:
            response = requests.get(f"{GO2RTC_API_URL}/api/streams", timeout=2)
            response.raise_for_status()
            streams = list(response.json())
        except (requests.RequestException, ValueError, TypeError) as err:
            LOGGER.warning("Failed to fetch cameras from go2rtc: %s", err)
            with self._lock:
                self._streams_refreshing = False
                self._streams_cache_at = time.monotonic()
                return list(self._streams_cache or [])
        with self._lock:
            self._streams_cache = streams
            self._streams_cache_at = time.monotonic()
            self._streams_refreshing = False
        return list(streams)

    @property
    def is_running(self) -> bool:
        """Return whether the managed go2rtc subprocess is currently alive."""
        with self._lock:
            return (
                not self._stopping
                and self._process is not None
                and self._process.poll() is None
            )

    @property
    def rtsp_port(self) -> int | None:
        """Return the local go2rtc RTSP restream port, or None if disabled."""
        go2rtc_cfg = self._config.get(COMPONENT)
        if isinstance(go2rtc_cfg, dict):
            rtsp_cfg = go2rtc_cfg.get("rtsp")
            if isinstance(rtsp_cfg, dict) and "listen" in rtsp_cfg:
                listen = str(rtsp_cfg.get("listen") or "").strip()
                if not listen:
                    return None
                port_part = listen.rsplit(":", 1)[-1]
                try:
                    return int(port_part)
                except ValueError:
                    return None
        env_port = (os.getenv(ENV_GO2RTC_RTSP_PORT) or "").strip()
        if env_port:
            try:
                return int(env_port)
            except ValueError:
                return DEFAULT_GO2RTC_RTSP_PORT
        return DEFAULT_GO2RTC_RTSP_PORT

    def get_restream_rtsp_url(self, stream_name: str) -> str | None:
        """Return local go2rtc RTSP URL for stream_name when safe to share.

        Allows FFmpeg recording/analysis to share a single upstream RTSP
        connection with go2rtc live view (eliminating duplicate NVR pulls and
        keeping HD live streams warm in memory).
        """
        restream_env = (os.getenv(ENV_GO2RTC_RESTREAM) or "true").strip().lower()
        if restream_env in {"0", "false", "no", "off"}:
            return None
        if not self.is_running:
            return None
        port = self.rtsp_port
        if not port:
            return None

        go2rtc_cfg = self._config.get(COMPONENT)
        streams = (
            go2rtc_cfg.get("streams")
            if isinstance(go2rtc_cfg, dict)
            and isinstance(go2rtc_cfg.get("streams"), dict)
            else {}
        )
        raw_sources = streams.get(stream_name)
        if not raw_sources:
            return None

        source_list = raw_sources if isinstance(raw_sources, list) else [raw_sources]
        loop_markers = (f"127.0.0.1:{port}", f"localhost:{port}")
        valid_source = False
        for src in source_list:
            src_str = str(src or "").strip()
            if not src_str:
                continue
            if any(marker in src_str for marker in loop_markers):
                return None
            valid_source = True
        if not valid_source:
            return None

        return f"rtsp://127.0.0.1:{port}/{stream_name}"

    def serves_source(self, stream_name: str, url: str) -> bool:
        """Return if a stream has exactly this source, and not one from old settings."""
        go2rtc_cfg = self._config.get(COMPONENT)
        streams = go2rtc_cfg.get("streams") if isinstance(go2rtc_cfg, dict) else None
        return isinstance(streams, dict) and is_same_source(
            streams.get(stream_name), url
        )

    def sync_streams_live(self, new_go2rtc_config: dict[str, Any]) -> bool:
        """Hot-sync go2rtc streams via HTTP API without restarting the process."""
        old_cfg = self._config.get(COMPONENT) or {}
        old_streams = (
            old_cfg.get("streams")
            if isinstance(old_cfg, dict) and isinstance(old_cfg.get("streams"), dict)
            else {}
        )
        new_streams = (
            new_go2rtc_config.get("streams")
            if isinstance(new_go2rtc_config.get("streams"), dict)
            else {}
        )

        self._config[COMPONENT] = new_go2rtc_config
        self._create_config()

        with self._lock:
            if self._stopping:
                return True
            proc = self._process

        if proc is None or proc.poll() is not None:
            return False

        try:
            for name, sources in new_streams.items():
                if old_streams.get(name) == sources:
                    continue
                src_list = sources if isinstance(sources, list) else [sources]
                params: list[tuple[str, str]] = [("name", str(name))]
                params.extend(
                    ("src", with_time_limit(str(src))) for src in src_list if src
                )
                response = requests.put(
                    f"{GO2RTC_API_URL}/api/streams",
                    params=params,
                    timeout=5,
                )
                response.raise_for_status()

            for name in set(old_streams) - set(new_streams):
                response = requests.delete(
                    f"{GO2RTC_API_URL}/api/streams",
                    params={"src": str(name)},
                    timeout=5,
                )
                if response.status_code not in (
                    HTTPStatus.OK,
                    HTTPStatus.NO_CONTENT,
                    HTTPStatus.NOT_FOUND,
                ):
                    response.raise_for_status()
        except requests.RequestException as err:
            LOGGER.warning(
                "Live go2rtc stream sync failed (%s); falling back to restart", err
            )
            return False

        self._refresh_streams_cache()
        return True

    def _start_network_watch(self) -> None:
        """Start the host-address watcher once, when it applies."""
        interval = network_watch_interval()
        with self._lock:
            if (
                self._stopping
                or interval <= 0
                or self._network_watch_thread is not None
                or not webrtc_binds_per_interface(self._config.get(COMPONENT) or {})
            ):
                return
            thread = threading.Thread(
                target=self._network_watch_loop,
                args=(interval,),
                name="tns_go2rtc_network_watch",
                daemon=True,
            )
            self._network_watch_thread = thread
        thread.start()

    def _network_watch_loop(self, interval: float) -> None:
        while not self._network_watch_stop.wait(interval):
            try:
                self.check_network_change()
            except Exception:  # pylint: disable=broad-except
                LOGGER.debug("go2rtc network watch check failed", exc_info=True)

    def check_network_change(self, current: frozenset[str] | None = None) -> bool:
        """Restart go2rtc once a changed host address set has persisted.

        Returns True when a restart was triggered. A set seen with no usable
        address (every adapter down) never triggers a restart, and a blip that
        returns to the original addresses resets the pending change.
        """
        if current is None:
            current = local_webrtc_addresses()
        with self._lock:
            if self._stopping or self._process is None:
                return False
            if not current or current == self._network_baseline:
                self._network_candidate = None
                self._network_candidate_hits = 0
                return False
            if current != self._network_candidate:
                self._network_candidate = current
                self._network_candidate_hits = 1
            else:
                self._network_candidate_hits += 1
            if self._network_candidate_hits < GO2RTC_NETWORK_CHANGE_CONFIRMATIONS:
                return False
            previous = self._network_baseline
            self._network_baseline = current
            self._network_candidate = None
            self._network_candidate_hits = 0

        LOGGER.warning(
            "Host network addresses changed (%s -> %s); restarting go2rtc so "
            "WebRTC live view binds to the current addresses",
            ", ".join(sorted(previous)) or "none",
            ", ".join(sorted(current)),
        )
        self.restart()
        return True

    def restart(self) -> None:
        """Start go2rtc if stopped, otherwise reload via HTTP API or subprocess."""
        with self._lock:
            if self._stopping:
                return
            proc = self._process

        if proc is None or proc.poll() is not None:
            self.start()
            return

        LOGGER.debug("Restarting go2rtc")
        if is_windows():
            # go2rtc answers "OK" there and goes on as before: a program can not
            # replace itself on Windows
            proc.restart()
            if self._wait_for_ready(proc):
                self._refresh_streams_cache()
            return
        try:
            response = requests.post(f"{GO2RTC_API_URL}/api/restart", timeout=5)
        except requests.RequestException as err:
            LOGGER.warning(
                "Failed to restart go2rtc via HTTP API (%s); restarting subprocess",
                err,
            )
            proc.restart()
            if self._wait_for_ready(proc):
                self._refresh_streams_cache()
            return

        if response.status_code == HTTPStatus.OK:
            LOGGER.debug("Go2RTC restarted successfully")
            if self._wait_for_ready(proc):
                self._refresh_streams_cache()
            return

        LOGGER.warning(
            "Failed to restart go2rtc via HTTP API (%s: %s); restarting subprocess",
            response.status_code,
            response.text,
        )
        proc.restart()
        if self._wait_for_ready(proc):
            self._refresh_streams_cache()

    def stop(self) -> None:
        """Stop go2rtc cleanly and release log file handles."""
        self._network_watch_stop.set()
        with self._lock:
            self._stopping = True
            unsubscribe = self._unsubscribe_shutdown
            self._unsubscribe_shutdown = None
            proc = self._process
            self._process = None
            log_file = self._log_file
            self._log_file = None

        if unsubscribe is not None:
            try:
                unsubscribe()
            except Exception:
                LOGGER.debug(
                    "Failed to unsubscribe go2rtc shutdown handler", exc_info=True
                )

        if proc is not None:
            LOGGER.debug("Stopping go2rtc subprocess")
            try:
                proc.terminate()
                try:
                    proc.communicate(timeout=_STOP_TIMEOUT_SECONDS)
                except sp.TimeoutExpired:
                    LOGGER.warning("go2rtc did not exit cleanly, killing process")
                    proc.kill()
                    proc.communicate()
            except OSError:
                LOGGER.debug("Error stopping go2rtc subprocess", exc_info=True)

        if log_file is not None:
            try:
                log_file.close()
            except OSError:
                LOGGER.debug("Failed closing go2rtc log file", exc_info=True)
