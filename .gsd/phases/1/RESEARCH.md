# Phase 1 Research: Backend TNS Rebrand & Cross-Platform Portability

> **Phase:** 1 — Backend TNS Rebrand & Cross-Platform Core Portability
> **Discovery Level:** 2 (Codebase audit + branding & platform compatibility mapping)
> **Date:** 2026-12-03

## Objective
1. Inventory all backend `viseron`/`Viseron`/`VISERON` references across `viseron/` (`232` files in `viseron/viseron/`, plus `pyproject.toml`, `setup.py`, `tests/`, `scripts/`) for clean rebranding to `tns`/`TNS`/`TNS_`.
2. Identify every Docker/Linux/POSIX-specific assumption preventing native Windows & Ubuntu execution.

## Branding Inventory (`viseron` -> `tns` / `TNS`)
- **Python Package & Build Config:**
  - `viseron/viseron/` -> rename directory to `viseron/tns/`
  - `viseron/setup.py`: `name="tns"`, `description="TNS - Self-hosted, local only NVR with object detection"`, `packages=["tns"]`
  - `viseron/pyproject.toml`: `src = ["tns", "tests", "scripts"]`, `include = ["tns/**/*.py", ...]`, `known-first-party = ["tns", "tests", "manager"]`
- **Python Symbols, Imports & Identifiers:**
  - Imports: `from viseron ...` / `import viseron...` -> `from tns ...` / `import tns...`
  - Core class & types: `class Viseron` -> `class TNS`, `ViseronError` -> `TNSError`, `ViseronData` -> `TNSData`, `VISERON_SIGNAL_*` -> `TNS_SIGNAL_*`, `VISERON_LOG_PATH` -> `TNS_LOG_PATH`
  - Env vars: `VISERON_*` -> `TNS_*` (`TNS_CONFIG_DIR`, `TNS_TEMP_DIR`, `TNS_SEGMENTS_DIR`, `TNS_LOG_FD`, `TNS_CUDA_SUPPORTED`, etc.)
  - Loggers & process names: `logging.getLogger("tns...")`, `tns.log`, `.tns`, `tns_` process prefixes in `kill_zombie_processes()`
  - Database & Integrations: `viseron` default PostgreSQL DB name -> `tns`; user-facing strings, MQTT/Home Assistant manufacturer/app identifiers -> `TNS`
  - Tests: `viseron/tests/` imports & fixtures updated to `tns` / `TNS`.
- **Frontend Inventory (targeted for Phase 4):**
  - `72` files in `viseron/frontend/` reference `Viseron` / `viseron-logo.svg` (including `index.html`, `manifest.json`, `UseTitle.tsx`, `Header.tsx`, `Drawer.tsx`, `Login.tsx`, `Onboarding.tsx`, `Loading.tsx`, `ErrorMessage.tsx`, `NoCamerasConfigured.tsx`, `Timelapse.tsx`).

## POSIX / Docker Blocker Inventory (Targeted in Plans 1.2–1.4)
1. **`tns/__main__.py`:** `signal.SIGHUP`, `signal.pause()`, `signal.SIGKILL` -> Windows `AttributeError`.
2. **`tns/const.py` & component `const.py`:** `/config`, `/tmp/viseron` (`/tmp/tns`), `/tmp/go2rtc.yaml`, `/tmp/timelapse_segments`, `/tmp/downloads`, `/segments`, `/dev/dri/renderD128`.
3. **`tns/helpers/child_process_context.py`:** Hardcoded `CHILD_PROCESS_START_METHOD = "forkserver"` -> Windows requires `"spawn"`.
4. **`tns/helpers/child_process_worker.py` & `tns/watchdog/process_watchdog.py`:** `os.setsid()`, `os.getpgid()`, `os.killpg()`, `signal.SIGKILL`.
5. **`tns/helpers/__init__.py`:** Top-level `import resource` & `/proc/self/fd`.
6. **`tns/components/darknet/__init__.py`:** Top-level `import pwd`.
7. **`tns/components/ffmpeg/frame_reader.py`:** `signal.SIGKILL`.

## Verification Strategy
- Wave 1 (Plan 1.1) validates that `tns` imports cleanly, `viseron` no longer exists as the package name, and `ruff check tns tests` has zero import/syntax errors.
- Wave 2–3 (Plans 1.2–1.4) verify Windows native import/startup/multiprocessing/path resolution via `pytest viseron/tests/test_cross_platform_native.py -v`.
