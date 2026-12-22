# JOURNAL.md — Project History

## 2026-12-03 — Project Initialized, Phases 1–2 Complete
- Cloned Viseron v3.7.x base into `viseron/`, saved `assets/tns-logo.png`, configured GSD governance.
- Completed Phase 1 (`viseron` -> `tns`/`TNS` rebrand, `platform.py`, `spawn`/`forkserver` multiprocessing) and Phase 2 (native Tornado `:8888`, `/live` WS proxy, `go2rtc` `:1984`, PostgreSQL 16 bootstrap).

## 2026-12-04 to 2026-12-10 — Phases 3–5.9 & Unified Repo Complete
- Unified `tanmay328/tns` repository (`[DECISION-008]`), set dedicated managed PostgreSQL port `55432`, and added OS platform guides (`WINDOWS_GUIDE.md`, `LINUX_GUIDE.md`, `DEBUG.md`).
- Completed Phase 3 (25 components + 8 domains native parity), Phase 4 (`"TNS Surveillance"` frontend + Components UI), Phase 5 (Live 4–64 Grid Matrix, 3-tier RBAC, Logs, Health), Phase 5.5 (Multi-Vendor NVR/DVR bulk import & non-disruptive hot-add), Phase 5.6 (Recording & Storage settings + 7 modes), Phases 5.7–5.8 (LAN ONVIF WS-Discovery, Stream-Through-ONVIF, OSD names), and Phase 5.9 (Option C View-First Smart Idle, in-process threads, lazy DB pools, zero-burst `<canvas>` cache) + stabilization Items 38–45.

## 2026-12-11 — Roadmap Locked & GSD Cleanup (`5.10 -> 5.11 -> Linux Gate -> 6`)
- Finalized sequence and architecture decisions (`[DECISION-009]`–`[DECISION-012]`): Phase 5.10 (Recording Audit), Phase 5.11 (Per-user granular RBAC checkboxes on top of 3 base roles), Ubuntu Linux verification gate, and Phase 6 (Electron desktop app + 100% offline CUDA-ready `.exe` & `.deb`/`.AppImage` bundles).
- Consolidated documentation: removed redundant `POST_PHASE_5_CHANGES.md` and cleaned stale Phase 1 entries across `STATE.md`, `TODO.md`, `SPEC.md`, `REQUIREMENTS.md`, `ARCHITECTURE.md`, and `STACK.md`.

## 2026-12-14 → 2026-12-15 — Phase 5.10 Complete + Fresh Clone Bootstrap
- Completed Phase 5.10 verification (`phases/5.10/VERIFICATION.md`); dual-OS guides and DEBUG index synced.
- Committed fresh-clone / dual-OS bootstrap (`b26a3bb`): machine-agnostic paths, `scripts/setup-windows.ps1` / `setup-linux.sh`, `requirements_native.txt`, container-only `/config` heuristics; removed duplicate client/server trees (`d2bc6d5`).

## Session: 2026-12-15 → 2026-12-17 — Phase 5.12 Analytics / Tripwire / Compute

### Objective
Ship analytics event recording + tripwire UX + Compute & Accelerators, then document for cross-IDE handoff.

### Accomplished
- Analytics (trespass / people counter / LPR) off-by-default; event clips under `event_clips/{kind}/<camera>/`; Alembic trigger enums.
- Tripwire runtime + `AnalyticsConfigCard` draw on per-camera overrides using `GET .../snapshot?hd=1`.
- Fixed Person-overlay bug: clean cache path excludes `object_detector` annotated stills; HD grab seeds clean cache + memory fallback.
- Compute & Accelerators tab; prefs in recording store (`DECISION-013`); legacy YAML `compute:` migrated/stripped.
- Recordings Clips/Snapshots toggle/grid + Trespassing / People Counter / License Plate filters.
- `/settings` redirects to `/settings/recording`; settings index hub removed.
- Reverted folder-rename-by-display-name (`DECISION-015`).
- Ops: multi-instance `WinError 10048` → safe mode; ONVIF `GetStreamUri` timeout classified non-fatal.
- Removed debug instrumentation; wrote `.gsd/phases/5.12/HANDOFF.md` + synced STATE/ROADMAP/guides/DEBUG/DECISIONS.

### Verification
- [x] Live HD clean-snapshot path exercised during debug (Person boxes gone when cache clean).
- [x] Unit/Vitest files added for compute/analytics/tripwire/snapshots.
- [ ] Formal Phase 5.12 commit + full pytest/Vitest/Linux gate package.
- [ ] Frontend `dist/` production rebuild for Tornado-only serve.

### Paused Because
GSD catch-up requested so another IDE AI can resume; Phase 5.12 code still uncommitted on `win`.

### Handoff Notes
Start at `.gsd/phases/5.12/HANDOFF.md`. Next planned product phase is **5.11 Granular RBAC** (not analytics). Commit 5.12 when the user asks.
