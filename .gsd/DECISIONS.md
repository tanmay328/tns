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
**Note (2026-12-30)**: since [DECISION-029] this holds only for the Python parts of TNS, not for the recorder in Go.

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
**Note (2026-12-30)**: stays. Parity with later versions of Viseron is no goal any more ([DECISION-029]).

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
**Note (2026-12-27)**: The rules are now in `CLAUDE.md`; `.gemini/rules/viseron-native.md` is only a pointer.
**Note (2026-12-29)**: `yolo` as default detector is superseded by [DECISION-025].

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

## [DECISION-009] Post-5.9 Execution Sequence & Option C View-First Default
**Date**: 2026-12-11
**Status**: Accepted
**Note (2026-12-30)**: the order of work is replaced by [DECISION-029]. The order is in `ROADMAP.md`.

### Context
With core NVR onboarding, ONVIF discovery, and Option C View-First scalability verified through Phase 5.9, three major goals remain before shipping installable software: solving all recording pipeline issues, adding configurable per-user RBAC permissions, and packaging offline Windows & Ubuntu installers.

### Decision
Execute in strict dependency order:
1. **Phase 5.10:** End-to-end Recording Pipeline Audit & Fixes (all 7 modes, FFmpeg/fragmenter/hourly `.mp4` compactor, retention cleanup, playback/timeline, format transcoding, and Option C idle wake-up).
2. **Phase 5.11:** Granular Per-User Role-Based Access Control (so every recording, playback, download, delete, camera, and settings control receives accurate enforcement).
3. **Linux Verification Gate:** Pull onto Ubuntu Linux, rebuild `viseron/frontend/dist/`, and verify `.gsd/LINUX_VERIFICATION.md` + recording + RBAC live.
4. **Phase 6:** Electron Desktop App & 100% Offline Windows / Ubuntu Installers.
Keep **View-First Smart Idle (`Off` by default)** for fresh installs and newly added cameras/NVRs so multi-channel boot stays `<1s`, while users enable recording globally or per-camera in **Settings -> Recording & Storage**.

### Rationale
Recording stability precedes permission enforcement, and both must be verified across Windows and Ubuntu before bundling large offline installers.

---

## [DECISION-010] 3-Tier Base Roles + Per-User Granular Permission Checkboxes
**Date**: 2026-12-11
**Status**: Accepted
**Note (2026-12-30)**: stays with [DECISION-029]. More roles may be added later.
**Note (2026-12-27)**: Built in phase 5.11 as switches per user for single permissions (`TOGGLEABLE_PERMISSIONS` in `tns/components/webserver/permissions.py`), not as 10 checkboxes.

### Context
Phase 5 established 3 fixed roles (`admin` / Super Admin, `write` / Live View + Playback, `read` / Live View Only) plus `assigned_cameras`, which does not allow toggling individual capabilities (e.g., granting playback without delete, or manual record without settings admin).

### Decision
- Retain the **3 fixed base roles** (`admin`, `write`, `read`) as preset templates rather than introducing arbitrary custom role objects.
- Add **per-user permission checkboxes** on top of the selected role (pre-filled from role presets and customizable per user): `live_view`, `ptz_control`, `playback`, `download_recordings`, `delete_recordings`, `manual_recording`, `manage_cameras`, `view_logs_health`, `recording_settings`, and `admin_system` (Users/Config/Components).
- **Super Admin (`admin`) protection:** Super Admin always retains full access (self-lockout prevented). Non-admin user permissions remain strictly scoped to `assigned_cameras`.

### Rationale
Gives administrators exact "who has access to what" control without over-complicating user management with nested role-hierarchy CRUD.

---

## [DECISION-011] Electron Desktop App + Electron-Managed Backend + 100% Offline OS Bundles
**Date**: 2026-12-11
**Status**: Accepted (Supersedes Inno Setup / `systemd`-only installer assumptions in `REQ-13`/`REQ-14`)
**Note (2026-12-30)**: **replaced by [DECISION-029].** The server runs as Windows services, Electron is only the program for operators, and PyTorch and YOLO are not shipped (DECISION-025).

### Context
The application must ship as installable desktop software on both Windows 10/11 and Ubuntu Linux with consistent WebRTC/MSE/H.264/H.265 playback, zero internet dependency after installation, and full local AI (`yolo`) support including NVIDIA CUDA fallback-to-CPU.

### Decision
- Use **Electron (`electron-builder`)** as the unified desktop shell, system tray controller, and installer builder outputting Windows NSIS `.exe` (built on Windows) and Ubuntu `.deb` / `.AppImage` (built on Ubuntu Linux).
- Run the TNS backend (`python -m tns` with `TNS_NO_SUPERVISOR=1`) as an **Electron-managed child process** (`127.0.0.1:8888`, tray minimize keeps 24/7 recording alive while Electron runs, quitting Electron sends graceful `SIGINT`/`SIGTERM` to cleanly stop FFmpeg, `go2rtc`, and PostgreSQL `55432`).
- Package **100% offline self-contained bundles** on both OSes containing: Electron + portable Python 3.12 + full **NVIDIA CUDA PyTorch wheels** (falling back to CPU when no GPU is present) + pre-cached `yolov8n.pt` + OpenCV/FastALPR/ONVIF/`dlib` wheel + PostgreSQL 16 binaries + FFmpeg/FFprobe + `go2rtc` + built `viseron/frontend/dist/`.

### Rationale
Chromium inside Electron avoids Linux WebKitGTK codec/WebRTC inconsistencies, while 100% offline CUDA-ready bundles allow air-gapped surveillance deployments out of the box.

---

## [DECISION-012] Consolidate Changelog into OS Guides & `DEBUG.md`
**Date**: 2026-12-11
**Status**: Accepted
**Superseded by [DECISION-018]**: one shared changelog instead of a history in each OS guide.

### Context
Maintaining `.gsd/POST_PHASE_5_CHANGES.md` alongside `.gsd/LINUX_GUIDE.md`, `.gsd/WINDOWS_GUIDE.md`, `.gsd/DEBUG.md`, and `.gsd/phases/` caused triple-entry duplication and stale Phase 6 notes.

### Decision
Remove `.gsd/POST_PHASE_5_CHANGES.md`; keep `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md` as the two living OS references (synced on every code/config/dependency change) and `.gsd/DEBUG.md` as the cross-OS bug root-cause index.

---

## [DECISION-013] Compute Prefs Live in Recording Settings Store (Not YAML Root)
**Date**: 2026-12-16
**Status**: Accepted
**Note (2026-12-30)**: holds until the settings move to the database ([DECISION-029]).

### Context
An early Compute & Accelerators design wrote a top-level `compute:` block into `config.yaml`. TNS treats top-level keys as component modules and attempted to import `tns.components.compute`, breaking setup / saves.

### Decision
Persist accelerator preferences under the **recording settings store** as `compute:` (alongside `playback` / `defaults`), apply resolved device fields into real component YAML sections (`yolo`, `ffmpeg`, etc.) when enabling/applying, and migrate/strip any legacy top-level YAML `compute:` on load (`config.py`).

### Rationale
Keeps UI prefs durable without inventing a fake component package, matching how playback settings already work.

### Consequences
Agents must not reintroduce root `compute:` in `config.yaml`. See `helpers/compute_config.py` and `recording_config.py`.

---

## [DECISION-014] Tripwire / Idle Snapshots Must Be Clean Frames Only
**Date**: 2026-12-17
**Status**: Accepted

### Context
`?hd=1` and cached snapshot fallbacks briefly served object-detector annotated JPEGs (`Person XX%` boxes), polluting tripwire draw and home idle cards.

### Decision
`GET /api/v1/camera/<id>/snapshot?hd=1` and `get_cached_snapshot_path()` may only use mainstream grabs, still URLs, clean snapshot folders / temp segments, or clean live memory frames. Paths under `object_detector` / annotated analytics folders are forbidden as fallbacks. Annotated stills remain valid for the Recordings **Snapshots** UI only.

### Rationale
Operators must draw tripwires on an unmarked scene; detection overlays belong in analytics galleries.

### Consequences
If mainstream grab fails and no clean cache exists, the UI may blank until Refresh after the stream is warm — prefer that over annotated poison.

---

## [DECISION-015] Camera Storage Folders Keep Identifiers (No Display-Name Rename)
**Date**: 2026-12-16
**Status**: Accepted (revert of short-lived experiment)
**Note (2026-12-30)**: still no folders with display names. With [DECISION-029] the identifiers become unique across all servers.

### Context
A change tried to rename on-disk recording folders to ONVIF/channel display names (e.g. `GREEN ROOM`). That conflicted with identifier-keyed go2rtc/ffmpeg/NVR wiring and risked messy migrations.

### Decision
Keep all storage / segments / event_clips folder names as **camera identifiers** (`cp_vnr_3216_ch5`, etc.). Display names stay UI-only. The rename work was fully reverted; no disk migration was applied.

### Rationale
Identifiers are stable across renames and match stream keys; display names change often.

### Consequences
Do not reintroduce display-name folder renames without an explicit new decision and migration plan.

---

## [DECISION-016] Commercial VMS Standard: Zero Camera Hardcoding & Component Isolation (Cross-IDE Mandatory Rule)
**Date**: 2026-12-19
**Status**: Accepted
**File layout superseded by [DECISION-017] and [DECISION-018]**; the rule itself still holds and is in `CLAUDE.md`. The files named below no longer exist.

### Context
TNS Surveillance is intended to ship as commercial VMS/NVR software comparable to CP Plus, Hikvision, Dahua, and Axis. Developers use multiple IDE agents (Antigravity, Cursor, Claude Code, Copilot, Codex/Windsurf, etc.), and a rule placed in only one IDE's directory risks being missed by other agents.

### Decision
1. Add **Section 6: Commercial VMS / Zero-Hardcoding & Component-Isolation Rule (MANDATORY)** directly into `.agents/rules/viseron-native.md` (single source of truth, auto-included in root `GEMINI.md`), and summarize it in `PROJECT_RULES.md` (Override #6) and `GEMINI.md`.
2. Deduplicate `.gemini/GEMINI.md` and `.gemini/rules/viseron-native.md` into thin pointers to `.agents/rules/viseron-native.md`, trim obsolete boilerplate from `PROJECT_RULES.md`, and remove stale paths/contradictions (dual-repo note, hardcoded local path, nonexistent `installers/`/`native/`/`viseron_old/`/`docs/` references, Linux `init.mp4`, `.mp4` fragmenter note) plus obsolete `adapters/`.
3. Add thin, always-on cross-IDE adapter entry points containing the concise non-negotiable mandate and links back to the canonical source:
   - `AGENTS.md` (universal cross-IDE standard: Antigravity, Codex, Cursor, Windsurf, Cline, Zed, OpenCode)
   - `.cursor/rules/production-camera-architecture.mdc` (`alwaysApply: true` for Cursor IDE)
   - `CLAUDE.md` (Claude Code / Claude IDE extensions)
   - `.github/copilot-instructions.md` (GitHub Copilot)

### Rationale
A single canonical rule file prevents long-term drift and cuts token bloat, while thin always-on IDE adapters guarantee that every agent automatically enforces zero camera hardcoding, dynamic `0`/`1`/`N` add/remove lifecycle safety, per-camera fault isolation, clean-install portability, and strict isolation from preexisting or future user-enabled components — even when an agent does not auto-follow Markdown links.

### Consequences
- Every agent session across supported IDEs loads the mandate automatically before planning or editing.
- Maintain TNS-specific rules only in `.agents/rules/viseron-native.md` (no duplicate mirror to sync).

---

## [DECISION-017] Collapse Rule Mirrors into a Single Canonical `CLAUDE.md` (+ `.gsd/ARCHITECTURE.md`)
**Date**: 2026-12-21
**Status**: Accepted (Supersedes the multi-file layout of [DECISION-016] parts 1–3; the mandate itself is unchanged)
**Extended by [DECISION-018]**: `.agent/workflows/` and the `install`, `update` and `whats-new` skills are gone.

### Context
The cross-IDE adapter strategy from [DECISION-016] spread the same Commercial VMS / Zero-Hardcoding mandate across five full-or-partial copies (`CLAUDE.md`, `AGENTS.md`, `PROJECT_RULES.md`, `.agents/rules/viseron-native.md`, `.github/copilot-instructions.md`) plus two Gemini pointer stubs. In practice this caused rule drift and measurable token/hallucination cost, and the workflow is now Claude-primary with Gemini/Antigravity secondary.

### Decision
1. **`CLAUDE.md` is the single canonical source** for all TNS engineering rules (full VMS mandate + pre-completion self-check, hard conventions, native cross-platform invariants). `.gsd/ARCHITECTURE.md` remains the architecture / "where to change X" reference; `.gsd/STATE.md` the live phase state.
2. **Deleted** the duplicate rule files: `AGENTS.md`, `PROJECT_RULES.md`, `.agents/rules/viseron-native.md`, `.github/copilot-instructions.md`, and `.cursor/rules/` (now empty).
3. **Kept** the Gemini entry files (`GEMINI.md`, `.gemini/GEMINI.md`, `.gemini/rules/viseron-native.md`) as thin pointers that now target `CLAUDE.md` + `.gsd/ARCHITECTURE.md` (removed the `@[viseron-native]` auto-include of the deleted file).
4. **Left the GSD methodology toolkit untouched** (`GSD-STYLE.md`, `.agents/skills/`, `.agent/workflows/`, `.agents/agents/`); only repointed their dead rule-links from `PROJECT_RULES.md` / `viseron-native.md` → `CLAUDE.md`.

### Rationale
One rules file eliminates drift and token bloat outright. Other IDEs can still be onboarded later by adding a thin pointer file; the mandate content lives in exactly one place.

### Consequences
- Agents read `CLAUDE.md` (+ `.gsd/`) only — no mirror set to keep in sync.
- **Known residual:** the GSD framework `install`/`update` workflows/skills still copy a template `PROJECT_RULES.md` from their download temp dir; a future `/update` run could re-create it. Re-delete if it reappears, or trim those framework templates separately.

---

## [DECISION-018] One Home per Fact, One Changelog, a Check Before Every Commit, and an Adjusted GSD
**Date**: 2026-12-27
**Status**: Accepted (supersedes [DECISION-012], extends [DECISION-017])

### Context
Project documents contradicted each other and the code again. The cause was not carelessness: rules and GSD skills ordered the same fact to be written in several files (both OS guides, STATE, ROADMAP, REQUIREMENTS), and nothing checked the result.

### Decision
1. Every fact has one home; the table is in `CLAUDE.md`. What the code or git says is not written down.
2. One changelog (`CHANGELOG.md`) replaces the histories in both OS guides.
3. `STATE.md` is replaced, not extended, and limited in size. Phase status is only in the ROADMAP table.
4. `npm run docs:check` (`scripts/check-docs.mjs`) enforces this before every commit (`.githooks/pre-commit`) and at the end of Claude Code sessions.
5. GSD is adjusted for TNS: no commits unless asked, no rewriting of existing documents, no second copy of the commands (`.agent/workflows/`), no `install`, `update` or `whats-new`.

### Consequences
- GSD no longer updates itself. A new upstream version has to be merged by hand, keeping these changes.
- The check finds copies, dead references and size, not whether a sentence is true. Whoever changes how something works corrects `ARCHITECTURE.md` in the same change.

---

## [DECISION-019] Viewing Apps Use Only Ports 8888 and 8555
**Date**: 2026-12-27
**Status**: Accepted
**Note (2026-12-30)**: with [DECISION-029] the recorder may get a port of its own for viewing apps, with login and encryption. `1984` and `8554` stay closed to other computers.

### Context
A separate viewing app (live view with playback, or live view only) is planned. go2rtc delivers the video but knows no TNS users, so whoever reaches it directly sees every camera.

### Decision
1. Browsers and every future viewing app talk to TNS on `8888`: login, `/live`, recordings. Live video comes over `8888` or, after TNS checked the user, over WebRTC on `8555`.
2. go2rtc's `1984` and `8554` answer on the TNS PC only. No app, page or installer opens or uses them from another computer.

### Consequences
- Roles, assigned cameras and the activity log apply to viewing apps without extra work.
- Another program that reads RTSP from TNS on another computer needs `go2rtc: rtsp: listen` in `config.yaml`, set on purpose.

---

## [DECISION-020] One Branch, `main`, for Windows and Linux
**Date**: 2026-12-28
**Status**: Accepted

### Context
Windows work went to `win` and Linux work to `linux`. The branches drifted apart: the same problems were solved twice, and fixes made on one system were missing on the other.

### Decision
1. Both PCs pull from and push to `main`. Differences between the systems are handled in the code (`sys.platform`, `helpers/platform.py`), never by a branch.
2. Large or risky work gets a short branch named after the task (`feature/...`), which is merged to `main` and deleted.
3. A release is one tag on `main`. Both installers are built from it.

### Consequences
- `git pull` before starting and `git push` before changing the PC.
- A change made on one system can break the other: test on both before a release.
- The last states of the old branches are kept as the tags `archive/win` and `archive/linux`.

---

## [DECISION-021] Compare with i2V, XProtect, Omnicast and Viseron Before Designing
**Date**: 2026-12-28
**Status**: Accepted (asked for by the user), sources and products extended by [DECISION-027]
**Note (2026-12-30)**: the confirmation "without a background service" below is replaced by [DECISION-029]. The rule to compare stays.

### Context
TNS inherits its ways from Viseron, a home product. Two faults that lost recorded video came from there: arrival times as time stamps, and `nobuffer`, which throws away the first seconds. Professional products had solved both.

### Decision
1. Rule 6 in `CLAUDE.md`: before a design choice, compare i2V, Milestone XProtect, Genetec Security Center (Omnicast), Viseron and TNS, take the best of each, and show the user the comparison.
2. Public documents are the source. What is not documented is called that. i2V publishes little, and mostly its own claims.
3. If a comparison speaks against an earlier decision, the user decides.

### Consequences
- **Confirmed by the user on 2026-12-28 after a comparison:** TNS stays a desktop app without a background service ([DECISION-011]). XProtect runs as Windows services and records before anyone signs in; TNS does not.
- Gaps found that no plan closes yet: another server that takes over (i2V), and a warning when locked video fills a set share of the drive (Genetec).

---

## [DECISION-022] New Cameras Record 24/7
**Date**: 2026-12-28
**Status**: Accepted (decided by the user)

### Context
A new camera recorded nothing until somebody turned it on. Omnicast records continuously by default. Whoever forgets it notices when a recording is missing.

### Decision
1. The dialogs that add cameras have "Record 24/7" switched on. They show the space per day and how long the drive lasts, together with all other cameras.
2. The API does not record unless it is asked to, and existing cameras stay as they are.
3. If no recording has been kept around the clock so far, adding such a camera sets 7 days for it, without a restart. Cameras without a setting of their own get "off" written down, or they would start as well.

### Consequences
- Replaces "everything off by default" of phase 5.9 for the dialogs. Motion and AI still start off.
- The drive fills sooner. TNS warns or deletes the oldest, as set in the alerts.

---

## [DECISION-023] AUTO Has One Quality for All Cameras, and SD Is Not a Choice
**Date**: 2026-12-28
**Status**: Accepted (decided by the user)

### Context
Milestone chooses the stream by the size of the tile, Genetec too. TNS did the same since stage 5 of 28 December, within what the browser can decode. But every change of stream is a new connection, so a tile connected again because another one had changed.

### Decision
1. AUTO: 1 to 4 selected cameras in HD, 5 or more in SD, all alike. Counted are the selected cameras, also on other pages and also offline ones.
2. HD: all cameras in HD, however many, with the note "High impact on system, live view can buffer".
3. SD is no choice any more. An enlarged or zoomed tile always shows HD.

### Consequences
- Replaces the share of HD in large grids. The large tile of a layout is SD in AUTO from 5 cameras.
- AUTO does not save bandwidth for a camera that loses video. Recording still can (slow network setting).

---

## [DECISION-024] The AI Looks at the HD Stream
**Date**: 2026-12-28
**Status**: Accepted (decided by the user)
**Note (2026-12-30)**: "always HD" is replaced by [DECISION-029]: HD is a choice per camera. Cameras that exist keep their setting. That the picture is not searched afterwards stays.

### Context
Viseron looks at the sub stream to save computing power, so every saved picture was small. Searching the same moment in the HD recording afterwards failed when the main stream came late: 45 of 49 tripwire pictures stayed small. Genetec asks for at least 1280x720 for counting people, Eagle Eye uses a small stream, Frigate leaves the choice to the user, Milestone and i2V do not say.

### Decision
Cameras with AI are analysed in HD, also those added later. Per camera: "AI Watches: HD stream / Small stream". The search is removed. TNS never changes the setting by itself.

### Consequences
- More people are found: 3.1 instead of 2.1 per picture on one real camera (12 pictures, a small sample).
- Measured on the development PC with 10 pictures per second asked for: 1 and 4 cameras get 9.8, 8 get 5.1, 16 get 1.6. With the small stream 8 cameras get 4.7: the AI is the limit, not HD. So the alert advises fewer cameras or a lower fps, not the small stream.

---

## [DECISION-025] Four Free AI Models, YOLO Locked
**Date**: 2026-12-29
**Status**: Accepted (decided by the user). The default passed its tests and one hour on the real camera on 30 December
**Note (2026-12-30)**: [DECISION-029] opens two points: one model per PC, and NVIDIA as untested. The free models and the lock of YOLO stay.

### Context
YOLO of Ultralytics is AGPL-3.0: selling TNS as closed software needs a paid licence, also if the installer only downloads it. First comparison, on a recorded hour of one door with 61 real crossings, on an Intel Iris Xe:

| Model | Found | False | Time per picture |
|---|---|---|---|
| yolov8n / yolov8s | 58 / 60 | 0 / 0 | 16 / 30 ms |
| yolo26n / yolo26s | 57 / 59 | 0 / 0 | 17 / 28 ms |
| D-FINE nano | 59 | 1 | 25 ms |
| D-FINE small | 58 | 0 | 47 ms |
| RF-DETR nano | 60 | 0 | 60 ms |
| RF-DETR small | 59 | 0 | 114 ms |

Frigate leaves the choice of the model to the user, who has to find the files. Milestone names the graphics chip as the usual limit. Genetec and i2V: not documented. Viseron: one YOLO file, by its path.

### Decision
- **Offered:** D-FINE nano and small, RF-DETR nano and small. All are Apache 2.0. Not RF-DETR medium or larger, and not the D-FINE versions trained on Objects365, whose data does not clearly allow selling.
- **Default: D-FINE nano.** All four count about equally well, so speed decides, and it is about twice as fast as the next one. Its weakness, balloons taken for a person, did no harm in the tests below.
- **The user chooses, TNS only suggests** and never changes the model by itself. One model for all cameras of a PC.
- **Double boxes:** D-FINE draws 3 to 6 double boxes per picture, so one person could count twice. They are removed for D-FINE only; for RF-DETR, which draws hardly any, it only lost people.
- **YOLO stays in the code, locked** by one switch, `YOLO_UNLOCKED` in `helpers/ai_models.py`. The server refuses it too. A PC that already uses it goes on. Its libraries are only in `requirements_yolo.txt`, never in an installer.
- **Files:** fixed address, version and checksum of each model in the code. TNS never downloads by itself; setup and installer bring the files.
- **Confidence:** each model means something else by "50 %". TNS translates the value, so labels, tripwires and counters keep their settings.
- **NVIDIA and AMD** are built in and marked as untested, because there was no such PC.

### Consequences
- Tested on 29 and 30 December with the finished detector, two recorded hours with 136 real crossings, all differences judged by eye. Cameras: load test with 1, 4, 8 and 16 fake HD cameras.

| Model | Found of 136 | Extra | Live, whole hour of 28 December: found of 122 / extra | Time per picture, graphics chip | Cameras at 5 per second, graphics chip / processor |
|---|---|---|---|---|---|
| D-FINE nano | 133 | 0 | 117 / 2 | 21 ms | 8 / 3 |
| D-FINE small | 134 | 0 | 118 / 2 | 37 ms | 4 / 1 |
| RF-DETR nano | 134 | 0 | not done | 47 ms | 3 / 1 |
| RF-DETR small | 134 | 2 | not done | 90 ms | 1 / 0 |

- D-FINE nano manages as many cameras as yolov8n did. With 16 cameras no model reaches 5 pictures per second on this PC.
- Balloons were a "person" for D-FINE nano 6 times in both hours at the limit of the real camera (0.5), always next to a real person, and never crossed the line.
- Live view paused 30 times for 1 to 2 s in 57 minutes with D-FINE small, and once with D-FINE nano. Probably because the browser uses the same graphics chip.
- DirectML gave wrong results without any error on the Intel chip. So every device first has to find a drawn stop sign; otherwise TNS uses the processor and raises an alert.
- **Real camera, 30 December, one hour, D-FINE nano:** 99 counted, 97 of them real, of 102 real crossings that anybody found (live, or yolov8n and D-FINE small on the video, differences judged by eye). Missed: 5, three of them in groups or at the end of the line. False: 2, one person counted twice while half hidden, and one hidden person who did not move. All pictures in HD, counter and pictures the same. On the video of that hour yolov8n and D-FINE small found 92 each.
- Three hours and one camera are a small sample.
- The D-FINE small file gives the same answers as the official one, whose page names Apache 2.0.
- **Open before the first sale:** RF-DETR does not say whether data besides COCO was used before. A lawyer should look at that once.

---

## [DECISION-026] Own file type TNS Video (.tnsv) with TNS Player
**Date**: 2026-12-30
**Status**: Accepted

### Context
The user wants an own file type for downloads, like the `.dav` of Dahua, which plays only in the player of the brand.

| | File | Player | Lock | Signature |
|---|---|---|---|---|
| Dahua `.dav` | normal H.264/H.265 in an own wrapper | Smart Player | not documented | not documented |
| Milestone XProtect | own export format | Smart Client – Player, can go into the export | AES-256, password of at least 8 characters, optional | optional, with a button to check |
| Genetec Security Center | `.g64x` | Genetec Video Player, free | encrypted video stays encrypted | per stream |
| Viseron | MP4 | any | no | no |
| i2V | not documented | not documented | not documented | not documented |

Sources: Dahua Smart Player and the FFmpeg demuxer "dhav" (FFmpeg 4.2 reads `.dav`); Milestone XProtect Smart Client help, "Export settings"; Genetec Security Center help, "Video file formats" and "Genetec Video Player".

FFmpeg reads `.dav`, so its "only our player" is a wrapper and no protection.

### Decision
The user chose Milestone's way (29 December):
- **One `.tnsv` file, always signed** with the key of the installation that also signs proofs (phase 5.24). Inside is the MKV of Stream Copy, so nothing is converted and MKV keeps the exact times of cameras with an uneven frame rate.
- **Password optional per export**, at least 8 characters like Milestone. AES-256-GCM in parts, key by scrypt. Without a password the file is only wrapped, like `.dav`; the page and the ZIP file say so.
- **TNS Player with Qt for Python**, because its own FFmpeg plays H.265 on Windows without the paid HEVC extension and it runs on Windows and Ubuntu. It is a separate program with its own environment, so the server never needs Qt.
- **"Include TNS Player" per export, on by default**, like Milestone.
- Built now as phase 11, before the owed checks and phases 6 to 10 (user, 29 December).

### Consequences
- A ZIP file with the player is about 140 MB larger. The player is built for each system separately.
- Qt and FFmpeg are under the LGPL: the player is a folder with separate libraries that can be replaced, and it carries a notice. A lawyer should confirm this before the first sale (STATE, open questions).
- "Check a File" checks the whole `.tnsv` file without the password; only TNS Player sees the video itself.
- Not built: a chain of signatures per part like Genetec, and several cameras in one file.

---

## [DECISION-027] The User's Research Pack Comes First
**Date**: 2026-12-30
**Status**: Accepted (asked for by the user, extends [DECISION-021])

### Context
The user collected research about eleven products, video analytics, traffic and licences in a private Google Drive folder, with a comparison sheet. Before, every comparison started with a new web search, and its result was lost afterwards.

### Decision
1. Rule 6 in `CLAUDE.md`: the sheet and the research files first, own search only for what they do not answer, results back into the sheet with their source.
2. The TNS column of the sheet and the document "TNS Upgrades" follow every change of what TNS can do. The changelog stays the home of the technical details.
3. The research is no decision. What it proposes comes into the roadmap only when the user says so.

### Consequences
- First check on 30 December: several statements cite manuals of other products (CP Plus: Blue Iris and TRASSIR; HikCentral: Xeoma), and file 08 calls WebFace4M and COCO-WholeBody free for commercial use, which they are not. So a source is checked before a fact is used.
- The research speaks against one plan: phase 6 ships FFmpeg with `libx264` and `libx265` (GPL). Answered by [DECISION-028].
- The document can only be changed in place with the Google Docs connector.

---

## [DECISION-028] Recordings Are Copied, H.264 Only for Downloads, No GPL Encoder
**Date**: 2026-12-30
**Status**: Accepted (chosen by the user), answers the open point of [DECISION-027]

### Context
TNS converted video with `libx264` and `libx265`, which are under the GPL, and phase 6 would have shipped them. How the others do it:

| | Recording | When video is converted | Source |
|---|---|---|---|
| Milestone | copied, also when archived | MKV export of JPEG, MPEG-4, H.264, H.265: "no transcoding takes place" | research file 01; 2024 R1 help, "Export settings" |
| Genetec | own file, keeps the original | for a watermark or privacy masks; MP4 export names H.264, MPEG-4, MJPEG | research file 01; Security Center 5.12 help |
| Nx Witness | not stated | when a time stamp is added | Nx help |
| Avigilon | not stated | the native export keeps the original; AVI is VC-1 by default | ACC 6.6 help |
| Axis | not stated | only for edited video | AXIS Camera Station Pro help |
| Dahua DSS Pro | not stated | download: "(Optional) Enable Transcode" | manual V8.2.0, 5.1.3.6 |
| HikCentral | not stated | playback, by the recorder itself | Control Client manual 2021 |
| Frigate | "without re-encoding" | exports on request | Frigate docs |
| Viseron | copy by default | MJPEG and MPEG-4 cameras | Viseron docs |
| i2V, CP Plus | not documented | not documented | |

None of them documents converting recordings to H.265 to save space. When a period holds HD and SD: QNAP QVR Pro and Bosch BVMS export several files without converting; Genetec writes one file in the size of the first picture, in ASF only; Frigate records both streams all the time.

### Decision
1. **Recordings are saved as the camera sends them.** Only what browsers do not play is converted to H.264: MJPEG, MPEG-4, and formats nobody knows. The choices H.264, H.265 and H.265+ for recording are gone. An old setting never stops a recording: it counts as a copy.
2. **Downloads are "Original" or "H.264".** The original is never converted. If one file cannot hold it, because the format changed, there is one file for each part in a ZIP file. If a file type cannot hold it, TNS says so.
3. **AVI stays for old programs.** Research file 05 calls it "Legacy Export (Deprecated)" and H.264 in it a "non-standard hack". It never gets H.265.
4. **No GPL encoder.** `helpers/video_encoder.py` takes the graphics chip, then the encoder of Windows, then OpenH264, and only one that really encoded a test picture. `tests/test_no_gpl_encoder.py` fails if a GPL encoder, or a package that brings one, comes back. `supervision` went for that reason, it brought `av`.
5. **The installer gets a fixed LGPL build** of FFmpeg 9.0 (`scripts/fetch_ffmpeg.py`).

### Consequences
- Converted files are 1.3 to 2.8 times as large at the same quality, because chips compress less well than `libx264`.
- Graphics chips are stricter than `libx264`: they refuse a video whose frame rate is not known, which is so when HD and SD parts have different rates. `join_in_one_size` gives them a step they accept.
- A PC without any encoder (Windows N, Ubuntu without a chip) still records and downloads everything as it is; only H.264 downloads and time-lapse say that they are not possible. The LGPL build brings OpenH264, so this only concerns other FFmpeg builds.
- NVIDIA, AMD and VA-API are chosen the same way but were not tested.
- **Patents are another matter** and stay open for the user: the H.264 licence of Via LA, and a lawyer about H.265, which TNS Player and the AI decode.

---

## [DECISION-029] Foundation for 300+ Cameras: a Server of Several Services
**Date**: 2026-12-30
**Status**: Accepted (approved by the user). Replaces [DECISION-009] and [DECISION-011], and changes the decisions that carry a note of this date

### Context
Customers will run TNS on their own strong servers with 200 to 300 cameras and more. The rules so far were made for a desktop app on one PC that stays close to Viseron. In the code:

- Recording control, motion, AI and the web server share one Python process. A pause of that process stops all of it.
- Every camera has at least one FFmpeg process, and every 5-second piece of video becomes a row in the database: about 5.2 million a day with 300 cameras. The row number has 32 bits, so it would run out after about 414 days (calculated, not tested).
- Nothing records before somebody starts the app.

How others do it: Milestone runs its management server as a service, recommends dedicated servers above 100 cameras, and calls 200 to 300 cameras per recording server the best value. Milestone, Genetec, Nx Witness, HikCentral and i2V separate recording from the program of the operator. Sources: XProtect System Architecture Document 2025 R2; Milestone storage guide 2025 R2; row 9 and 10 of the comparison sheet.

### Decision
1. **TNS is server software.** The server runs as Windows services and records without anybody signed in. Operators use a separate program (Electron) or the browser.
2. **Separate parts:** recorder (new, in Go), management (Python), AI (Python, own process), PostgreSQL, React interface. A part that stops does not stop the others; recording has priority.
3. **What came from Viseron may be replaced**, also recording, storage and settings. Compatibility with Viseron's `config.yaml` and database is no goal any more. Recordings and settings of existing TNS installations are moved over.
4. **All components stay** (changed by the user on the same day). Only the pages for editing YAML and the Docker and website files of Viseron are removed. Licences are looked at before the first sale.
5. **Go is proven before it is built:** a small recorder with 300 simulated cameras, and AI on the graphics card from a Windows service. If one of them fails, this decision is looked at again.
6. **What is hard to change later is designed first:** recording format, IDs, API, services, security, updates, licensing. See `FOUNDATION.md`.
7. **Windows first.** Ubuntu stays possible, but is not built and tested at every step.
8. **AI:** HD is a choice per camera. The others use the small stream or the AI of the camera.

### Rationale
C# would mean writing again what works: camera adapters, users, evidence, AI. Go solves the part that does not scale, runs on Windows and Ubuntu, and go2rtc is an example of it for camera streams.

### Consequences
- The foundation comes before the installer. The new order is in `ROADMAP.md`.
- The old recorder stays until the new one has recorded the same cameras next to it without losing video. Its rules hold until then.
- On small streams fewer people are found (DECISION-024: 2.1 instead of 3.1 per picture, a small sample).
- Unchanged: no GPL encoder and recordings as the camera sends them (DECISION-028), YOLO locked, locked video is never deleted, no hardcoded cameras, one camera never affects another.

---

## [DECISION-030] What Is Added After the Comparison with Eleven Products
**Date**: 2026-12-30
**Status**: Accepted (approved by the user), extends [DECISION-029]

### Context
The comparison with the products of the sheet showed gaps that had no phase: a second server, encrypted recordings, company login, two-factor login, a protected log, an alarm for covered cameras, maps, bookmarks, exports with several cameras, and most AI functions (4 of 52 built, 4 in part).

### Decision
1. **Designed now, because the recorder depends on it:** encrypted recordings and a second server (`FOUNDATION.md`, points 8 and 9).
2. **One server is the normal case.** The user has no spare server. A second one is optional, is built when a customer wants it, and is tested with two recorders on one PC.
3. **Before the first sale:** Active Directory, two-factor login, protected log, alarm for covered or moved cameras.
4. **Right after the pilot:** AI rules that use the detection of today, maps, bookmarks, several cameras in one export.
5. **When customers ask:** video wall, mobile app, search by clothing, traffic functions.

### Consequences
- New phases 17 to 20 in `ROADMAP.md`.
- Named, but without a phase: approval by a second person, joystick, lower quality for old recordings.

---

## [DECISION-031] Settings in the Database, and Video in Files of 10 Minutes
**Date**: 2026-12-30
**Status**: Accepted (approved by the user), details [DECISION-029]

### Context
Settings lie in `config.yaml`, with the passwords of cameras readable in it, and about 25 files of the server read or rewrite all of it. Video lies in pieces of 5 seconds with a row each. Both come from Viseron.

- **Settings elsewhere:** Milestone and Genetec use SQL databases, Nx SQLite, Axis three database files for settings, recordings and logs. Only Frigate and Viseron use a text file. Sources: Milestone help "Backing up and restoring system configuration"; Genetec Administrator Guide 5.12 to 5.14; Nx manual; Axis migration guide 5.13.
- **Video elsewhere:** Milestone keeps the seconds before an event in memory (3 s by default, at most 15) and only stores what is triggered. Nx names a file by start and length and marks the open one with -1. MediaMTX writes fragmented MP4 in parts of 1 s. Sources: Milestone help "Pre-buffering"; Nx support; `mediamtx.yml`.

### Decision
1. **Settings** are stored in PostgreSQL and changed only on pages: checked, saved completely or not at all, with history and undo. Passwords are encrypted.
2. **One page per camera**, like at Nx, and a menu by subject, like at Axis. A setting has one place.
3. **Video** is written once, as fragmented MP4 with parts of 1 s, in files of up to 10 minutes, with one row per file.
4. **An event is a mark on the time, not a copy.** During 24/7 recording nothing extra is written for it. Without 24/7 the file starts with the seconds from memory and ends with the event, so it may be short.
5. **If an event is kept longer than the 24/7 video**, its time is cut out without converting before the file is deleted. Locked video keeps the whole file.

### Consequences
- The settings come before the recorder (phase 21 before 13).
- The interface shows times, never files. Playback cuts parts out of the file while sending, as TNS does for its hourly files today.
