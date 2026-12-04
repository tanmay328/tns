---
updated: 2026-12-04T13:40:00+05:30
---

# Project State

## Current Position

**Milestone:** v1.0-native
**Phase:** 5.6 - Recording, Storage Directory & Playback Settings
**Status:** Paused cleanly after Wave 2 (Plans 5.6.1, 5.6.2, 5.6.3 complete & committed; resume at Plan 5.6.4 -> 5.6.5 -> 5.6.6 -> 5.6.7 -> gsd-verifier)
**Plan:** 5.6.4 (next up)

## Last Action

- Phase 5 (`5-1` through `5-5`) completed and independently verified (`gsd-verifier`: `10/10` must-haves PASS in `.gsd/phases/5/VERIFICATION.md`):
  - Wave 1 (`bf01c77`, `c743fac5`, `e463c636`): `SurveillanceGridMatrix` `4/8/16/32/48/64` in `Live.tsx`, backend `[Role.ADMIN, Role.WRITE]` playback RBAC + `access_requests` APIs, enhanced `Logs.tsx` filters & Live Refresh.
  - Wave 2 (`bf658705`, `46e44a29`, `f9ccd2f0`): Frontend `Super Admin` / `Live View + Playback` / `Live View Only` labels, `RequestAccessDialog`, `ApproveRequestDialog`, `Users` Access Requests tab, `Drawer` & `App` playback guards.
  - Wave 3 (`c7936d13`, `5605cf37`, `89eb9ad8`): Native `/api/v1/system/health` & `/api/v1/health`, `Health.tsx` dashboard, `Header.tsx` offline camera counter, full backend/frontend verification + `viseron/frontend/dist` build.

- **Post-Phase 5 Live Testing & Phase 5.5 Refinements:** Documented in `.gsd/POST_PHASE_5_CHANGES.md` (Windows native PostgreSQL `55432` / FFmpeg 9+ / HLS `init.mp4` / `fragmenter_process` fixes, restored default `Cameras.tsx`, `+ Add Camera` modal, `Edit Credentials` dialog, single-source `go2rtc` stream sync, native self-restart supervisor, unified single repo `[DECISION-008]`, single root `.gitignore`, and **Phase 5.5** multi-vendor **+ Add NVR / DVR** bulk import + channel probe + non-disruptive `nvr`/`go2rtc` hot-add).

## Next Steps

1. Continue live testing & user refinements (keep updating `.gsd/POST_PHASE_5_CHANGES.md` as changes are made).
2. When ready for packaging, run `/plan 6` (or `/research-phase 6`) — **must read `.gsd/POST_PHASE_5_CHANGES.md` alongside Phases 1–5** — to plan **Phase 6: Windows & Ubuntu Linux Installers** (`TNS-Surveillance-Setup.exe` and `tns-surveillance.deb` / `install.sh` + `systemd`).

## Active Decisions

| Decision | Choice | Made | Affects |
|----------|--------|------|---------|
| Workspace layout | **Single unified repo** (`tanmay328/tns` at root) containing `.gsd/`, rules, `assets/`, `installers/`, and `viseron/` app code (`viseron_old/` gitignored; supersedes dual-repo split) | 2026-12-04 | All phases |
| Replace Nginx natively | Serve `frontend/dist` and `/live` WS proxy directly from Tornado on port `8888` | 2026-12-03 | Phase 2, 4, 5 |
| Windows multiprocessing | Use `spawn` on `win32` and `forkserver` on POSIX via `child_process_context.py` | 2026-12-03 | Phase 1 |
| Native DB strategy | Support native local PostgreSQL 16 service (`tns` DB on dedicated default port `55432` to avoid host `5432` conflicts) + external `POSTGRES_DATABASE_URL` | 2026-12-04 | Phase 2, 5, 6 |
| TNS Rebrand | Backend `viseron` -> `tns`/`TNS` in Plan 1.1; Frontend `"TNS Surveillance"` + `assets/tns-logo.png` in Phase 4 | 2026-12-03 | Phase 1, 4, 5 |
| Default native AI detector | Keep `darknet` for legacy `.weights`/`.cfg`, but default native configs/installers to `yolo` (`yolov8n.pt`, auto-downloads via `ultralytics`) so missing Darknet weights never block `nvr` | 2026-12-04 | Phase 6 |
| Native binaries & URL paths | Bundle `go2rtc` in `<app>/bin` or `<CONFIG_DIR>/bin`; escape/normalize Windows paths in Tornado `/files` regexes (`4b23aaac`); percent-encode `@` (`%40`) in `go2rtc` RTSP URLs | 2026-12-04 | Phase 6 |

## Blockers

- None for Phase 1 execution.
- Host has global Python `3.15.0`; ML wheels in `viseron/requirements.txt` target Python `3.10–3.12` (provision a 3.11/3.12 venv for Phase 3/5).

## Concerns

- Renaming `viseron` -> `tns` touches ~232 backend files + `tests/`; Plan 1.1 must run AST/symbol-aware replacement and verify with `ruff` + `pytest` so zero broken imports remain.
- `SharedMemory` lifecycle on Windows (`mprt_monkeypatch.py`) must be tested explicitly in Phase 1.

## Session Context

- Brand logo saved at `assets/tns-logo.png`.
- Upstream source at `viseron/` (v3.7.x base, 72 frontend files + 232 backend files referencing `viseron`).
