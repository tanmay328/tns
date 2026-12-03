---
phase: 2
plan: 2
completed_at: 2026-12-03T10:59:00+05:30
duration_minutes: 15
---

# Summary: Native Authenticated `/live` WebSocket Proxy to `go2rtc`

## Results
- 3 tasks completed (`ae0271c5`, `18ecaefd`, `e294de0d`, `c334d48d` in `viseron/`)
- All 15 tests in `viseron/tests/components/webserver/test_live_proxy.py` passed (`54 passed` combined with `test_frontend_handler.py` and `test_config.py`), and Ruff lint + format checks passed cleanly inside `viseron/`

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Implement `LiveStreamProxyHandler` with pre-upgrade auth and bidirectional WS bridge | `ae0271c5` | ✅ |
| 2 | Mount `/live` route in Tornado `create_application` and wire clean connection teardown (`+ format fix e294de0d`) | `18ecaefd` / `e294de0d` | ✅ |
| 3 | Add async WebSocket proxy test suite with mock upstream `go2rtc` | `c334d48d` | ✅ |

## Deviations Applied
- [Rule 1 - Bug] Added `on_finish()` deregistration for non-upgraded requests (`status != 101`) so `400`/`401`/`404` rejections in `prepare()` do not leave entries in `vis.data["live_proxy_connections"]`, guarded post-connect `_closed` races in `open()`, and sanitized RFC 6455 reserved close codes (`1004`, `1005`, `1006`, `1015`) when relaying upstream closes in `_forward_upstream_to_client()`.
- [Rule 3 - Blocking] Applied 1-line `ruff format` adjustment to the `live_proxy_connections` shutdown loop in `viseron/tns/components/webserver/__init__.py` (`e294de0d`) so both `ruff check` and `ruff format --check` pass under `viseron/pyproject.toml`.

## Files Changed
- `viseron/tns/components/webserver/live_proxy_handler.py` — Added `LiveStreamProxyHandler` (`TNSRequestHandler`, `tornado.websocket.WebSocketHandler`) with pre-upgrade `prepare()` validation (`400` missing `src`, `404` unknown/unassigned camera after `super().prepare()`, `401` invalid/missing `?access_token=`, PAT, or `refresh_token` + `static_asset_key` cookies), upstream URL resolution via `TNS_GO2RTC_WS_URL` / `GO2RTC_API_PORT` with preserved query parameters, bidirectional text (`str`) and binary (`bytes`) WebSocket relay, `1011` close on unavailable upstream, and loop-safe `force_close()` / `on_close()` cleanup.
- `viseron/tns/components/webserver/__init__.py` — Imported `LIVE_PROXY_CONNECTIONS` and `LiveStreamProxyHandler`, mounted `(r"/live$", LiveStreamProxyHandler, {"vis": vis})` inside `create_application()` before `FrontendSPAHandler`, initialized `vis.data["live_proxy_connections"] = []` in `Webserver.__init__`, and awaited `connection.force_close()` in `Webserver.stop()`.
- `viseron/tests/components/webserver/test_live_proxy.py` — Added 15 unit and `AsyncHTTPTestCase` integration tests using an in-process mock Tornado upstream `/api/ws` server covering URL resolution, `400`/`404`/`401` rejections (both HTTP and WebSocket handshake), `?access_token=`, `Authorization: Bearer vpat_...`, and signed cookie auth acceptance, query parameter forwarding, bidirectional text + fMP4 binary frame relay, upstream close propagation, `1011` unavailable upstream handling, and same-loop/cross-loop `force_close()` teardown.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.live_proxy_handler import LiveStreamProxyHandler; print('OK')"`: ✅ Passed (`OK`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from unittest.mock import Mock; from tns.components.webserver import create_application; from tns.components.webserver.config import WebserverConfig; vis = Mock(data={}); app = create_application(vis, WebserverConfig(), 'secret'); print('OK', len(app.wildcard_router.rules))"`: ✅ Passed (`OK 5`)
- `Push-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns/components/webserver tests/components/webserver/test_live_proxy.py; Pop-Location`: ✅ Passed (`All checks passed!`)
- `Push-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check tns/components/webserver/__init__.py tns/components/webserver/live_proxy_handler.py tests/components/webserver/test_live_proxy.py; Pop-Location`: ✅ Passed (`3 files already formatted`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/webserver/test_frontend_handler.py viseron/tests/components/webserver/test_config.py -v`: ✅ Passed (`54 passed, 21 warnings in 7.75s` — 15 in `test_live_proxy.py`, 12 in `test_frontend_handler.py`, 27 in `test_config.py`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/webserver/websocket_api/test_commands.py -v`: ⚠️ Partial (`62 passed, 2 failed in 6.91s` — all 15 `test_live_proxy.py` tests passed and 47/49 `test_commands.py` tests passed; the 2 failures are pre-existing Windows path-separator issues in `test_commands.py`, see Deferred)

## Deferred
- `viseron/tests/components/webserver/websocket_api/test_commands.py` (`test_export_timespan_filename` and `TestRenderTimelapse.test_render_done`) assert `token.filename.endswith("/cam_a-...")` with a hardcoded forward slash, which fails on Windows (`...\downloads\cam_a-...`). Left untouched as out of Plan 2.2 scope.
- `viseron/tests/components/webserver/test_init.py`, `test_websocket_handler.py`, and `test_session_revocation.py` fail `TestAppBase.setUp()` on Windows unless `Storage` is mocked because `StorageRoot` checks `/segments` and `/snapshots` (out of Plan 2.2 scope).
