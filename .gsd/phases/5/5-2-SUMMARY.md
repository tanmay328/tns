---
phase: 5
plan: 2
completed_at: 2026-12-03T20:42:30Z
---

# Summary: Plan 5.2 — Backend 3-Tier Role Enforcement & Access Request APIs

## Results
- 3/3 tasks completed
- All new RBAC and access-request tests, module import checks, and Ruff lint/format checks passed after the final edit
- Git commits inside `viseron/` intentionally skipped per parallel Wave 1 safety instructions

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Gate playback, events, timelapse, HLS VOD, and download APIs to ADMIN and WRITE | deferred (parallel Wave 1) | ✅ |
| 2 | Port additive access_requests store and HTTP endpoints | deferred (parallel Wave 1) | ✅ |
| 3 | Add backend RBAC and access-request pytest suite and lint checks | deferred (parallel Wave 1) | ✅ |

## Deviations Applied
None — executed as planned.

## Deferred / Environment Notes
- `viseron/tests/components/webserver/test_auth.py` (`74 passed, 1 failed`): `TestAuth.test_rotate_refresh_token_records_recent_rotation` fails intermittently/deterministically on Windows due to a 1-microsecond float difference between `time.time()` and `utcnow().timestamp()` (`1796330503.966779 + 10.0 <= 1796330513.966778`); identical behavior was observed in the pre-edit baseline run. Left untouched (outside Plan 5.2 `files_modified`).
- `viseron/tests/components/webserver/api/v1/test_auth.py` (pre-edit baseline): `TestAppBaseAuth` / `TestAppBaseNoAuth` fail during `setup_tns` on this host (`psql: error: connection to server at "localhost" (::1), port 5432 failed: fe_sendauth: no password supplied` -> `KeyError: 'storage'`) because `test_auth.py` does not include `mock_storage_for_webserver` unlike `test_components.py`, `test_live_proxy.py`, `test_init.py`, `test_frontend_handler.py`, and `test_auth_roles_and_requests.py`. Left untouched (outside Plan 5.2 `files_modified`).

## Files Changed
- `viseron/tns/components/webserver/api/v1/recordings.py` — Imported `Role` and enforced `"requires_role": [Role.ADMIN, Role.WRITE]` across all 6 GET/DELETE recording routes.
- `viseron/tns/components/webserver/api/v1/events.py` — Enforced `"requires_role": [Role.ADMIN, Role.WRITE]` across all 4 GET/POST event routes (`Role.READ` removed from `/events/amount` and `/events/dates_of_interest` and blocked from `/events/<camera>` and `/events/<camera>/amount`).
- `viseron/tns/components/webserver/api/v1/timelapse.py` — Imported `Role` and enforced `"requires_role": [Role.ADMIN, Role.WRITE]` across all 4 timelapse routes.
- `viseron/tns/components/webserver/api/v1/hls.py` — Imported `Role` and enforced `"requires_role": [Role.ADMIN, Role.WRITE]` across all 3 HLS VOD/timespan routes.
- `viseron/tns/components/webserver/api/v1/download.py` — Imported `Role` and enforced `"requires_role": [Role.ADMIN, Role.WRITE]` on `/download`.
- `viseron/tns/components/webserver/auth.py` — Preserved `Role` (`admin`, `read`, `write`), JWT/refresh cookies, PATs, and `bcrypt`/`Storage` engine; added `ROLE_ALIASES` + `parse_role` (`liveview_playback` -> `Role.WRITE`, `liveview` -> `Role.READ`), `self._request_store = Storage(vis, "access_requests")`, `self._request_lock = Lock()`, `get_access_requests`, `add_access_request` (bcrypt-hashed password, rejects `Role.ADMIN` via `InvalidRoleError`), `approve_access_request` (creates enabled `User` with optional role override and `assigned_cameras`), and `reject_access_request`.
- `viseron/tns/components/webserver/api/v1/auth.py` — Added public rate-limited (`"rate_limit": "login"`) `POST /auth/access_request` and `[Role.ADMIN]` endpoints `GET /auth/access_requests`, `POST /auth/access_requests/(?P<request_id>[A-Za-z0-9_-]+)/approve`, and `POST /auth/access_requests/(?P<request_id>[A-Za-z0-9_-]+)/reject`.
- `viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py` — Created unit + Tornado integration tests (with `mock_storage_for_webserver`) covering `parse_role` aliases, `Role.READ` `403` on playback/VOD/download vs `200` on `/cameras`, `/camera/<id>`, `/camera/<id>/snapshot`, and `camera_access_token` within `assigned_cameras`, `Role.WRITE` `200` on playback/VOD/download vs `403` on `/auth/users` and `/components`, public `access_request` validation/rate-limiting (`429`), non-admin `403` guards on `/auth/access_requests*`, and approve -> login & reject transitions.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.api.v1 import recordings, events, timelapse, hls, download; print('playback modules loaded')"` -> `playback modules loaded` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.auth import Auth, Role; assert [r.value for r in Role] == ['admin', 'read', 'write']"` -> exit 0
- `Push-Location viseron; C:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns/components/webserver/auth.py tns/components/webserver/api/v1/auth.py tns/components/webserver/api/v1/recordings.py tns/components/webserver/api/v1/events.py tns/components/webserver/api/v1/timelapse.py tns/components/webserver/api/v1/hls.py tns/components/webserver/api/v1/download.py tests/components/webserver/api/v1/test_auth_roles_and_requests.py` -> `All checks passed!` (exit 0)
- `Push-Location viseron; C:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check ...` (same 8 files) -> `8 files already formatted` (exit 0)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py viseron/tests/components/webserver/api/v1/test_components.py viseron/tests/components/webserver/test_live_proxy.py viseron/tests/components/webserver/test_init.py viseron/tests/components/webserver/test_rate_limit.py viseron/tests/components/webserver/test_frontend_handler.py -v` -> `64 passed, 69 warnings in 28.23s` (exit 0; 9/9 passed in `test_auth_roles_and_requests.py`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_auth.py -v` -> `74 passed, 1 failed` (pre-existing baseline float rounding failure in `test_rotate_refresh_token_records_recent_rotation`)
