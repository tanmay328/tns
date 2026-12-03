---
phase: 5
plan: 5
completed_at: 2026-12-04T02:45:40+05:30
duration_minutes: 19
---

# Summary: Plan 5.5 — Native System & Camera Health Monitoring + Numeric Offline Header Badge

## Results
- 3 tasks completed (`Task 1` & `Task 2` committed inside `viseron/`, `Task 3` full verification & production `dist` build passed)
- All Phase 5 backend (`pytest`, `ruff check`) and frontend (`tsc`, `eslint`, full `vitest` suite, `vite build`) verifications passed

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Add native `/api/v1/system/health` and `/api/v1/health` endpoints with tests | `c7936d13` | ✅ |
| 2 | Build `Health.tsx` dashboard, Settings card, `/settings/health` route, and `Header.tsx` numeric offline badge | `5605cf37` | ✅ |
| 3 | Run full Phase 5 verification and rebuild `viseron/frontend/dist` (`+ fix 89eb9ad8`) | — (`dist` gitignored) | ✅ |

## Deviations Applied
- `[Rule 3 - Blocking]` Added `_ENDPOINT_ALIASES = {"health": "system"}` in `viseron/tns/components/webserver/api/__init__.py` (`get_handler`) so `APIRouter` resolves `/api/v1/health` to `SystemAPIHandler` (which enforces `requires_role: [Role.ADMIN]` on both `/system/health` and `/health`), since `get_handler` previously required a standalone `health.py` file.
- `[Rule 1 - Bug]` Updated `viseron/frontend/tests/pages/timelapse/Timelapse.test.tsx` (`drawer shows/hides the timelapse link`, committed in `89eb9ad8`) to supply an `admin` `user` to `renderWithContext`. Wave 2 (`f9ccd2f0`) added the `canPlayback` role guard to `Drawer.tsx`, while `renderWithContext` defaults `user` to `null` when omitted, causing that existing drawer test to fail during the full `npx vitest run` suite.
- `[Rule 2 - Missing Critical]` Used a `2000` ms `refetchInterval` (instead of `viseron_old`'s `0.5` ms continuous loop) in `useSystemHealth` (`viseron/frontend/src/lib/api/health.ts`) and explicitly skipped HTTP polling of `go2rtc` when the `go2rtc` component is not loaded (`status: "not_configured"`), preventing API flooding and false camera/overall health degradation when `go2rtc` is intentionally unconfigured.

## Files Changed
- `viseron/tns/components/webserver/api/__init__.py` — Added `"health": "system"` endpoint alias in `get_handler`.
- `viseron/tns/components/webserver/api/v1/system.py` — Preserved `/system/dispatched_events` and added admin-only `/system/health` and `/health` returning host CPU/RAM/uptime (`psutil`), active storage tier disk usage (`storage.tiers[0].path` / `storage.config.recorder.tiers[0].path` -> `CONFIG_DIR` -> `os.path.abspath(os.sep)`), native TNS service heartbeats (`TNS Web Server` on `webserver._port`, `go2rtc Streamer` on `GO2RTC_API_PORT` or `not_configured`, `PostgreSQL` on `get_pg_port()` / parsed `POSTGRES_DATABASE_URL`), and per-camera connection/FPS/resolution/codec telemetry from `DomainRegistry` + optional `go2rtc` `/api/streams`.
- `viseron/tests/components/webserver/api/v1/test_system.py` — Added `mock_storage_for_webserver` autouse fixture and tests covering `/api/v1/system/health` & `/api/v1/health` schema, `401`/`403` RBAC (`Role.READ`/`Role.WRITE` rejected, `Role.ADMIN` allowed), native port resolution, storage tier + `POSTGRES_DATABASE_URL` offline probe, and camera/`go2rtc` telemetry.
- `viseron/frontend/src/lib/api/health.ts` — Added TypeScript interfaces and `useSystemHealth()` React Query hook querying `system/health`.
- `viseron/frontend/src/pages/settings/Health.tsx` — Built System & Camera Health dashboard with CPU/RAM/Storage progress meters, Host & TNS Surveillance uptimes, native Service heartbeat cards (`TNS Web Server`, `go2rtc Streamer`, `PostgreSQL`), Camera health table (Status, Producers, Consumers, FPS, Source, Codec, Resolution), Live Refresh switch, and Refresh/Retry controls.
- `viseron/frontend/src/pages/settings/index.tsx` — Added `System & Camera Health` menu item linking to `/settings/health` while preserving `Components` (`/components`) and all existing items.
- `viseron/frontend/src/App.tsx` — Added lazy `Health` route at `/settings/health` inside `<RequireRole userRole={["admin"]} />` while preserving `/components` and Wave 2 playback guards.
- `viseron/frontend/src/components/header/Header.tsx` — Added compact system status pill (`LIVE` / `SYNCING`) and numeric offline camera counter badge (`{offlineCount} / {totalCameras} Offline`) when failed/disconnected cameras > 0 (linking to `/settings/health` for admins or `/` otherwise), preserving `TnsLogo` and TNS Surveillance branding.
- `viseron/frontend/tests/pages/Health.test.tsx` — Added 5 Vitest tests covering `Health` metrics/services/camera rows/Live Refresh/retry, `Settings` card links, and `Header` offline camera counter role routing.
- `viseron/frontend/tests/pages/timelapse/Timelapse.test.tsx` — Passed `admin` user context for `AppDrawer` timelapse link visibility assertions (`89eb9ad8`).
- `viseron/frontend/dist/` — Rebuilt production frontend bundle (`dist/index.html` 2,759 bytes, gitignored).

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/api/v1/test_system.py -v`: ✅ 6 passed in 2.56s
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/api/v1/test_system.py viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py viseron/tests/components/webserver/api/v1/test_components.py viseron/tests/components/webserver/test_frontend_handler.py -v`: ✅ 38 passed in 18.77s
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check viseron/tns/components/webserver/api/__init__.py viseron/tns/components/webserver/api/v1/system.py viseron/tests/components/webserver/api/v1/test_system.py viseron/tests/components/webserver/api/v1/test_auth_roles_and_requests.py viseron/tests/components/webserver/api/v1/test_components.py viseron/tests/components/webserver/test_frontend_handler.py`: ✅ All checks passed!
- `npm run lint:types` (`tsc --pretty --noEmit` in `viseron/frontend`): ✅ Exited 0
- `npm run lint:eslint` (`eslint "src/**/**.{js,jsx,ts,tsx,json}"` in `viseron/frontend`): ✅ Exited 0
- `npx eslint tests/pages/Health.test.tsx` & `npx eslint tests/pages/timelapse/Timelapse.test.tsx`: ✅ Exited 0
- `npx vitest run` (in `viseron/frontend`): ✅ 38 test files passed, 240 tests passed in 38.91s
- `npm run build` (`tsc && vite build` in `viseron/frontend`): ✅ Exited 0 (`✓ 9704 modules transformed`, built in 8.22s; `viseron/frontend/dist/index.html` updated; `git -C viseron status --short` clean)
