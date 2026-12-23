---
phase: 5.11
title: User roles & login permissions
created: 2026-12-23
status: in-progress
---

# Part A — User roles & login permissions (Phase 5.11)

## Context

You want three login types, like CP Plus, iVMS and SmartPSS operator accounts:

| Role (existing key) | Label shown | Intent |
|---|---|---|
| `admin` | Super Admin | Everything, as today |
| `write` | Live View + Playback | Watch live, watch recordings, export evidence |
| `read` | Live View Only | Watch live and use the controls that live view needs |

**What exists today:**
- The three roles already exist, with these labels: `Role` enum and `ROLE_ALIASES` in `tns/components/webserver/auth.py`, `ROLE_LABELS` in `frontend/src/lib/api/auth.ts`.
- Per-user camera assignment already exists: `User.assigned_cameras`; the camera picker in `UserDialog.tsx`; filters in `request_handler.py` `_get_cameras`/`_get_camera` and websocket `_assigned_cameras`.
- The last-admin protection already exists.

So this is a **hardening and permissions** job, not a new login system.

**Gaps found in the code (the actual problems):**
1. **Live View + Playback can destroy evidence.** It can call `DELETE /recordings` (Delete All), `delete_recording`, `delete_continuous_recordings_camera` and `reset_people_counter_api`, and it can open folders on the server (`recording/directories/open-native`). All of these are `[ADMIN, WRITE]` in `api/v1/recordings.py` and `recording.py`.
2. **Live View Only can reach recordings through side doors:**
   - The websocket commands `subscribe_timespans`, `export_recording`, `export_timespan`, `export_snapshot` and `render_timelapse` (`websocket_api/commands.py`) have no role check.
   - The `/files` handlers (`static_file_handler.py`, `tiered_file_handler.py`, `file_key_handler.py`) check only camera assignment, not role.
   - `get_analytics_snapshots` (tripwire evidence) allows `READ`.
3. **Routes with no `requires_role` default to "any logged-in user".** Examples: `/cameras`, `/cameras/devices`, `/cameras/failed`, `GET /camera/<id>`, `/camera/<id>/snapshot`, `compreface/update_subjects`. These must be audited so they don't leak NVR host, RTSP URLs or credentials to non-admins.
4. **There is no live PTZ for operators.** PTZ exists only as admin ONVIF config (`api/v1/actions/onvif/ptz.py`, every method `[ADMIN]`), and there is no PTZ overlay in the live player.
5. **The UI checks `role === "admin" || role === "write"` by hand in about 15 components.** This drifts from the backend.

**Decisions (you, 2026-12-23):**
- Live View + Playback = watch plus export. No delete, no settings, no people-counter reset.
- Live View Only includes PTZ control, live event alerts and the live people-counter value. Live snapshot download is not included by default.
- Keep and harden per-camera assignment; an empty list means all cameras.
- Fixed three roles **plus per-user toggles**: the Super Admin can grant or revoke a few extras per user.

## A0 — Secure first run: how a fresh install gets its Super Admin (do first)

**Today (found in code):**
- Login is **off by default**. `webserver.auth` defaults to `None` (`components/webserver/config.py`, about line 118), the fresh-install `DEFAULT_CONFIG` (`tns/const.py`) has no `webserver:` block, and `load_config` treats the default file as empty.
- With login off, anyone who opens `:8888` on the LAN gets full Super Admin power, and the roles do nothing.
- This dev machine is the same: `%LOCALAPPDATA%\TNS\config\config.yaml` has no `webserver:` block, and the auth user store is empty.
- The Super Admin flow already exists but only runs when login is on:
  - `POST /onboarding` (`api/v1/onboarding.py`, `requires_auth: False`, rate-limited) calls `AuthManager.onboard_user` (`auth.py`, about line 415);
  - that call is locked so only the first user is created; it is always `Role.ADMIN` and touches the onboarding marker;
  - the frontend sends you to `/onboarding` when `onboarding_complete` is false (`ViseronContext.tsx`, `AuthContext.tsx`).

**Change (the iVMS / Hikvision "device activation" model): login is always on, and the first person to open TNS creates the Super Admin.**
1. **Login on by default.** The webserver resolves `auth` to `AuthConfig()` when the key is missing. Nothing has to be added to `config.yaml`, and old configs without the key get login too.
   - No UI switch to turn login off.
   - The only opt-out is an explicit `webserver: auth: false`, for lab or kiosk use; the Health page shows a warning while it is set.
2. **First launch → "Create Super Admin" screen.** This reuses `pages/Onboarding.tsx`: name, username, and a strong password entered twice (minimum length plus a strength meter; the rule lives in one helper shared by Onboarding, Add User and Change Password). Submitting logs you straight in as Super Admin. After that, `/onboarding` returns 403 forever (existing behaviour).
3. **Nobody on the LAN can grab the first admin.**
   - Onboarding is accepted only from the TNS machine itself (loopback). Electron and the tray open it locally.
   - A remote browser gets "Finish setup on the TNS computer, or enter the setup code".
   - The **setup code** is a random one-time code created at first start. It is shown in the tray and console and written to `tns.log` and `<CONFIG_DIR>/setup_code.txt`, and deleted once onboarding completes. This also covers headless Ubuntu servers.
4. **Existing installs that are upgraded:**
   - If users already exist, nothing changes; they log in as before.
   - If there are no users (like this machine), the next start shows the "Create Super Admin" screen. Cameras, recordings and settings are untouched; only the UI now needs a login.
5. **Forgot the Super Admin password (offline recovery, no cloud).** Run `python -m tns reset-admin` (later also a tray menu item) **on the TNS machine**. It sets a new password for a chosen admin or creates a recovery admin, and needs local OS access to `CONFIG_DIR`. It never runs over the network. Recordings and settings are untouched.
6. **The last Super Admin can't be deleted or demoted** (existing guard in `auth.py`). Keep it, and make sure Part A's overrides never remove admin rights.
7. **Clean up the stale `DEFAULT_CONFIG` template.**
   - It still shows `darknet` and placeholder `camera_1/camera_2`.
   - Make it a short comment-only file, because cameras are added from the UI. This fits "zero pre-populated cameras" and the `yolo` default.
   - Keep the "default file = empty config" check working.

**Files:**
- Backend: `components/webserver/config.py` and `__init__.py` (auth default), `api/v1/onboarding.py` (loopback-or-setup-code check), `auth.py` (setup code create, check and clear), new `tns/__main__.py` `reset-admin` subcommand, `tns/const.py` (template).
- Frontend: `pages/Onboarding.tsx` (setup-code field, strength rule), plus a shared password-rule helper.

**Tests:**
- a fresh config with no `webserver` key → auth enabled and `onboarding_complete` false;
- onboarding from a non-loopback address without a code → 403; with the right code → 200, and the code is deleted;
- a second onboarding → 403;
- explicit `auth: false` → login off;
- `reset-admin` on a synthetic auth store;
- an existing-users store is unaffected.

## Permission model

New module `tns/components/webserver/permissions.py`. It is the single source, mirrored in `frontend/src/lib/permissions.ts`.

| Permission | Super Admin | Live+Playback | Live Only | Toggle per user? |
|---|---|---|---|---|
| `live.view` (grid, fullscreen, digital zoom, SD/HD, layouts) | ✅ | ✅ | ✅ | no |
| `live.alerts` (event badges and alerts on tiles, via WS) | ✅ | ✅ | ✅ | no |
| `live.people_count` (IN/OUT value on the tile) | ✅ | ✅ | ✅ | no |
| `live.ptz` (move, zoom, go to preset) | ✅ | ✅ | ✅ | **yes** |
| `live.snapshot` (save a still from live) | ✅ | ✅ | ❌ | **yes** |
| `playback.view` (recordings, timeline, events history, timelapse, tripwire snapshots) | ✅ | ✅ | ❌ | no (it is the role) |
| `playback.export` (download/export clips, timespans, timelapse render) | ✅ | ✅ | ❌ | **yes** (needs `playback.view`) |
| Everything else: delete, people-counter reset, manual record, cameras/NVR/ONVIF/tuning, recording settings, users, health, logs, config, components, entities, storage cleanup | ✅ | ❌ | ❌ | no |

Notes:
- Every logged-in role keeps: own profile and password, timezone and date preferences, logout, and the access-request flow.
- **Manual record** and **open server folder** become Super Admin only, because they change storage on the server.
- `effective_permissions(user)` = role defaults + grants − revokes. Only the toggleable set can be changed, and `playback.export` needs `playback.view`. Auth disabled (`!auth.enabled`) keeps today's behaviour: all permissions.
- Storage: a new optional `User.permission_overrides = {"grant": [...], "revoke": [...]}` in the existing auth storage (`auth.py` load/save, next to `assigned_cameras`). A missing value means role defaults, so existing users keep working with no migration.
- `User.as_dict()` adds `permissions: [...]` (the effective list), so the frontend never recomputes the rules.

## Backend changes

1. **Route enforcement** (`api/handlers.py`, about line 343):
   - Add an optional `requires_permission: list[str]` to the `Route` TypedDict, checked next to `requires_role`.
   - Convert every mixed `[ADMIN, WRITE(, READ)]` route to a permission. Leave pure `[ADMIN]` routes as they are.
   - Fixes:
     - Delete All, delete recording, delete continuous, people-counter reset, manual recording and open-native-folder → admin only.
     - Downloads (`/download`, `download_continuous_recording`) → `playback.export`.
     - `get_analytics_snapshots` → `playback.view`; `get_people_counter` → `live.people_count`.
     - Events, HLS, timelapse and recordings GETs → `playback.view`.
2. **Audit the routes that have no role:**
   - Each route gets an explicit role or permission, or goes on a short public allowlist (login, logout, onboarding/create, public image, token refresh, auth request).
   - Strip host, port, RTSP URLs and credentials from non-admin responses of `/cameras`, `/cameras/devices`, `/cameras/failed` and `/camera/<id>`; non-admins get only the identifier, name, status, capabilities and their stream names.
   - `compreface/update_subjects` → admin.
3. **Websocket commands** (`websocket_api/commands.py`):
   - Add a `require_permission(...)` decorator alongside `require_admin`.
   - `subscribe_timespans` → `playback.view`; `export_recording`, `export_timespan` and `render_timelapse` → `playback.export`; `export_snapshot` → `live.snapshot`.
   - Live event and state subscriptions keep their camera-assignment filter.
4. **File and stream handlers:** recording, clip and evidence paths under `/files` need `playback.view` plus camera assignment.
   - Use the existing `validate_camera_token` path in `request_handler.py`, and extend it with a permission argument.
   - Live paths (`live_proxy_handler.py`, the MJPEG `stream_handler.py`) need `live.view` plus assignment.
5. **Operator PTZ:**
   - New `api/v1/ptz.py` with `GET /ptz/<cam>/presets`, `POST /ptz/<cam>/move|stop|zoom|goto_preset`, guarded by `live.ptz` plus assignment.
   - It reuses the ONVIF PTZ service that `actions/onvif/ptz.py` already resolves; preset create, delete and config stay admin-only there.
   - Capability-gated: it returns 404/unsupported for cameras without PTZ, and one camera failing never affects others.
6. **Role or permission change takes effect immediately:**
   - REST already looks the user up on every request.
   - Websocket commands re-check on each call.
   - On a role, toggle or camera change, revoke that user's refresh tokens so open sessions re-login with the new rights.
   - Log the change at INFO; the full audit trail comes in roadmap Step 3.
7. **Guard test so this never regresses:** a test walks every registered route and fails if one has neither `requires_role` nor `requires_permission` and is not on the public allowlist. Future endpoints can't silently open up.

## Frontend changes

1. **`usePermissions()` hook** (reads `user.permissions`; `!auth.enabled` → all).
   - Replace the hand-written role checks in: `CameraCard`, `FailedCameraCard`, `CameraNameOverlay`, `EditCredentialsDialog`, `RemoveCameraButton`, `EventTable`, `TimelineTable`, `Drawer`, `Header`, `Footer`, `CustomControls`, `PlayerMenu`, `RecordingCard*`, `ContinuousRecordingCard` and `RecordingHeader`.
   - Delete buttons follow admin only; download/export buttons follow `playback.export`.
2. **Routes (`App.tsx`):**
   - Replace `RequireRole` with `RequirePermission`: `/recordings`, `/timelapse` and `/events` need `playback.view`.
   - `/entities` moves under admin; `/live` and `/profile` stay open to every role.
   - A non-admin landing on `/` (the Cameras page) is redirected to `/live`.
3. **Live player:**
   - New PTZ overlay on the tile and fullscreen: arrows, zoom +/−, preset dropdown. It is shown only when the camera reports PTZ and the user has `live.ptz`.
   - The snapshot button follows `live.snapshot`; alerts and people-count badges are shown to all roles.
4. **Users page:**
   - The role picker stays.
   - New "Extra permissions" section with three switches: PTZ, Live snapshot, Export. Each shows the role default and whether it is overridden, and "Export" is disabled for Live View Only.
   - The camera assignment picker stays.
   - The Add User and Approve Request dialogs get the same section.
5. **Access request dialog:** unchanged; it still asks for a role.

## Rules check

- **No hardcoding:** roles and permissions are product-defined. Camera assignment and PTZ are driven by config and capabilities.
- **0/1/N cameras:** works with zero cameras and with assigned subsets; hot add and remove are covered because an empty assignment means all cameras.
- **Fault isolation:** an operator PTZ failure on one camera stays on that camera.
- **Component isolation:** optional components (compreface, etc.) get explicit admin gates and nothing else changes.
- **Clean install:** onboarding still creates the Super Admin, and existing users load unchanged.

## Verification

- **Backend:** run `cd viseron; ..\.venv\Scripts\pytest.exe tests\components\webserver -q`. New tests:
  - a role × permission matrix over the key REST routes, including the 403s for delete, reset and export;
  - the every-route-is-guarded test;
  - websocket export and timespan denials for Live Only;
  - `/files` recording denial for Live Only, and assignment denial for other cameras;
  - override grant and revoke round-trips plus a legacy-user load;
  - credential stripping in non-admin camera responses;
  - operator PTZ allowed and denied, and unsupported-camera handling with a mocked ONVIF service.
- **Frontend:** `cd viseron\frontend; npx vitest run`, plus `tsc` and `eslint`. Tests cover the `usePermissions` cases, buttons hidden per role, route redirects and the Users-page toggles. Rebuild `dist/`.
- **First run end to end:** test against a throwaway `CONFIG_DIR` (never your real one). Start TNS → the browser on the same PC shows "Create Super Admin" → create it → you are logged in. A second device on the LAN sees the setup-code prompt before onboarding and the login page after it. `reset-admin` restores access.
- **End to end:** start TNS (only when you say so). After **this machine's own first-run Super Admin creation** (its auth store is empty today), create one user of each role and log in as each.
  - **Live Only:** sees the live grid, alerts, counts and PTZ (where supported); no Recordings/Events/Settings menus; direct API calls to export or delete return 403.
  - **Live+Playback:** plays back and exports; no delete buttons; Delete All returns 403.
  - **Toggles:** revoke PTZ or Export and confirm the change applies after re-login.
- **Docs:** add a top entry to both `.gsd/WINDOWS_GUIDE.md` §7 and `.gsd/LINUX_GUIDE.md` §8, run `npm run changelog:rotate`, and add a DEBUG.md entry for the permission leaks. Update `.gsd/STATE.md`.

---
