"""TNS webserver."""

from __future__ import annotations

import asyncio
import logging
import mimetypes
import os
import secrets
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

import tornado.ioloop
import tornado.web
from tornado.routing import PathMatches

from tns.components.webserver.auth import Auth
from tns.components.webserver.rate_limit import RateLimiter
from tns.const import CONFIG_DIR, DEFAULT_PORT, TNS_SIGNAL_SHUTDOWN
from tns.exceptions import ComponentNotReady
from tns.helpers import normalize_subpath, utcnow
from tns.helpers.hang_watchdog import (
    HANG_DUMP_DIR_NAME,
    HangWatchdog,
    hang_watchdog_seconds,
)
from tns.helpers.platform import list_names
from tns.helpers.storage import Storage

from .api import APIRouter
from .config import RateLimits, WebserverConfig, WebserverRoot
from .const import (
    COMPONENT,
    CONFIG_RATE_LIMIT_LOGIN,
    CONFIG_RATE_LIMIT_ONBOARDING,
    CONFIG_RATE_LIMIT_TOKEN,
    DOWNLOAD_PATH,
    DOWNLOAD_TOKENS,
    PUBLIC_IMAGE_TOKENS,
    PUBLIC_IMAGES_PATH,
    WEBSERVER_STORAGE_KEY,
    WEBSOCKET_COMMANDS,
    WEBSOCKET_CONNECTIONS,
)
from .file_key_handler import FileKeyHandler
from .frontend_handler import (
    FrontendSPAHandler,
    ImmutableStaticFileHandler,
    resolve_frontend_dir,
)
from .live_proxy_handler import LIVE_PROXY_CONNECTIONS, LiveStreamProxyHandler
from .stream_handler import DynamicStreamHandler, StaticStreamHandler
from .websocket_api import WebSocketHandler
from .websocket_api.commands import (
    export_recording,
    export_snapshot,
    export_timespan,
    get_cameras,
    get_config,
    get_entities,
    get_setup_status,
    handle_reload_config,
    handle_render_template,
    ping,
    render_timelapse,
    restart_tns,
    save_config,
    subscribe_event,
    subscribe_states,
    subscribe_timespans,
    unsubscribe_event,
    unsubscribe_states,
    unsubscribe_timespans,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns import TNS
    from tns.components.webserver.download_token import DownloadToken
    from tns.components.webserver.public_image_token import PublicImageToken


LOGGER = logging.getLogger(__name__)


CONFIG_SCHEMA = WebserverRoot

_MIN_PORT = 1
_MAX_PORT = 65535

# Named request-class executor pools. Splitting these off the shared Tornado
# default executor keeps live-view HLS and auth responsive when a slow DB/disk
# call (purge, config save, analytics query) saturates another class. Sizes are
# derived from the host CPU count (never hardcoded to one machine) with sane
# floors/caps and an env override per pool.
_REQUEST_POOL_SPECS: dict[str, tuple[str, int, int]] = {
    # name: (env override, floor, cap)
    "hls_live": ("TNS_POOL_HLS_LIVE", 4, 16),
    "media_api": ("TNS_POOL_MEDIA_API", 2, 8),
    "config_api": ("TNS_POOL_CONFIG_API", 2, 4),
}


def _resolve_pool_size(env_var: str, floor: int, cap: int) -> int:
    """Resolve a pool size from an env override or the host CPU count."""
    override = os.environ.get(env_var, "").strip()
    if override:
        try:
            parsed = int(override)
            if parsed >= 1:
                return parsed
        except ValueError:
            pass
    cpu = os.cpu_count() or 4
    return max(floor, min(cap, cpu))


def run_background(coro: Any, registry: set[asyncio.Task]) -> asyncio.Task:
    """Schedule a fire-and-forget coroutine, tracked in ``registry``.

    Generalizes the recordings fire-and-forget precedent so endpoints do not
    copy-paste the create-task / track / discard dance. The task is added to
    ``registry`` and removed on completion so callers (and tests) can await all
    outstanding work.
    """
    task = asyncio.create_task(coro)
    registry.add(task)
    task.add_done_callback(registry.discard)
    return task


def _create_request_pools() -> dict[str, ThreadPoolExecutor]:
    """Create the named request-class executor pools."""
    return {
        name: ThreadPoolExecutor(
            max_workers=_resolve_pool_size(env_var, floor, cap),
            thread_name_prefix=f"tns_{name}",
        )
        for name, (env_var, floor, cap) in _REQUEST_POOL_SPECS.items()
    }


def setup(vis: TNS, config: WebserverRoot) -> bool:
    """Set up the webserver component."""
    webserver = Webserver(vis, config.webserver)
    vis.register_signal_handler(TNS_SIGNAL_SHUTDOWN, webserver.stop)

    webserver.register_websocket_command(ping)
    webserver.register_websocket_command(subscribe_event)
    webserver.register_websocket_command(unsubscribe_event)
    webserver.register_websocket_command(subscribe_states)
    webserver.register_websocket_command(unsubscribe_states)
    webserver.register_websocket_command(get_cameras)
    webserver.register_websocket_command(get_config)
    webserver.register_websocket_command(save_config)
    webserver.register_websocket_command(restart_tns)
    webserver.register_websocket_command(handle_reload_config)
    webserver.register_websocket_command(get_entities)
    webserver.register_websocket_command(subscribe_timespans)
    webserver.register_websocket_command(unsubscribe_timespans)
    webserver.register_websocket_command(export_recording)
    webserver.register_websocket_command(export_snapshot)
    webserver.register_websocket_command(export_timespan)
    webserver.register_websocket_command(render_timelapse)
    webserver.register_websocket_command(handle_render_template)
    webserver.register_websocket_command(get_setup_status)

    webserver.start()

    return True


class WebserverStore:
    """Webserver storage."""

    def __init__(self, vis: TNS) -> None:
        self._store = Storage(vis, WEBSERVER_STORAGE_KEY)
        self._data = self._store.load()

    @property
    def cookie_secret(self) -> str:
        """Return cookie secret."""
        if "cookie_secret" not in self._data:
            self._data["cookie_secret"] = secrets.token_hex(64)
            self._store.save(self._data)
        return self._data["cookie_secret"]


def resolve_webserver_port(config_port: int | None) -> int:
    """Resolve the Tornado webserver listen port."""
    if config_port is not None:
        if not _MIN_PORT <= config_port <= _MAX_PORT:
            raise ValueError(
                f"Invalid webserver port {config_port}: "
                f"must be between {_MIN_PORT} and {_MAX_PORT}"
            )
        return config_port

    env_port = os.getenv("TNS_PORT")
    if env_port is not None and env_port.strip():
        try:
            port = int(env_port.strip())
        except ValueError as error:
            raise ValueError(
                f"Invalid TNS_PORT value {env_port!r}: must be an integer"
            ) from error
        if not _MIN_PORT <= port <= _MAX_PORT:
            raise ValueError(
                f"Invalid TNS_PORT value {port}: "
                f"must be between {_MIN_PORT} and {_MAX_PORT}"
            )
        return port

    return DEFAULT_PORT


def create_application(
    vis: TNS,
    config: WebserverConfig,
    cookie_secret: str,
    *,
    xsrf_cookies: bool = True,
) -> tornado.web.Application:
    """Return tornado web app."""
    frontend_dir = resolve_frontend_dir()
    if frontend_dir is None:
        LOGGER.warning(
            "Frontend build directory not found; UI routes will return 503 until "
            "frontend/dist is built or TNS_FRONTEND_DIR is configured"
        )

    application = tornado.web.Application(
        [
            (
                r"/(?P<camera>[A-Za-z0-9_]+)/mjpeg-stream$",
                DynamicStreamHandler,
                {"vis": vis},
            ),
            (
                (
                    r"/(?P<camera>[A-Za-z0-9_]+)/mjpeg-streams/"
                    r"(?P<mjpeg_stream>[A-Za-z0-9_\-]+)$"
                ),
                StaticStreamHandler,
                {"vis": vis},
            ),
            (
                (
                    r"/(?P<camera>[A-Za-z0-9_]+)/static-mjpeg-streams/"
                    r"(?P<mjpeg_stream>[A-Za-z0-9_\-]+)$"
                ),
                StaticStreamHandler,
                {"vis": vis},
            ),
            (r"/websocket$", WebSocketHandler, {"vis": vis}),
            (r"/live$", LiveStreamProxyHandler, {"vis": vis}),
        ],
        debug=config.debug,
        autoreload=False,
        compress_response=True,
        cookie_secret=cookie_secret,
        xsrf_cookies=xsrf_cookies,
        default_handler_class=FrontendSPAHandler,
        default_handler_args={"vis": vis, "frontend_dir": frontend_dir},
    )
    handlers: list[tuple[Any, ...]] = [
        (PathMatches(r"/api/.*"), APIRouter(vis, application)),
        (r"/file/([A-Za-z0-9_]+/[0-9a-f]+)$", FileKeyHandler, {"vis": vis}),
    ]
    if frontend_dir is not None:
        assets_dir = os.path.join(frontend_dir, "assets")
        if os.path.isdir(assets_dir):
            handlers.append(
                (r"/assets/(.*)", ImmutableStaticFileHandler, {"path": assets_dir})
            )
        static_dir = os.path.join(frontend_dir, "static")
        if os.path.isdir(static_dir):
            handlers.append(
                (r"/static/(.*)", ImmutableStaticFileHandler, {"path": static_dir})
            )
    application.add_handlers(r".*", handlers)
    return application


class Webserver(threading.Thread):
    """Webserver."""

    def __init__(self, vis: TNS, config: WebserverConfig) -> None:
        super().__init__(name="Tornado Webserver", daemon=True)
        self._vis = vis
        self._config = config
        self._auth: Auth | None = None
        if config.auth is not None:
            self._auth = Auth(vis, config.auth)
        self._store = WebserverStore(vis)
        self._subpath = normalize_subpath(config.subpath)

        # Rate limiters for auth-sensitive endpoints, keyed by bucket name.
        rate_limits = (
            config.auth.rate_limits if config.auth is not None else RateLimits()
        )
        self._rate_limiters: dict[str, RateLimiter] = {
            bucket: RateLimiter(
                max_attempts=rate_limit.max_attempts,
                window_seconds=rate_limit.window_seconds,
            )
            for bucket, rate_limit in (
                (CONFIG_RATE_LIMIT_LOGIN, rate_limits.login),
                (CONFIG_RATE_LIMIT_TOKEN, rate_limits.token),
                (CONFIG_RATE_LIMIT_ONBOARDING, rate_limits.onboarding),
            )
        }

        vis.data[COMPONENT] = self
        vis.data[WEBSOCKET_COMMANDS] = {}
        vis.data[WEBSOCKET_CONNECTIONS] = []
        vis.data[LIVE_PROXY_CONNECTIONS] = []
        vis.data[DOWNLOAD_TOKENS] = {}
        vis.data[PUBLIC_IMAGE_TOKENS] = {}

        # Create persistent directory for public images
        os.makedirs(PUBLIC_IMAGES_PATH, exist_ok=True)

        # Clean up expired public images on startup
        self._cleanup_expired_public_images()

        # Download tokens only live in memory, so any leftover download is orphaned
        shutil.rmtree(DOWNLOAD_PATH, ignore_errors=True)

        self._asyncio_ioloop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._asyncio_ioloop)
        if config.debug:
            self._asyncio_ioloop.set_debug(True)

        self._port = resolve_webserver_port(config.port)
        self._application = create_application(vis, config, self._store.cookie_secret)
        self._httpserver = None
        try:
            self._httpserver = self._application.listen(
                self._port,
                xheaders=True,
            )
        except OSError as error:
            if "Address already in use" in str(error):
                raise ComponentNotReady from error
            raise
        self._ioloop = tornado.ioloop.IOLoop.current()

        self._remove_session_revoked_listener: Callable[[], None] | None = None
        if self._auth:
            self._remove_session_revoked_listener = (
                self._auth.add_session_revoked_listener(self._close_revoked_sessions)
            )
            self._announce_first_run_setup()
        else:
            LOGGER.warning(
                "Login is DISABLED (webserver auth: false). Anyone who can reach this"
                " server has full Super Admin access."
            )

        # Schedule periodic cleanup of expired public images (every hour)
        self._cleanup_task: asyncio.Task | None = None

        # Named request-class executor pools (hls_live / media_api / config_api).
        self._request_pools = _create_request_pools()

        self._hang_watchdog = HangWatchdog(
            self._asyncio_ioloop,
            os.path.join(CONFIG_DIR, HANG_DUMP_DIR_NAME),
            hang_watchdog_seconds(),
        )

    def get_request_pool(self, name: str | None) -> ThreadPoolExecutor | None:
        """Return a named request-class executor pool, or None for the default."""
        if not name:
            return None
        return self._request_pools.get(name)

    def _close_revoked_sessions(self, session_ids: set[str]) -> None:
        """Close WebSocket connections belonging to revoked sessions.

        WebSockets authenticate once at connection time, so a revoked session
        keeps full access over an already open connection until it is closed.
        """
        for connection in list(self._vis.data[WEBSOCKET_CONNECTIONS]):
            if connection.session_id in session_ids:
                connection.revoke_session()

    def _cleanup_expired_public_images(self) -> None:
        """Clean up expired public images (files older than max expiry)."""
        try:
            timestamp_limit = utcnow().timestamp() - (
                self.public_url_expiry_hours * 3600
            )
            cleaned_count = 0

            # Scan all files in the public images directory
            if os.path.exists(PUBLIC_IMAGES_PATH):
                for filename in list_names(PUBLIC_IMAGES_PATH):
                    file_path = os.path.join(PUBLIC_IMAGES_PATH, filename)

                    # Only process files (not directories)
                    if not os.path.isfile(file_path):
                        continue

                    # Check file age
                    try:
                        file_mtime = os.path.getmtime(file_path)
                        # If file is older than max expiry, delete it
                        if file_mtime < timestamp_limit:
                            os.remove(file_path)
                            cleaned_count += 1
                            LOGGER.debug(f"Deleted expired public image: {file_path} ")
                    except OSError as e:
                        LOGGER.error(f"Failed to process file {file_path}: {e}")

            if cleaned_count > 0:
                LOGGER.info(
                    f"Cleaned up {cleaned_count} expired public image(s) on startup"
                )
        except Exception as e:  # pylint: disable=broad-except # noqa: BLE001
            LOGGER.error(f"Error during expired public images cleanup: {e}")

    async def _periodic_cleanup(self) -> None:
        """Run periodic cleanup of expired public images."""
        while True:
            try:
                await asyncio.sleep(3600)  # Run every hour
                await self._asyncio_ioloop.run_in_executor(
                    None, self._cleanup_expired_public_images
                )
            except asyncio.CancelledError:
                break
            except Exception as e:  # pylint: disable=broad-except # noqa: BLE001
                LOGGER.error(f"Error during public images cleanup: {e}")

    @property
    def port(self) -> int:
        """Return the port the webserver is listening on."""
        return self._port

    def _announce_first_run_setup(self) -> None:
        """Log the one-time setup code while no Super Admin exists yet."""
        assert self._auth is not None  # noqa: S101
        try:
            code = self._auth.ensure_setup_code()
        except OSError:
            LOGGER.exception("Could not create the first-run setup code")
            return
        if code is None:
            return
        LOGGER.warning(
            "First-run setup: no Super Admin exists yet. Open TNS on this computer "
            "to create one. From another device, use setup code %s (also saved in "
            "%s).",
            code,
            self._auth.setup_code_path(),
        )

    @property
    def auth(self) -> Auth | None:
        """Return auth."""
        return self._auth

    @property
    def rate_limiters(self) -> dict[str, RateLimiter]:
        """Return rate limiters keyed by bucket name."""
        return self._rate_limiters

    @property
    def application(self) -> tornado.web.Application:
        """Return application."""
        return self._application

    @property
    def download_tokens(self) -> dict[str, DownloadToken]:
        """Return download tokens."""
        return self._vis.data[DOWNLOAD_TOKENS]

    @property
    def public_image_tokens(self) -> dict[str, PublicImageToken]:
        """Return public image tokens."""
        return self._vis.data[PUBLIC_IMAGE_TOKENS]

    @property
    def public_base_url(self) -> str | None:
        """Return public base URL."""
        return self._config.public_base_url

    @property
    def public_url_expiry_hours(self) -> int:
        """Return public URL expiry hours."""
        return self._config.public_url_expiry_hours

    @property
    def public_url_max_downloads(self) -> int:
        """Return public URL max downloads."""
        return self._config.public_url_max_downloads

    @property
    def configured_subpath(self) -> str:
        """Return configured subpath."""
        return self._subpath

    def register_websocket_command(self, handler) -> None:
        """Register a websocket command."""
        if handler.command in self._vis.data[WEBSOCKET_COMMANDS]:
            LOGGER.error(f"Command {handler.command} has already been registered")
            return

        self._vis.data[WEBSOCKET_COMMANDS][handler.command] = (handler, handler.schema)

    def run(self) -> None:
        """Start ioloop."""
        # Reads the registry on Windows. The first request would wait for it
        mimetypes.init()
        # Start periodic cleanup task
        self._cleanup_task = self._asyncio_ioloop.create_task(self._periodic_cleanup())

        watchdog = getattr(self, "_hang_watchdog", None)
        if watchdog is not None:
            watchdog.start()
        self._ioloop.start()
        self._ioloop.close(all_fds=True)
        LOGGER.debug("IOLoop closed")

    def stop(self) -> None:
        """Stop ioloop."""
        LOGGER.debug("Stopping webserver")
        watchdog = getattr(self, "_hang_watchdog", None)
        if watchdog is not None:
            watchdog.stop()
        if self._remove_session_revoked_listener:
            self._remove_session_revoked_listener()
            self._remove_session_revoked_listener = None

        if self._httpserver:
            LOGGER.debug("Stopping HTTPServer")
            self._httpserver.stop()

        # Shut down the request-class pools without blocking on in-flight work
        # (preserve shutdown hygiene — no per-stage stalls waiting on pools).
        for pool in self._request_pools.values():
            pool.shutdown(wait=False, cancel_futures=True)

        shutdown_event = threading.Event()

        async def shutdown() -> None:
            # Cancel cleanup task
            if self._cleanup_task and not self._cleanup_task.done():
                self._cleanup_task.cancel()

            for connection in list(self._vis.data.get(WEBSOCKET_CONNECTIONS, [])):
                LOGGER.debug("Closing websocket connection, %s", connection)
                await connection.force_close()

            for connection in list(self._vis.data.get(LIVE_PROXY_CONNECTIONS, [])):
                LOGGER.debug("Closing live proxy connection, %s", connection)
                await connection.force_close()

            tasks = [
                t
                for t in asyncio.all_tasks(self._asyncio_ioloop)
                if t is not asyncio.current_task()
            ]
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            try:
                await asyncio.wait_for(
                    self._asyncio_ioloop.shutdown_default_executor(),
                    timeout=2.0,
                )
            except (TimeoutError, RuntimeError):
                LOGGER.debug("Timed out shutting down asyncio default executor")
            LOGGER.debug("Stopping IOloop")
            self._asyncio_ioloop.stop()
            self._ioloop.stop()
            LOGGER.debug("IOloop stopped")
            shutdown_event.set()

        self._ioloop.add_callback(shutdown)
        self.join()
        shutdown_event.wait()
        LOGGER.debug("Webserver stopped")
