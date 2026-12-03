# Phase 5 Research: `viseron_old` UI & Operational Reference Port

> **Phase:** 5 — Surveillance UX Reference Port (Grid UI, 3-Tier RBAC, Enhanced Logs & Health Monitoring)
> **Discovery Level:** 2 (Side-by-side comparison of `viseron_old/viseron/` vs `viseron/`)
> **Date:** 2026-12-04

## Core Constraint
Preserve our clean native TNS architecture in `viseron/` (`tns` backend, native Tornado on `:8888`, native `go2rtc` supervisor, native `PostgresManager`, `/api/v1/components`, and `TNS Surveillance` branding) while porting ONLY the requested UI & operational options from `viseron_old/viseron/`.

## Feature-by-Feature Gap Analysis (Already Provided vs To Port)

### 1. Grid Layout UI
- **Already provided in `viseron/frontend/`:**
  - `src/pages/Live.tsx`, `src/components/player/grid/PlayerGrid.tsx`, `GridLayoutSelectorDialog.tsx`, `CustomGridLayout.tsx`, `src/stores/GridLayoutStore.ts`, `src/types/GridLayoutTypes.ts`.
  - `src/pages/Cameras.tsx` already has the `Auto / 4 / 8 / 16 / 32 / 48 / 64` selector added after Phase 4.
- **Port from `viseron_old`:**
  - `SurveillanceGridMatrix.tsx` (`viseron_old/viseron/client/src/components/player/grid/SurveillanceGridMatrix.tsx`) providing paginated high-density **4 (2x2), 8 (4x2), 16 (4x4), 32 (8x4), 48 (8x6), 64 (8x8)** live stream matrix slots + empty slot add/configure trigger.
  - Wire `4`, `8`, `16`, `32`, `48`, `64` matrix presets cleanly into `Live.tsx` + `GridLayoutStore` / `GridLayoutTypes` + `GridLayoutSelectorDialog` while keeping our existing `LivePlayer` / `VideoRTC` (`/live?src=...`) and `MjpegPlayer` streaming pipeline intact.

### 2. User-Based Role Access (3 Types: `Super Admin`, `Live View + Playback`, `Live View Only`)
- **Already provided in `viseron/`:**
  - `viseron/tns/components/webserver/auth.py` already implements `Role.ADMIN ("admin")`, `Role.WRITE ("write")`, `Role.READ ("read")`, `assigned_cameras`, JWT + refresh cookies + PATs, `Users.tsx`, `AddUserDialog.tsx`, `UserDialog.tsx`, `Profile.tsx`, `Onboarding.tsx`, and `<RequireRole>` in `App.tsx` / `PrivateLayout.tsx`.
- **Gaps to close (ported from `viseron_old`):**
  - **Backend Playback Gate:** `recordings.py`, `events.py`, `timelapse.py`, `hls.py`, and `download.py` currently allow `Role.READ`. Update their route `requires_role` to `[Role.ADMIN, Role.WRITE]` so `Role.READ` (**Live View Only**) cannot query recordings, events, timelapse, or VOD/download APIs while retaining full live viewing (`/live`, `/api/v1/cameras`, `/api/v1/camera/*` snapshots & MJPEG).
  - **UI Role Labels & Guards:** Display friendly 3-tier labels (`admin` -> `"Super Admin"`, `write` -> `"Live View + Playback"`, `read` -> `"Live View Only"`) in `lib/api/auth.ts`, `Users.tsx`, `UserDialog.tsx`, `AddUserDialog.tsx`, `Profile.tsx`, `Drawer.tsx`, and `App.tsx` (wrapping `/recordings`, `/events`, `/timelapse` in `<RequireRole userRole={["admin", "write"]} />` and hiding Playback links/buttons for `read` users).
  - **Login Access Requests & Super Admin Approval:** Port additive `access_requests` storage/methods from `viseron_old/.../auth.py` (`get_access_requests`, `add_access_request`, `approve_access_request`, `reject_access_request`) + public `POST /api/v1/auth/access_request` & admin `GET/POST /api/v1/auth/access_requests*`, plus `RequestAccessDialog.tsx` on `Login.tsx` and `ApproveRequestDialog.tsx` + tabs in `Users.tsx`.

### 3. Logs (`Settings → Logs`)
- **Already provided in `viseron/`:**
  - `viseron/tns/components/webserver/api/v1/logger.py` (`/api/v1/logger/logs`) and `viseron/frontend/src/pages/settings/Logs.tsx` (virtualized log viewer, search, ANSI cleaning, copy, Play/Pause polling).
- **Port from `viseron_old`:**
  - Live Refresh switch (continuous non-overlapping polling toggle), `"Show all logs"` / `"Camera only"` switch, dynamic Camera friendly-name dropdown (populated from `useCamerasAll()`), Event Category filter (`detection`, `motion`, `lifecycle`, `status`, `recording`), and code/traceback hiding toggle in `Logs.tsx`.

### 4. Health Monitoring of Cameras & System
- **Already provided in `viseron/`:**
  - `CameraUptime.tsx`, `Entities.tsx`, `SystemEvents.tsx`, `/api/v1/system/dispatched_events`.
- **Port from `viseron_old` (adapted strictly to native TNS architecture):**
  - Backend `/api/v1/system/health` & `/api/v1/health` in `viseron/tns/components/webserver/api/v1/system.py` using `psutil` (CPU %, logical cores, RAM GB/%, storage tier disk usage via `storage.tiers[0].path` / `CONFIG_DIR`), active camera telemetry from `DomainRegistry` & `go2rtc` `/api/streams`, and native service heartbeats (**TNS Web Server** on active webserver port e.g. `8888`, **go2rtc** on `GO2RTC_API_PORT` `1984`, **PostgreSQL** on `get_pg_port()` or external DB URL host/port — NOT `viseron_old`'s Node Gateway `:9999`).
  - Frontend `src/lib/api/health.ts`, `src/pages/settings/Health.tsx`, `Settings` menu card in `src/pages/settings/index.tsx`, `/settings/health` route in `App.tsx`, and numeric offline camera counter badge in `Header.tsx`.
