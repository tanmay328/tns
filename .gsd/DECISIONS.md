# DECISIONS.md — Architecture Decision Records

> **Purpose**: Log significant technical decisions and their rationale.

---

## Decisions

## [DECISION-001] Dual-Repository Workspace Layout
**Date**: 2026-12-03
**Status**: Superseded by [DECISION-008]

### Context
The workspace `c:\Users\ACER\Desktop\tns` contains the GSD 1.6.0 governance framework, while upstream Viseron (`https://github.com/roflcoopter/viseron.git`) must be pulled and modified for native Windows/Ubuntu execution, TNS branding, UI customization, and OS installers.

### Decision
Keep `viseron/` as a cloned git repository tracking `roflcoopter/viseron`, while tracking `.gsd/`, `PROJECT_RULES.md`, `.gemini/`, `assets/`, `native/`, and `installers/` in the root repository (with `viseron/` ignored in root `.gitignore`).

### Rationale
Preserves clean upstream git history while keeping GSD governance, brand assets, and installers cleanly versioned at the workspace root.

### Consequences
Code changes inside `viseron/` are committed in `viseron/`, while GSD docs, brand assets, and installers are committed at the workspace root.

---

## [DECISION-002] Replace Nginx with Native Tornado Serving & WebSocket Proxy
**Date**: 2026-12-03
**Status**: Accepted

### Context
Upstream Docker runs Nginx on port `8888` to serve static React files, inject `window.baseUrl` for Ingress, forward API/WebSocket/MJPEG to Tornado (`9999`), and auth-proxy `/live` WebSockets to `go2rtc` (`1984`).

### Decision
Eliminate Nginx in native mode. Configure Tornado to listen on `8888` (configurable via `webserver.port` / `DEFAULT_PORT`), serve `frontend/dist` natively with SPA fallback, and implement an authenticated Tornado WebSocket proxy handler for `/live` forwarding to `go2rtc` (`1984/api/ws`).

### Rationale
Removes an external reverse-proxy binary/service dependency on Windows and Ubuntu while preserving identical URLs, auth checks, and WebRTC/MSE live streaming behavior.

### Consequences
Requires implementing a lightweight async Tornado WebSocket client-server bridge (`tornado.websocket.websocket_connect`) and static asset handler with cache headers.

---

## [DECISION-003] Cross-Platform Multiprocessing (`spawn` on Windows, `forkserver` on POSIX)
**Date**: 2026-12-03
**Status**: Accepted

### Context
`viseron/helpers/child_process_context.py` hardcodes `forkserver`, and `process_watchdog.py` uses `os.setsid()`, `os.getpgid()`, `os.killpg()`, and `signal.SIGKILL`, all of which fail on Windows.

### Decision
Select `"spawn"` when `sys.platform == "win32"` and keep `"forkserver"` on POSIX. Replace POSIX process-group killing with a cross-platform `psutil` process-tree termination helper on Windows while retaining `os.killpg` on POSIX.

### Rationale
Viseron's `ChildProcessWork` architecture already enforces picklable payloads for `forkserver`, making `"spawn"` naturally compatible without rewriting worker interfaces.

### Consequences
Windows child process startup is slightly slower than Linux `forkserver`, and Windows `SharedMemory` handle lifetime must be verified under `spawn`.

---

## [DECISION-004] Full TNS Backend & "TNS Surveillance" Frontend Rebrand
**Date**: 2026-12-03
**Status**: Accepted

### Context
The user specified that the software will be called **"TNS Surveillance"** everywhere in the frontend with the custom TNS logo (`assets/tns-logo.png`), and requested replacing `viseron` with `TNS` everywhere in the backend.

### Decision
Execute the backend `viseron` -> `tns` / `TNS` package, symbol, env var, logger, DB, and path rename as **Plan 1.1 (Wave 1)** before writing new cross-platform runtime modules, so all new native modules (`tns.helpers.platform`, `TNS_CONFIG_DIR`, `tns.log`, `tns` DB/services) are born with `TNS` naming. Frontend rebranding (**"TNS Surveillance"** + `assets/tns-logo.png` SVG/PNG/ICO assets) is scoped in **Phase 4** alongside UI customizations.

### Rationale
Renaming the backend package first prevents churn and double-edits across Phase 1–3 plans. Note: using standard English spelling `"TNS Surveillance"` (confirming against user's quick-typed `"TNS survilliance"`).

### Consequences
Future upstream `roflcoopter/viseron` pulls will require mechanical namespace mapping (`viseron` -> `tns`), which is automated/predictable once Plan 1.1 completes.

---

## [DECISION-005] Native Frontend Components Page & `/api/v1/components` Registry
**Date**: 2026-12-03
**Status**: Accepted

### Context
Upstream Viseron exposes a Components Explorer on its external documentation website (`viseron.netlify.app/components-explorer/`), whereas the actual NVR frontend (`viseron/frontend/src/`) only exposes camera/AI tuning (`Tuning.tsx`), entity states (`Entities.tsx`), and raw YAML (`Configuration.tsx`), leaving components like notifications (`discord`, `telegram`, `gotify`, `webhook`), `mqtt`, `logger`, `go2rtc`, `gstreamer`, `edgetpu`, `hailo`, `yolo`, `darknet`, `fastalpr`, `dlib`, `compreface`, `deepstack`, and `codeprojectai` invisible in a dedicated UI catalog.

### Decision
Add `/api/v1/components` in Phase 3 (`Plan 3.4`) exposing all 24 user-facing components (+ `data_stream`), their domains, live setup status (`loaded`/`failed`/`disabled`), missing runtime dependency diagnostics, and schema/config templates. Build a dedicated **Components** page (`Components.tsx`) in Phase 4 (`Plan 4.3`) so all components appear and can be inspected/configured directly inside the **TNS Surveillance** Web UI.

### Rationale
Matches the user's requirement that all Viseron components are implemented natively and appear directly in the frontend UI without forcing users to memorize raw YAML keys.

### Consequences
Adds Plan `3.4` to Phase 3 and Plan `4.3` to Phase 4.

---

## [DECISION-006] Port `viseron_old` UI & Monitoring Options Over Native TNS Logic (Phase 5)
**Date**: 2026-12-04
**Status**: Accepted

### Context
The user requested porting 4 UI/operational features from `viseron_old` (`Grid Layout UI`, `3-tier User Role Access`, `Enhanced Logs`, and `System & Camera Health Monitoring`) while explicitly preserving our newly built native TNS backend logic (no Docker, no separate Node gateway on 9999, native Tornado `:8888`, native `PostgresManager`, native `go2rtc`, and existing JWT/camera-token auth).

### Decision
Insert **Phase 5** for these 4 features (and shift Windows/Ubuntu Installers to **Phase 6**):
- **Grid Layout UI:** Port `SurveillanceGridMatrix.tsx` (`4, 8, 16, 32, 48, 64` presets) into `Live.tsx` over existing `LivePlayer`/`VideoRTC`/`/live` proxy.
- **3-Tier User Roles:** Map existing `Role.ADMIN` (`Super Admin`), `Role.WRITE` (`Live View + Playback`), and `Role.READ` (`Live View Only`), enforce playback vs live-only gates in routes & backend APIs, and add additive `access_requests` + Approval UI.
- **Logs:** Enhance `Logs.tsx` with Live Refresh, All/Camera Only toggle, and friendly Camera dropdown over existing `/api/v1/logger/logs`.
- **Health Monitoring:** Implement `/api/v1/system/health` & `/api/v1/health` probing our native TNS services (`Web Server :8888`, `go2rtc :1984`, `PostgreSQL :<active_port>`), host CPU/RAM/Disk, and camera streams, plus `Health.tsx` & `Header.tsx` offline counter.

### Rationale
Reuses upstream Viseron's proven auth/streaming/logging/storage core while matching the exact UI & operational experience from `viseron_old`.

### Consequences
Installers move to Phase 6 so they package the complete feature set.

---

## [DECISION-007] Native Runtime Invariants: Managed PG Port `55432`, Windows `/files` Regex Safety, Bundled `go2rtc`, and Default `yolo` Detector
**Date**: 2026-12-04
**Status**: Accepted

### Context
Live Windows native testing (`python -m tns` with a real RTSP camera) exposed four practical native deployment pitfalls that do not appear inside Docker:
1. Defaulting managed local PostgreSQL to port `5432` collided with an existing host Windows PostgreSQL server on `5432` (`fe_sendauth: no password supplied` -> `KeyError: 'storage'`).
2. `storage/tier_handler.py` embedded raw Windows paths (`C:\Users\...`) directly into Tornado URL regexes, crashing `re.compile()` with `re.error: incomplete escape \U` and leaving partial `_camera_tier_handlers` state (`KeyError: 'event_clips'` on reload).
3. `go2rtc.exe` must be placed in an auto-discovered binary location (`<app>/bin`, `native/bin`, or `<CONFIG_DIR>/bin`) so live streaming works without manual `TNS_GO2RTC_BIN` overrides.
4. Upstream's starter template enabled `darknet` assuming Docker-bundled `/detectors/models/darknet/default.weights` & `default.cfg`; on a native install without manual Darknet weight downloads, `darknet` fails (`NoSectionError: No section: 'net'`) and blocks `nvr` from starting cameras.

### Decision
- Set `DEFAULT_PG_PORT = 55432` for managed local PostgreSQL (`viseron/` commit `298a7f35`) while keeping external `POSTGRES_DATABASE_URL` port fallback at `5432`.
- Normalize `\` to `/` and `re.escape()` path prefixes for all Tornado `/files` routes/redirects and roll back partial `create_tier_handlers` state on error (`viseron/` commit `4b23aaac`).
- Bundle `go2rtc` into auto-discovered `bin/` paths in Phase 6 installers (Windows & Ubuntu).
- Preserve `darknet` for legacy `.weights`/`.cfg`/OpenVINO parity, while defaulting native starter examples and recommendations to **`yolo` (`ultralytics` + `yolov8n.pt`, auto-downloading)** which supports the exact same `object_detector` domain options (`labels`, `zones`, `mask`, `trigger_event_recording`).
- Percent-encode special characters (e.g., `@` -> `%40`) in `go2rtc` RTSP stream URLs.

### Rationale
Prevents fresh-machine Windows/Ubuntu startup crashes, guarantees zero-env-var local startup, and gives Phase 6 installers a turnkey AI + live streaming experience without Docker.

### Consequences
Phase 6 installers (`REQ-13`, `REQ-14`) and `.gemini/rules/viseron-native.md` codify these invariants permanently for all future sessions and subagents.

---

## [DECISION-008] Single Unified Repository (`tanmay328/tns`)
**Date**: 2026-12-04
**Status**: Accepted (Supersedes [DECISION-001])

### Context
Keeping `viseron/` as a separate nested `.git` repository (`tanmay328/viseron`, 231 MB upstream history) separated `.gsd/` governance and future Phase 6 installers from the actual TNS Surveillance app codebase (`viseron/tns/`, `viseron/frontend/`, `viseron/tests/`), leaving two disconnected repositories to push and manage.

### Decision
Unify the entire project into **one single Git repository** at the workspace root (`c:\Users\ACER\Desktop\tns`, remote `tanmay328/tns`, branch `main`):
- Remove the stale `160000` gitlink and nested `viseron/.git` directory so `viseron/` is tracked directly as regular files alongside `.gsd/`, `.gemini/`, `assets/`, and `installers/`.
- Retain `viseron/.gitignore` so `node_modules/`, `frontend/dist/`, `__pycache__/`, and local binaries stay ignored.
- Add `viseron_old/` and `init.mp4` to root `.gitignore` so the local reference copy is never committed.

### Rationale
Single source of truth for GitHub, atomic commits across app code and `.gsd/POST_PHASE_5_CHANGES.md`, zero broken relative paths, and a lightweight repo without 231 MB of unrelated upstream Docker history.

### Consequences
All future commits (backend, frontend, tests, `.gsd/`, rules, installers) happen directly in `c:\Users\ACER\Desktop\tns`.

---

*Last updated: 2026-12-04*
