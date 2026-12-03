---
phase: 2
plan: 2
completed_at: 2026-12-03T11:02:00+05:30
---

# Summary: Native Authenticated `/live` WebSocket Proxy to `go2rtc`

## Results
- 3 tasks completed
- All verifications passed (including combined Phase 1 + Phase 2 suite: `86 passed`, and `ruff check` passed)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Implement `LiveStreamProxyHandler` with pre-upgrade auth and bidirectional WS bridge | `ae0271c5` | ✅ |
| 2 | Mount `/live` route in Tornado `create_application` and wire clean teardown | `18ecaefd` | ✅ |
| 3 | Add async WebSocket proxy test suite with mock upstream `go2rtc` | `c334d48d` | ✅ |

## Deviations Applied
- `e294de0d` & final formatting commit on `tns/components/webserver/__init__.py` to match Ruff line length formatting.

## Files Changed
- `viseron/tns/components/webserver/live_proxy_handler.py` — Created `LiveStreamProxyHandler` with `prepare()` auth check (`?access_token=`, PAT, session cookies) and bidirectional text/binary relay to `go2rtc`.
- `viseron/tns/components/webserver/__init__.py` — Mounted `/live$` before `FrontendSPAHandler` and added `live_proxy_connections` teardown in `Webserver.stop()`.
- `viseron/tests/components/webserver/test_live_proxy.py` — Added full auth rejection, credential acceptance, text/binary relay, and disconnect/unavailable-upstream tests.

## Verification
- `pytest viseron/tests/test_cross_platform_native.py viseron/tests/components/webserver/test_frontend_handler.py viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/go2rtc/test_native_go2rtc.py viseron/tests/components/storage/test_postgres_manager.py viseron/tests/components/storage/test_storage_subprocess.py -v`: ✅ `86 passed`
- `ruff check` on Phase 2 components & tests: ✅ `All checks passed!`
