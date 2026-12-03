---
phase: 5
plan: 2
wave: 1
depends_on: []
files_modified:
  - viseron/tns/components/webserver/auth.py
  - viseron/tns/components/webserver/api/v1/auth.py
  - viseron/tns/components/webserver/api/v1/recordings.py
  - viseron/tns/components/webserver/api/v1/events.py
  - viseron/tns/components/webserver/api/v1/timelapse.py
  - viseron/tns/components/webserver/api/v1/hls.py
  - viseron/tns/components/webserver/api/v1/download.py
  - viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py
autonomous: true
gap_closure: false
must_haves:
  truths:
    - "Three roles map cleanly over existing Role enum: admin = Super Admin (full access), write = Live View + Playback (cameras, live, recordings, events, timelapse), read = Live View Only (cameras & live view only)"
    - "Role.READ (Live View Only) receives HTTP 403 on recordings, events, timelapse, HLS VOD, and download APIs while retaining access to /api/v1/cameras and live streams/snapshots"
    - "Public POST /api/v1/auth/access_request stores pending requests securely with bcrypt hashes, and Super Admin endpoints can list, approve, or reject requests"
  artifacts:
    - "viseron/tns/components/webserver/auth.py implements access request persistence using existing Storage & bcrypt"
    - "viseron/tns/components/webserver/api/v1/auth.py exposes /auth/access_request and /auth/access_requests endpoints"
    - "viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py passes under pytest"
  key_links:
    - "recordings.py, events.py, timelapse.py, hls.py, download.py enforce requires_role: [Role.ADMIN, Role.WRITE]"
---

# Plan 5.2: Backend 3-Tier Role Enforcement & Access Request APIs

## Objective
Enforce the 3 user roles (`Role.ADMIN` = **Super Admin**, `Role.WRITE` = **Live View + Playback**, `Role.READ` = **Live View Only**) on backend playback/VOD/export APIs using our existing `Role` & `assigned_cameras` auth engine, and add the additive `access_requests` persistence and API endpoints referenced from `viseron_old`.

## Context
Load these files for context:
- `.gsd/phases/5/RESEARCH.md`
- `viseron_old/viseron/server/viseron/components/webserver/auth.py` (lines 1014-1116)
- `viseron_old/viseron/server/viseron/components/webserver/api/v1/auth.py` (lines 160-200, 470-540)
- `viseron/tns/components/webserver/auth.py`
- `viseron/tns/components/webserver/api/v1/auth.py`
- `viseron/tns/components/webserver/api/v1/recordings.py`
- `viseron/tns/components/webserver/api/v1/events.py`
- `viseron/tns/components/webserver/api/v1/timelapse.py`
- `viseron/tns/components/webserver/api/v1/hls.py`
- `viseron/tns/components/webserver/api/v1/download.py`

## Tasks

<task type="auto">
  <name>Gate playback, events, timelapse, HLS VOD, and download APIs to ADMIN and WRITE</name>
  <files>
    viseron/tns/components/webserver/api/v1/recordings.py
    viseron/tns/components/webserver/api/v1/events.py
    viseron/tns/components/webserver/api/v1/timelapse.py
    viseron/tns/components/webserver/api/v1/hls.py
    viseron/tns/components/webserver/api/v1/download.py
  </files>
  <action>
    Update `requires_role` on routes in `recordings.py`, `events.py`, `timelapse.py`, `hls.py`, and `download.py` to `[Role.ADMIN, Role.WRITE]` so `Role.READ` (**Live View Only**) cannot query recordings, events, timelapse, HLS VOD, or file downloads (returning HTTP 403), while keeping `/api/v1/cameras`, `/api/v1/camera/*` live snapshots/MJPEG, and `/live` WebSocket open to `Role.READ` within `assigned_cameras`.
    AVOID: Modifying live stream routes or `/live` camera token validation so Live View Only users continue receiving live feeds smoothly.
  </action>
  <verify>c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.api.v1 import recordings, events, timelapse, hls, download; print('playback modules loaded')"</verify>
  <done>All playback/export API route handlers enforce `[Role.ADMIN, Role.WRITE]`.</done>
</task>

<task type="auto">
  <name>Port additive access_requests store and HTTP endpoints</name>
  <files>
    viseron/tns/components/webserver/auth.py
    viseron/tns/components/webserver/api/v1/auth.py
  </files>
  <action>
    1. In `viseron/tns/components/webserver/auth.py`, add `self._request_store = Storage(vis, "access_requests")` and `self._request_lock = Lock()` plus `get_access_requests`, `add_access_request`, `approve_access_request`, and `reject_access_request` (accepting `"admin"|"write"|"read"` plus friendly aliases `"liveview_playback"` -> `Role.WRITE`, `"liveview"` -> `Role.READ`, hashing passwords with existing `bcrypt`, and never granting `Role.ADMIN` via public request).
    2. In `viseron/tns/components/webserver/api/v1/auth.py`, add public `POST /auth/access_request` (rate-limited like login) and `[Role.ADMIN]` endpoints `GET /auth/access_requests`, `POST /auth/access_requests/<id>/approve`, and `POST /auth/access_requests/<id>/reject`.
    AVOID: Altering existing JWT signing, refresh token rotation, `validate_camera_token`, or existing `Role` enum values (`admin`, `write`, `read`).
  </action>
  <verify>c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.auth import Auth, Role; assert [r.value for r in Role] == ['admin', 'read', 'write']"</verify>
  <done>`Auth` exposes additive access-request lifecycle methods and Tornado routes cleanly.</done>
</task>

<task type="auto">
  <name>Add backend RBAC and access-request pytest suite and lint checks</name>
  <files>
    viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py
  </files>
  <action>
    Create `viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py` (with `mock_storage_for_webserver` fixture) testing:
    1. `Role.READ` (`Live View Only`) gets `403` on `/api/v1/recordings`, `/api/v1/events`, `/api/v1/timelapse` while retaining `200` on `/api/v1/cameras`.
    2. `Role.WRITE` (`Live View + Playback`) gets `200` on `/api/v1/recordings` and `/api/v1/events`, and `403` on `/api/v1/auth/users` and `/api/v1/components`.
    3. Public `POST /api/v1/auth/access_request` creates a pending request (never `admin`), `GET /api/v1/auth/access_requests` requires `Role.ADMIN`, and `approve`/`reject` transitions work and issue working login credentials.
    Run `pytest` on `test_auth_roles_and_requests.py` and existing `tests/components/webserver/test_auth.py` + `tests/components/webserver/api/v1/test_auth.py` + `ruff check`.
  </action>
  <verify>c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py viseron/tests/components/webserver/test_auth.py viseron/tests/components/webserver/api/v1/test_auth.py -v</verify>
  <done>All RBAC role enforcement and access-request tests pass alongside existing auth suites with zero regressions.</done>
</task>

## Must-Haves
- [ ] `Role.READ` blocked from playback/export APIs while keeping `/live` and `/cameras` accessible
- [ ] `access_requests` API endpoints and persistence operational without altering JWT/camera-token logic
- [ ] Backend RBAC/auth pytest suites and `ruff check` pass

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
