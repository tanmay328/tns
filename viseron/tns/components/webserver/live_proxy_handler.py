"""Authenticated WebSocket proxy handler for go2rtc live streams."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from http import HTTPStatus
from typing import TYPE_CHECKING, Final
from urllib.parse import parse_qsl, urlencode

import tornado.httpclient
import tornado.iostream
import tornado.websocket
from tornado.ioloop import IOLoop

from tns.components.go2rtc.const import GO2RTC_API_PORT
from tns.components.webserver.frontend_handler import page_address
from tns.components.webserver.request_handler import TNSRequestHandler
from tns.helpers.go2rtc_streams import strip_substream_suffix

if TYPE_CHECKING:
    from tns import TNS

LOGGER = logging.getLogger(__name__)

_CLIENT_WRITE_SECONDS = 10

LIVE_PROXY_CONNECTIONS: Final = "live_proxy_connections"
ENV_GO2RTC_WS_URL: Final = "TNS_GO2RTC_WS_URL"

_FORBIDDEN_CLOSE_CODES: Final = frozenset({1004, 1005, 1006, 1015})
_WS_CLOSE_CODE_MIN: Final = 1000
_WS_CLOSE_CODE_MAX: Final = 5000
_WS_INTERNAL_ERROR_CODE: Final = 1011


class LiveStreamProxyHandler(TNSRequestHandler, tornado.websocket.WebSocketHandler):
    """Tornado WebSocket proxy bridging /live to go2rtc /api/ws."""

    def initialize(  # type: ignore[override] # pylint: disable=arguments-differ
        self,
        vis: TNS,
        upstream_url: str | None = None,
    ) -> None:
        """Initialize the live stream WebSocket proxy handler."""
        super().initialize(vis)
        self._upstream_base_url = upstream_url
        self._connection_ioloop = IOLoop.current()
        self._upstream_ws: tornado.websocket.WebSocketClientConnection | None = None
        self._upstream_task: asyncio.Task[None] | None = None
        self._connected_event = asyncio.Event()
        self._closed = False

        vis.data.setdefault(LIVE_PROXY_CONNECTIONS, []).append(self)

    def check_origin(self, origin: str) -> bool:
        """Allow cross-origin WebSocket upgrades only in debug mode."""
        if self.settings.get("debug"):
            return True
        return super().check_origin(origin)

    def get_upstream_ws_url(self) -> str:
        """Resolve the upstream go2rtc WebSocket URL with preserved query params."""
        env_url = (os.getenv(ENV_GO2RTC_WS_URL) or "").strip()
        base = (
            self._upstream_base_url
            or env_url
            or f"ws://127.0.0.1:{GO2RTC_API_PORT}/api/ws"
        )
        query = urlencode(
            [
                (name, value.strip() if name == "src" else value)
                for name, value in parse_qsl(self.request.query, keep_blank_values=True)
            ]
        )
        if not query:
            return base
        if "?" in base:
            separator = "" if base.endswith(("?", "&")) else "&"
            return f"{base}{separator}{query}"
        return f"{base}?{query}"

    async def prepare(self) -> None:
        """Validate src query parameter and camera access before WebSocket upgrade."""
        await super().prepare()
        if self._finished:
            return

        # The address goes to go2rtc, which plays its first src: a second one, or
        # one in the body, would be checked instead of the camera that is played.
        sources = self.get_query_arguments("src")
        if len(sources) > 1:
            self.set_status(
                HTTPStatus.BAD_REQUEST,
                reason="Only one src query parameter is allowed",
            )
            self.finish()
            return

        src = sources[0] if sources else ""
        if not src:
            # Somebody opened the page of the same name in a browser
            if (
                self.request.method in ("GET", "HEAD")
                and self.request.headers.get("Upgrade", "").lower() != "websocket"
            ):
                self.set_header("Cache-Control", "no-store")
                self.redirect(
                    page_address("live", self.request.query, self.get_subpath())
                )
                return
            self.set_status(
                HTTPStatus.BAD_REQUEST,
                reason="Missing src query parameter",
            )
            self.finish()
            return

        if self._webserver.auth:
            camera = await self.run_in_executor(self._get_camera, src)
            target_identifier = src
            if not camera:
                base_id, is_sub = strip_substream_suffix(src)
                if is_sub:
                    target_identifier = base_id
                    camera = await self.run_in_executor(self._get_camera, base_id)
            if not camera:
                self.set_status(
                    HTTPStatus.NOT_FOUND,
                    reason=f"Camera {target_identifier} not found",
                )
                self.finish()
                return

            if not await self.run_in_executor(self.validate_camera_token, camera):
                self.set_status(
                    HTTPStatus.UNAUTHORIZED,
                    reason="Unauthorized",
                )
                self.finish()
                return

    def on_finish(self) -> None:
        """Deregister rejected requests that never upgraded to a WebSocket."""
        super().on_finish()
        if self.get_status() != HTTPStatus.SWITCHING_PROTOCOLS:
            self._deregister()

    async def open(  # pylint: disable=invalid-overridden-method
        self, *_args: str, **_kwargs: str
    ) -> None:
        """Connect to upstream go2rtc and launch the upstream-to-client relay."""
        upstream_url = self.get_upstream_ws_url()
        try:
            self._upstream_ws = await tornado.websocket.websocket_connect(upstream_url)
        except (
            OSError,
            TimeoutError,
            tornado.httpclient.HTTPClientError,
            tornado.websocket.WebSocketError,
        ) as err:
            if self._closed or isinstance(err, ConnectionAbortedError):
                LOGGER.debug(
                    "Aborted upstream go2rtc WebSocket handshake %s: %s",
                    upstream_url,
                    err,
                )
            else:
                LOGGER.warning(
                    "Failed to connect to upstream go2rtc WebSocket %s: %s",
                    upstream_url,
                    err,
                )
            self._closed = True
            self._connected_event.set()
            self._deregister()
            self.close(
                code=_WS_INTERNAL_ERROR_CODE,
                reason="Upstream go2rtc unavailable",
            )
            return

        if self._closed:
            self._connected_event.set()
            self._upstream_ws.close()
            self._upstream_ws = None
            self._deregister()
            return

        self._connected_event.set()
        self._upstream_task = asyncio.create_task(
            self._forward_upstream_to_client(),
            name="LiveProxyUpstreamReader",
        )

    async def _reaches_client(self, msg: str | bytes) -> bool:
        """Send a message, and return if the client takes it within a while.

        A tile has to start from the beginning when it is closed, so a short pause of
        the browser or the PC is no reason. The seconds are counted by looking again and
        again: a pause of TNS itself is one look, however long it takes.
        """
        # Not asyncio.wait_for: cancelling write_message makes Tornado log errors
        write_task = asyncio.ensure_future(
            self.write_message(msg, binary=isinstance(msg, bytes))
        )
        for _ in range(_CLIENT_WRITE_SECONDS):
            done, _pending = await asyncio.wait({write_task}, timeout=1.0)
            if done:
                await write_task
                return True
        # It fails once the connection is closed, and nobody waits for it any more
        write_task.add_done_callback(
            lambda task: None if task.cancelled() else task.exception()
        )
        return False

    async def _forward_upstream_to_client(self) -> None:
        """Relay text and binary frames from upstream go2rtc to the client."""
        upstream_ws = self._upstream_ws
        close_code: int | None = None
        close_reason: str | None = None
        try:
            while not self._closed and upstream_ws is not None:
                msg = await upstream_ws.read_message()
                if msg is None:
                    close_code = upstream_ws.close_code
                    close_reason = upstream_ws.close_reason
                    break
                try:
                    if not await self._reaches_client(msg):
                        LOGGER.warning(
                            "Live proxy client write timed out; closing slow connection"
                        )
                        self._closed = True
                        break
                except (
                    tornado.websocket.WebSocketClosedError,
                    tornado.iostream.StreamClosedError,
                ):
                    LOGGER.debug(
                        "Client WebSocket closed while forwarding upstream frame"
                    )
                    break
        except asyncio.CancelledError:
            # Expected when on_close cancels the relay; do not re-raise (avoids
            # noisy asyncio ERROR spam for intentional teardown).
            return
        except (
            tornado.websocket.WebSocketError,
            tornado.iostream.StreamClosedError,
            OSError,
        ) as err:
            LOGGER.debug("Upstream go2rtc WebSocket relay ended: %s", err)
        finally:
            if self._upstream_task is asyncio.current_task():
                self._upstream_task = None
            if upstream_ws is not None:
                upstream_ws.close()
            if self._upstream_ws is upstream_ws:
                self._upstream_ws = None
            was_closed = self._closed
            self._closed = True
            self._connected_event.set()
            self._deregister()
            if not was_closed:
                if (
                    close_code is not None
                    and _WS_CLOSE_CODE_MIN <= close_code < _WS_CLOSE_CODE_MAX
                    and close_code not in _FORBIDDEN_CLOSE_CODES
                ):
                    self.close(code=close_code, reason=close_reason)
                else:
                    self.close()

    async def on_message(  # pylint: disable=invalid-overridden-method
        self, message: str | bytes
    ) -> None:
        """Relay text and binary WebSocket messages from client to go2rtc."""
        await self._connected_event.wait()
        if self._closed or self._upstream_ws is None:
            return
        try:
            await self._upstream_ws.write_message(
                message, binary=isinstance(message, bytes)
            )
        except (
            tornado.websocket.WebSocketClosedError,
            tornado.iostream.StreamClosedError,
        ):
            LOGGER.debug("Upstream go2rtc WebSocket closed while forwarding message")

    def _deregister(self) -> None:
        """Remove this connection from the live proxy registry."""
        connections = self._vis.data.get(LIVE_PROXY_CONNECTIONS)
        if isinstance(connections, list) and self in connections:
            connections.remove(self)

    def on_close(self) -> None:
        """Clean up upstream relay task and socket when client closes."""
        self._closed = True
        self._connected_event.set()
        upstream_task = self._upstream_task
        self._upstream_task = None
        if upstream_task is not None and not upstream_task.done():
            upstream_task.cancel()
        if self._upstream_ws is not None:
            self._upstream_ws.close()
            self._upstream_ws = None
        self._deregister()

    async def _async_force_close(self) -> None:
        """Close client and upstream WebSockets on the connection owner IOLoop."""
        self._closed = True
        self._connected_event.set()
        upstream_task = self._upstream_task
        self._upstream_task = None
        if upstream_task is not None and not upstream_task.done():
            upstream_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await upstream_task
        if self._upstream_ws is not None:
            self._upstream_ws.close()
            self._upstream_ws = None
        self._deregister()
        self.close()

    async def force_close(self) -> None:
        """Close the proxy connection cleanly, safe across IOLoops."""
        current_loop = IOLoop.current(instance=False)
        if current_loop is not self._connection_ioloop:
            self._connection_ioloop.add_callback(self._async_force_close)
            return
        await self._async_force_close()
