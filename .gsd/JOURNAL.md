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
