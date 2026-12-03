---
phase: 2
plan: 2
wave: 2
depends_on:
  - 2.1
  - 2.3
files_modified:
  - viseron/tns/components/webserver/live_proxy_handler.py
  - viseron/tns/components/webserver/__init__.py
  - viseron/tests/components/webserver/test_live_proxy.py
gap_closure: false
autonomous: true
must_haves:
  truths:
    - "Unauthenticated or unauthorized clients requesting /live?src=<camera> are rejected in prepare() before WebSocket upgrade (400 missing src, 404 unknown/unassigned camera, 401 invalid/missing token)"
    - "Authorized clients (?access_token=, Authorization: Bearer vpat_..., or refresh_token + static_asset_key cookies) upgrade /live and relay text and binary frames bidirectionally to go2rtc ws://127.0.0.1:<port>/api/ws?<query>"
    - "Upstream go2rtc unavailability closes the client cleanly (1011) and disconnects/shutdown cancel proxy tasks and close upstream sockets without leaks"
  artifacts:
    - "viseron/tns/components/webserver/live_proxy_handler.py exists with LiveStreamProxyHandler"
    - "viseron/tns/components/webserver/__init__.py mounts r'/live$' -> LiveStreamProxyHandler"
    - "viseron/tests/components/webserver/test_live_proxy.py passes under pytest"
  key_links:
    - "LiveStreamProxyHandler inherits TNSRequestHandler and reuses _get_camera() and validate_camera_token()"
    - "LiveStreamProxyHandler resolves upstream go2rtc port via GO2RTC_API_PORT from tns.components.go2rtc.const (or TNS_GO2RTC_WS_URL)"
    - "create_application() mounts r'/live$' before default_handler_class FrontendSPAHandler"
---

# Plan 2.2: Native Authenticated `/live` WebSocket Proxy to `go2rtc`

## Objective
Replace Nginx's `location /live` (`auth_request` + `proxy_pass http://go2rtc/api/ws`) with a native `LiveStreamProxyHandler` inside Tornado (`viseron/tns/components/webserver/live_proxy_handler.py`) that enforces TNS's camera access validation (`?access_token=`, PAT, and session cookies) before WebSocket upgrade and relays WebRTC/MSE text and fMP4 binary frames bidirectionally to `go2rtc`.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/DECISIONS.md` (`DECISION-002`)
- `.gsd/phases/2/RESEARCH.md`
- `viseron/tns/components/webserver/__init__.py` (updated in Plan 2.1)
- `viseron/tns/components/webserver/request_handler.py`
- `viseron/tns/components/webserver/websocket_api/__init__.py`
- `viseron/tns/components/go2rtc/const.py` (updated in Plan 2.3)
- `viseron/rootfs/usr/local/nginx/conf/nginx.conf` (lines 89-95)
- `viseron/frontend/src/components/player/liveplayer/video-rtc.js` (lines 149-160, 337-382)
- `viseron/tests/components/webserver/common.py`

## Tasks

<task type="auto">
  <name>Implement LiveStreamProxyHandler with pre-upgrade auth and bidirectional text/binary WebSocket bridge</name>
  <files>
    viseron/tns/components/webserver/live_proxy_handler.py
  </files>
  <action>
    Create `viseron/tns/components/webserver/live_proxy_handler.py`:
    1. Define `class LiveStreamProxyHandler(TNSRequestHandler, tornado.websocket.WebSocketHandler):`
       - In `initialize(self, vis: TNS, upstream_url: str | None = None) -> None`: call `super().initialize(vis)`, store `self._upstream_base_url = upstream_url`, capture `self._connection_ioloop = IOLoop.current()`, register `self` via `vis.data.setdefault("live_proxy_connections", []).append(self)`, and initialize `_upstream_ws: WebSocketClientConnection | None = None`, `_upstream_task: asyncio.Task[None] | None = None`, `_connected_event = asyncio.Event()`, and `_closed = False`.
       - Implement `check_origin(self, origin: str) -> bool`: allow when `self.settings.get("debug")` is True, else `super().check_origin(origin)` (matching `WebSocketHandler`).
       - Implement `get_upstream_ws_url(self) -> str`: resolve base from `self._upstream_base_url or os.getenv("TNS_GO2RTC_WS_URL") or f"ws://127.0.0.1:{GO2RTC_API_PORT}/api/ws"` (importing `GO2RTC_API_PORT` from `tns.components.go2rtc.const`), and append `self.request.query` (joining with `?` or `&`) so `?src=<camera>` reaches `go2rtc` intact.
    2. Implement `async def prepare(self) -> None`:
       - Call `await super().prepare()` FIRST so `self.current_user` is populated from cookies before camera authorization lookup.
       - Extract `src = self.get_argument("src", None, strip=True)`. If missing/empty: `self.set_status(HTTPStatus.BAD_REQUEST, reason="Missing src query parameter")`, `self.finish()`, `return`.
       - When `self._webserver.auth` is enabled:
         - Lookup `camera = await self.run_in_executor(self._get_camera, src)`; if `not camera`, set `HTTPStatus.NOT_FOUND`, `self.finish()`, `return`.
         - Validate `await self.run_in_executor(self.validate_camera_token, camera)`; if `False`, set `HTTPStatus.UNAUTHORIZED`, `self.finish()`, `return`.
    3. Implement async bidirectional relay:
       - In `async def open(self, *_args: str, **_kwargs: str) -> None`: connect with `await tornado.websocket.websocket_connect(self.get_upstream_ws_url())`. On `(OSError, TimeoutError, tornado.httpclient.HTTPClientError, tornado.websocket.WebSocketError)`, log warning, mark `_closed = True`, set `_connected_event`, and `self.close(code=1011, reason="Upstream go2rtc unavailable")`. Otherwise set `_connected_event` and launch `asyncio.create_task(self._forward_upstream_to_client())`.
       - In `async def _forward_upstream_to_client(self) -> None`: read `msg = await self._upstream_ws.read_message()`; on `None` break; forward via `await self.write_message(msg, binary=isinstance(msg, bytes))` catching `WebSocketClosedError`/`StreamClosedError`. In `finally`, close client socket if not already `_closed` and close `_upstream_ws`.
       - In `async def on_message(self, message: str | bytes) -> None`: `await self._connected_event.wait()`, return if `_closed` or `_upstream_ws is None`, and forward via `await self._upstream_ws.write_message(message, binary=isinstance(message, bytes))` (catching close errors).
       - Implement `_deregister(self) -> None`, `on_close(self) -> None`, and `async def force_close(self) -> None` to set `_closed = True`, set `_connected_event`, cancel `_upstream_task`, close `_upstream_ws`, and deregister from `vis.data["live_proxy_connections"]`. If `force_close()` is invoked from a different IOLoop than `self._connection_ioloop`, schedule `_async_force_close` via `self._connection_ioloop.add_callback(...)` instead of awaiting across loops.

    AVOID: Calling `self._get_camera(src)` before `await super().prepare()`, because `self.current_user` would still be `None` and bypass cookie-user `assigned_cameras` checks.
    AVOID: Forwarding all frames as text (`binary=False`), because `go2rtc` MSE streams transmit binary `ArrayBuffer` fMP4 segments alongside JSON control messages.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.live_proxy_handler import LiveStreamProxyHandler; print('OK')"</verify>
  <done>`LiveStreamProxyHandler` imports cleanly and implements pre-upgrade auth validation and bidirectional text+binary proxying.</done>
</task>

<task type="auto">
  <name>Mount /live route in Tornado create_application and wire clean connection teardown</name>
  <files>
    viseron/tns/components/webserver/__init__.py
  </files>
  <action>
    Update `viseron/tns/components/webserver/__init__.py`:
    1. Import `LiveStreamProxyHandler` from `.live_proxy_handler`.
    2. Mount `(r"/live$", LiveStreamProxyHandler, {"vis": vis})` inside `create_application()` handler list (alongside `r"/websocket$"` so it matches strictly before `default_handler_class=FrontendSPAHandler`).
    3. Initialize `vis.data["live_proxy_connections"] = []` in `Webserver.__init__`, and inside `Webserver.stop()`'s async `shutdown()` close all active `vis.data.get("live_proxy_connections", [])` connections via `await connection.force_close()` alongside `WEBSOCKET_CONNECTIONS` without altering `WEBSOCKET_CONNECTIONS` semantics.

    AVOID: Adding `LiveStreamProxyHandler` instances to `WEBSOCKET_CONNECTIONS` directly unless they implement `.session_id` and `.revoke_session()`, because `Webserver._close_revoked_sessions()` iterates `WEBSOCKET_CONNECTIONS` expecting those attributes.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from unittest.mock import Mock; from tns.components.webserver import create_application; from tns.components.webserver.config import WebserverConfig; vis = Mock(data={}); app = create_application(vis, WebserverConfig(), 'secret'); print('OK', len(app.wildcard_router.rules))" </verify>
  <done>`create_application()` mounts `/live$` to `LiveStreamProxyHandler` and `Webserver.stop()` tears down active proxy connections cleanly.</done>
</task>

<task type="auto">
  <name>Add async WebSocket proxy test suite with mock upstream go2rtc server</name>
  <files>
    viseron/tests/components/webserver/test_live_proxy.py
  </files>
  <action>
    Create `viseron/tests/components/webserver/test_live_proxy.py` using `TestAppBaseNoAuth` and `TestAppBaseAuth` from `tests.components.webserver.common` plus an in-process Tornado mock upstream `WebSocketHandler` bound via `tornado.testing.bind_unused_port()`:
    - Add a module-level `autouse` fixture patching `tns.components.storage.config._check_path_exists`, `tns.components.storage.setup` (populating `vis.data[STORAGE_COMPONENT] = MagicMock(spec=Storage)` and returning `True`), and `tns.TNS.start_event_writer` so `TestAppBaseNoAuth`/`TestAppBaseAuth` boot cleanly without a live PostgreSQL server or `/segments` directory.
    1. Auth rejection tests (with auth enabled and `MockCamera(self.vis, identifier="cam1", access_tokens=["good_tok"])`):
       - `/live` without `src` returns HTTP `400`.
       - `/live?src=unknown` returns HTTP `404`.
       - `/live?src=cam1` without credentials or with invalid `?access_token=bad` or non-assigned user PAT returns HTTP `401`.
    2. Auth acceptance & query forwarding tests:
       - `?src=cam1&access_token=good_tok` connects successfully and mock upstream receives `src=cam1`.
       - `Authorization: Bearer vpat_...` (admin PAT) connects successfully.
       - Browser session cookies (`refresh_token` + `static_asset_key` signed cookies) connect successfully.
    3. Bidirectional text + binary relay & teardown tests:
       - Client sends JSON text (`'{"type":"mse","value":"avc1"}'`) and binary bytes (`b"\x00\x01fmp4"`); upstream echoes/pushes both text and binary frames back and client receives exact types (`str` and `bytes`) and payloads.
       - Closing upstream closes client WebSocket cleanly; unavailable upstream port closes client with `1011` without crashing server.
    Run `pytest viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/webserver/websocket_api/test_commands.py -v` and `ruff check --config viseron/pyproject.toml viseron/tns/components/webserver viseron/tests/components/webserver/test_live_proxy.py`.
  </action>
  <verify>pytest viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/webserver/websocket_api/test_commands.py -v && ruff check --config viseron/pyproject.toml viseron/tns/components/webserver viseron/tests/components/webserver/test_live_proxy.py</verify>
  <done>All `/live` WebSocket proxy auth, text/binary relay, and teardown tests pass alongside WebSocket command tests and pass Ruff lint.</done>
</task>

## Must-Haves
- [ ] `/live$` validates `src`, camera ownership/existence, and `?access_token=` / PAT / session cookies before WebSocket handshake upgrade
- [ ] Text (WebRTC/MSE JSON) and binary (fMP4) frames relay cleanly in both directions to `go2rtc` `/api/ws` with query parameters preserved
- [ ] Disconnections and unavailable upstream `go2rtc` close cleanly with zero dangling tasks
- [ ] All tests in `test_live_proxy.py` pass and pass Ruff lint

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] All Phase 2 requirements (`REQ-05`–`REQ-08`) covered and ready for Phase 2 execution
