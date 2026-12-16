---
updated: 2026-12-15T10:40:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Completed Through:** Phase 5.10 (6/6 plans complete; 198/198 Phase 5.9/5.10 backend pytest tests + 332/332 frontend Vitest tests + Ruff/ESLint/tsc/Vite build PASS) + Post-Phase 5 Items 38–67
**Active Phase:** **Phase 5.11** — Granular Per-User Role-Based Access Control (RBAC) (Ready for `/plan 5.11`)
**Next Phase:** Phase 5.11 — Granular Per-User RBAC
**Sequence:** `Phase 5.10 (Complete) -> Phase 5.11 (Granular RBAC) -> Linux Verification Gate -> Phase 6 (Electron Offline Installers)`

## Completed Phases Summary

- **Phases 1–4:** Backend rebrand (`viseron` -> `tns`/`TNS`), cross-platform multiprocessing (`spawn`/`forkserver`) & path/signal guards, native Tornado `:8888` + `go2rtc` `:1984` + managed PostgreSQL `55432`, all 25 backend components + 8 domains, `"TNS Surveillance"` frontend rebrand (`assets/tns-logo.png`), and `/components` explorer.
- **Phase 5:** `4/8/16/32/48/64` Live Grid Matrix, 3-tier RBAC + Access Requests, Enhanced Logs, and `/settings/health` monitoring.
- **Phases 5.5–5.8:** Multi-vendor NVR/DVR presets + non-disruptive hot-add, **Settings -> Recording & Storage** (7 recording modes, folder picker, hourly `.mp4` compactor, 4-format download), LAN ONVIF WS-Discovery, Stream-Through-ONVIF, exclusive ONVIF mode, and `GetOSDs` channel names.
- **Phase 5.9 & Items 38–67:** Lazy SQLAlchemy pools (`get_engine`/`get_worker_engine`), in-process `FragmenterThreadPoolWorker` & `frame_reader`, `acquire_host_slot(3)` RTSP throttle, Option C View-First Smart Idle (`Off` by default, `<1s` 17-channel boot), browser `<canvas>` JPEG cache, compact 16:9 dark camera card unification, virtual fMP4 HLS playback for compacted MP4s, MSE watchdog, ONVIF stream encoder, and auto-retry live overlays.
- **Phase 5.10:** Global FFmpeg hwaccel probe (`cuda -> d3d11va/vaapi -> cpu`) + single-camera-trips-all CPU fallback, `-skip_frame nokey` + `>2.8s` long-GOP hot-swap + `scale=640:-2`, interval-aware compacted hourly `.mp4` retention + `Fragmenter` `-f concat` fallback + sub-range 4-format downloads, async 2-worker `<=640px` thumbnails + `20s`/`15s` continuous event coalescing + `2s` WS throttling, shared per-host ONVIF `PullMessages` motion (`mog2` auto-fallback, `<100ms` empty-queue NVR wakeup, demand-gated `frame_reader`), Windows `AMD64`/`ARM64` PyTorch markers + offline `TNS_MODELS_DIR` `yolov8n.pt` + 3-tier `CUDA/OpenVINO/CPU` YOLO, `/api/v1/system/health` hardware/decoder telemetry, Health/Settings UI guardrails, and 7-mode e2e matrix verification (`test_recording_7modes_e2e.py`).

## Next Steps

1. **Fresh clone → fresh startup (Win + Linux):** Bootstrap via `README.md` / `scripts/setup-windows.ps1` / `scripts/setup-linux.sh`; Docker path heuristics gated to `is_container()` only. On each OS: empty config dir → `npm run dev` → add cameras + custom storage → restart smoke.
2. **Plan Phase 5.11 (`/plan 5.11`) — Granular Per-User RBAC** (Phase 5.10 verified `PASS` `18/18` must-haves in `.gsd/phases/5.10/VERIFICATION.md`): Keep the 3 base roles (`admin`/`write`/`read`) as presets and add customizable per-user permission checkboxes scoped to `assigned_cameras` across API, WebSockets, and UI.
3. **Linux Verification Gate:** Run `.gsd/LINUX_VERIFICATION.md` (including VA-API `/dev/dri/renderD128` and Phase 5.10 suites).
4. **Phase 6 — Electron Offline Installers:** Build 100% offline Windows (`.exe`) and Ubuntu (`.deb`/`.AppImage`) Electron packages bundling portable Python 3.12, CUDA PyTorch wheels, `yolov8n.pt`, PostgreSQL 16, FFmpeg, `go2rtc`, and `frontend/dist/`.

## Active Decisions

| Decision | Choice | Made | Affects |
|----------|--------|------|---------|
| Workspace layout | Unified single repo (`tanmay328/tns`) (`[DECISION-008]`) | 2026-12-04 | All phases |
| Native serving & DB | Tornado `:8888` + `go2rtc` `:1984` + managed PostgreSQL `55432` | 2026-12-04 | Runtime & Phase 6 |
| Multiprocessing | `spawn` on Windows, `forkserver` on POSIX (`child_process_context.py`); in-process threads for `Fragmenter` & `frame_reader` | 2026-12-10 | Core runtime |
| Default AI & Idle | `yolo` (`yolov8n.pt`, tiered `CUDA -> OpenVINO -> bounded CPU`) over `darknet`; Option C View-First Smart Idle (`Off` by default); ONVIF-first motion (`PullMessages` -> `mog2` auto-fallback) & global all-camera hwaccel fallback | 2026-12-14 | Phase 5.10, 6 |
| Granular RBAC | 3 fixed base roles + per-user permission checkboxes scoped to `assigned_cameras` (`[DECISION-010]`) | 2026-12-11 | Phase 5.11 |
| Installable Software | Electron + Electron-managed backend + 100% offline Windows `.exe` & Ubuntu `.deb`/`.AppImage` with CUDA PyTorch & `yolov8n.pt` (`[DECISION-011]`) | 2026-12-11 | Phase 6 |
| GSD Documentation | Consolidated changelog into `WINDOWS_GUIDE.md`, `LINUX_GUIDE.md`, and `DEBUG.md` (`[DECISION-012]`) | 2026-12-11 | All sessions |

## Open Concerns

- **Linux Test Verification Pending (`.gsd/LINUX_VERIFICATION.md`):** Full Windows `pytest` run (`task-380`) had `47 failed, 5 errors` (`40` Linux-only/Windows-lock/POSIX-path tests + `7` isolated host/CRT/timing/filter items plus `2` ignored collection files `test_migrations.py`, `test_hailo_process.py`). Must run and pass on Ubuntu Linux before Phase 6 packaging.
- **Native Python Version:** Pin Python `3.12` (`.venv` and Phase 6 portable bundles) because ML/ONNX/PyTorch wheels do not target host Python `3.15`.
