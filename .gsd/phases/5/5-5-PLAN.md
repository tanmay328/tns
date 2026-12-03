---
phase: 5
plan: 5
wave: 3
depends_on:
  - 5.1
  - 5.2
  - 5.3
  - 5.4
files_modified:
  - viseron/tns/components/webserver/api/v1/system.py
  - viseron/tests/components/webserver/api/v1/test_system.py
  - viseron/frontend/src/lib/api/health.ts
  - viseron/frontend/src/pages/settings/Health.tsx
  - viseron/frontend/src/pages/settings/index.tsx
  - viseron/frontend/src/components/header/Header.tsx
  - viseron/frontend/src/App.tsx
  - viseron/frontend/tests/pages/Health.test.tsx
autonomous: true
gap_closure: false
must_haves:
  truths:
    - "GET /api/v1/system/health and GET /api/v1/health return real host CPU/memory/uptime, active storage tier disk usage, native TNS service heartbeats (TNS Web Server on active port, go2rtc on 1984 if configured/listening, PostgreSQL on active port or external URL), and per-camera connection/FPS telemetry"
    - "Settings -> System & Camera Health (Health.tsx) renders CPU/RAM/Storage progress meters, Service cards, Camera health table, and Live Refresh toggle"
    - "Header.tsx shows a clean numeric offline camera badge alongside system status"
    - "Backend pytest/ruff and frontend eslint/tsc/vitest/vite build (viseron/frontend/dist) all pass after all Phase 5 edits"
  artifacts:
    - "viseron/tns/components/webserver/api/v1/system.py serves /system/health and /health"
    - "viseron/frontend/src/pages/settings/Health.tsx and src/lib/api/health.ts exist"
    - "viseron/tests/components/webserver/api/v1/test_system.py and viseron/frontend/tests/pages/Health.test.tsx pass"
    - "viseron/frontend/dist/index.html is freshly built"
  key_links:
    - "Health.tsx queries /system/health via useSystemHealth() and App.tsx routes /settings/health -> Health"
    - "system.py probes native TNS ports (webserver._port, GO2RTC_API_PORT, get_pg_port / POSTGRES_DATABASE_URL) instead of viseron_old's Node Gateway :9999"
---

# Plan 5.5: System & Camera Health Monitoring + Numeric Offline Header Badge

## Objective
Implement native System & Camera Health telemetry in `system.py` (adapted strictly to our zero-Docker native TNS stack), build the `Health.tsx` dashboard + Settings navigation + numeric offline camera counter in `Header.tsx`, and verify full backend + frontend production build (`viseron/frontend/dist`).

## Context
Load these files for context:
- `.gsd/phases/5/RESEARCH.md`
- `viseron_old/viseron/server/viseron/components/webserver/api/v1/system.py`
- `viseron_old/viseron/client/src/lib/api/health.ts`
- `viseron_old/viseron/client/src/pages/settings/Health.tsx`
- `viseron_old/viseron/client/src/components/header/Header.tsx`
- `viseron/tns/components/webserver/api/v1/system.py`
- `viseron/frontend/src/pages/settings/index.tsx`
- `viseron/frontend/src/components/header/Header.tsx`
- `viseron/frontend/src/App.tsx`

## Tasks

<task type="auto">
  <name>Add native /api/v1/system/health and /api/v1/health endpoints with tests</name>
  <files>
    viseron/tns/components/webserver/api/v1/system.py
    viseron/tests/components/webserver/api/v1/test_system.py
  </files>
  <action>
    Update `viseron/tns/components/webserver/api/v1/system.py` referencing `viseron_old`'s health metrics collector, adapted strictly to our native TNS architecture:
    1. Keep existing `GET /system/dispatched_events`. Add `GET /system/health` and `GET /health` (`requires_role: [Role.ADMIN]`).
    2. Collect:
       - Host CPU (`psutil.cpu_percent`, `cpu_count`), RAM (`total_gb`, `used_gb`, `available_gb`, `percent`), host & process uptime.
       - Storage disk usage (`total_gb`, `used_gb`, `free_gb`, `percent`, `status`) resolving `storage.tiers[0].path` -> `CONFIG_DIR` -> `os.path.abspath(os.sep)`.
       - Native services heartbeat probe using our actual active runtime ports:
         - `webserver`: `"TNS Web Server"` on `webserver._port` (default `8888`)
         - `go2rtc`: `"go2rtc Streamer"` on `GO2RTC_API_PORT` (`1984`, marked `"not_configured"` if `go2rtc` component isn't loaded)
         - `postgresql`: `"PostgreSQL"` on `get_pg_port()` (or parsed host/port from `POSTGRES_DATABASE_URL`)
       - Camera health list from `DomainRegistry` (`CAMERA_DOMAIN` loaded + failed cameras) enriched with optional `go2rtc` `/api/streams` producer stats.
    3. Create/update `viseron/tests/components/webserver/api/v1/test_system.py` (with `mock_storage_for_webserver`) verifying `200` JSON schema for `/api/v1/system/health`, RBAC (`Role.READ`/`Role.WRITE` rejected `403`, `Role.ADMIN` allowed), and offline/online service probes.
    AVOID: Hardcoding `Node Gateway :8888` / `Viseron Engine :9999` from `viseron_old`, because our native Tornado server runs directly on `:8888`.
  </action>
  <verify>c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/api/v1/test_system.py -v</verify>
  <done>`test_system.py` passes all health endpoint & RBAC assertions and `ruff check` exits 0.</done>
</task>

<task type="auto">
  <name>Build Health.tsx dashboard, Settings card, App route, and Header offline badge</name>
  <files>
    viseron/frontend/src/lib/api/health.ts
    viseron/frontend/src/pages/settings/Health.tsx
    viseron/frontend/src/pages/settings/index.tsx
    viseron/frontend/src/components/header/Header.tsx
    viseron/frontend/src/App.tsx
    viseron/frontend/tests/pages/Health.test.tsx
  </files>
  <action>
    1. Port `viseron/frontend/src/lib/api/health.ts` and `viseron/frontend/src/pages/settings/Health.tsx` from `viseron_old` (CPU/Memory/Storage progress bars, Service heartbeat cards, Camera health table with FPS/status/resolution, and Live Refresh toggle).
    2. Add the **System & Camera Health** item to `viseron/frontend/src/pages/settings/index.tsx` and mount `/settings/health` inside the `admin` `<RequireRole>` block in `viseron/frontend/src/App.tsx`.
    3. Update `viseron/frontend/src/components/header/Header.tsx` to display a compact numeric offline camera counter badge when failed/disconnected cameras > 0 (linking to `/settings/health` for admins or `/` otherwise), preserving our TNS logo & branding.
    4. Create `viseron/frontend/tests/pages/Health.test.tsx` mocking `/api/v1/system/health` and verifying CPU, Memory, Storage, Service cards, and Camera health rows render cleanly.
  </action>
  <verify>Push-Location viseron\frontend; npx vitest run tests/pages/Health.test.tsx; Pop-Location</verify>
  <done>`Health.test.tsx` passes and `Header.tsx`, `Health.tsx`, `settings/index.tsx`, and `App.tsx` pass ESLint & `tsc`.</done>
</task>

<task type="auto">
  <name>Run full Phase 5 verification and rebuild production frontend dist</name>
  <files>
    viseron/frontend/dist
  </files>
  <action>
    Run full verification across all Phase 5 backend and frontend suites, then rebuild `viseron/frontend/dist`:
    1. Backend: `pytest` on `test_system.py`, `test_auth_roles_and_requests.py`, `test_components.py`, `test_frontend_handler.py` and `ruff check` on touched Python files.
    2. Frontend: `npm run lint:types`, `npm run lint:eslint`, `npx vitest run`, and `npm run build` inside `viseron/frontend/`.
    AVOID: Staging gitignored `viseron/frontend/dist` in `git`.
  </action>
  <verify>Push-Location viseron\frontend; npm run build; Pop-Location</verify>
  <done>All backend tests, Ruff, ESLint, `tsc`, Vitest, and `npm run build` (`viseron/frontend/dist/index.html` updated) exit 0.</done>
</task>

## Must-Haves
- [ ] `/api/v1/system/health` & `/api/v1/health` report native TNS services, host CPU/RAM/Disk, and camera telemetry
- [ ] `Health.tsx` accessible from `Settings`, and `Header.tsx` displays numeric offline camera count
- [ ] Full backend & frontend tests pass and `viseron/frontend/dist` is rebuilt cleanly

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Ready for `/execute 5` -> then Phase 6 (Installers)
