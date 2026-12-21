# TNS Surveillance Native — Project Rules

> Canonical workflow rules live in [PROJECT_RULES.md](../../PROJECT_RULES.md). This file is the **single source of truth** for TNS-specific engineering rules across all IDEs (`AGENTS.md`, `GEMINI.md`, `CLAUDE.md`, `.cursor/rules/`, `.github/copilot-instructions.md`).

## 1. Repository & GSD Discipline
- Follow **SPEC -> PLAN -> EXECUTE -> VERIFY -> COMMIT** strictly.
- Before modifying code, verify `.gsd/SPEC.md` is `FINALIZED`, check `.gsd/STATE.md` for active phase/blockers/decisions, and **read the OS platform guide matching the current host**:
  - On **Linux**: read `.gsd/LINUX_GUIDE.md` (plus `.gsd/LINUX_VERIFICATION.md` before running tests or Phase 6 Linux packaging).
  - On **Windows**: read `.gsd/WINDOWS_GUIDE.md`.
  - When making cross-platform changes or running `/plan 6`: read **both** `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md`.
- Single unified Git repository at the workspace root (`tanmay328/tns`, `[DECISION-008]`): commit `.gsd/`, rule files, `assets/`, `scripts/`, and all edits inside `viseron/` together in the root repository. Only run `git commit` when explicitly requested by the user.
- Always run separate shell commands (never chain with `&&` or `||` — Windows PowerShell 5.1 compatibility).

## 2. Branding & Naming Rules
- **Frontend:** Display name is **"TNS Surveillance"** everywhere; brand logo comes from `assets/tns-logo.png` (converted/scaled into SVG/PNG/ICO assets replacing Viseron icons).
- **Backend:** Use `TNS` / `tns` across the Python package (`viseron/tns/`), symbols (`TNS` class, `TNS_SIGNAL_*`, `TNS_*` env vars), loggers (`tns.*`), paths (`TNS`, `tns.log`, `.tns`), database (`tns`), API/UI messages, MQTT/HA identifiers, and OS services (`tns`).
- Never reintroduce `Viseron` / `viseron` in newly written user-facing copy, UI strings, installer metadata, or default paths.

## 3. Cross-Platform Native Code Rules (Windows + Ubuntu)
- **No Docker / s6 / Nginx assumptions**: Never assume `/config`, `/tmp/viseron`, `/segments`, `/src/viseron/frontend`, `s6-setuidgid`, or an external Nginx container.
- **No unguarded POSIX APIs**: Guard or replace `signal.SIGHUP`, `signal.SIGKILL`, `signal.pause()`, `os.setsid()`, `os.getpgid()`, `os.killpg()`, `resource`, `pwd`, `grp`, and `fcntl` with `sys.platform == "win32"` cross-platform equivalents.
- **Multiprocessing safety**: Use `"spawn"` on Windows and `"forkserver"` on POSIX via `tns.helpers.child_process_context`; keep all worker payloads picklable.
- **Python style**: Adhere to `viseron/pyproject.toml` Ruff rules (`os.path` preferred over `pathlib` per Ruff `PTH` ignore, Google-style docstrings, type annotations).

## 4. UI & Installer Synchronization
- Frontend edits happen in `viseron/frontend/src/` (React 19 + TypeScript + MUI v7 + Zustand + TanStack Query). When frontend code changes, verify with `npm run lint`, `npm run test`, and `npm run build` (`dist/` is gitignored and served by Tornado).
- Once Phase 6 packaging directories (`installers/windows/`, `installers/ubuntu/`, or Electron packaging configs) exist, keep both OS installers and `.gsd/REQUIREMENTS.md` in sync for any dependency or service lifecycle change.

## 5. Native Runtime & Packaging Invariants (Empirically Verified)
- **Dedicated Managed PostgreSQL Port (`55432`)**: TNS's managed local PostgreSQL cluster defaults to port `55432` (`DEFAULT_PG_PORT = 55432` in `viseron/tns/components/storage/const.py`) so it never collides with an existing host PostgreSQL service on `5432`. External `POSTGRES_DATABASE_URL` strings without an explicit port still default to `5432`.
- **Bundled `go2rtc` Binary**: Installers and local setups must place `go2rtc` (`go2rtc.exe` / `go2rtc`) in an auto-discovered binary folder (`<venv>/Scripts`, `tns/bin`, `<CONFIG_DIR>/bin`, or `PATH`) or set `TNS_GO2RTC_BIN`.
- **Windows Path Escaping in Tornado Routes**: Any filesystem path passed into a Tornado URL regex or redirect (e.g., `/files` routes in `storage/tier_handler.py` and redirects in `webserver/tiered_file_handler.py`) MUST convert `\` to `/` and escape the path prefix (`re.escape(...)`) so `C:\Users\...` never throws `re.error: incomplete escape \U`. Always build API `/files` URLs with `to_files_url(subpath, path)` (`tns.helpers.platform`) so Windows paths serialize as `/files/C:/...` instead of `/filesC:\...`, and roll back partial tier dictionaries if camera setup fails.
- **FFmpeg HLS `init.mp4` Placement (OS-specific)**: In `ffmpeg/stream.py`, pass full path `<temp_segments_folder>/init.mp4` to `-hls_fmp4_init_filename` on **Windows**, and relative `"init.mp4"` on **POSIX/Linux** (avoids double-prefixing `ENOENT` on Linux FFmpeg 8.1+).
- **Avoid `psutil.Process.open_files()` on Windows FFmpeg Pipes**: `fragmenter_process.py` uses `index.m3u8` membership as the fast path to avoid ~55s `psutil.Process.open_files()` stalls on Windows named pipes (`_get_open_files()` remains only as a non-`.m4s` fallback; stored segments are standalone `.mp4` files per Item 27).
- **Orphaned `go2rtc` Cleanup**: `Go2RTC.start()` terminates any stale `go2rtc` process holding TNS's `GO2RTC_CONFIG` before starting a new instance so stale configs never squat on port `1984`.
- **Default Native Object Detector (`yolo` over `darknet`)**: Keep `darknet` supported for legacy `.weights`/`.cfg`/OpenVINO parity, but default native configs, starter templates, and installer examples to **`yolo` (Ultralytics `yolov8n.pt`, auto-downloading)** rather than `darknet` (which requires manual weights).
- **RTSP Special Characters in `go2rtc`**: When generating or documenting `go2rtc: streams:` RTSP URLs, percent-encode reserved characters in credentials (e.g., `@` -> `%40`).
- **FFmpeg 8/9+ Compatibility**: Never pass the removed `-vsync` flag in `CAMERA_INPUT_ARGS` (breaks FFmpeg 8/9+ on Windows with `Unrecognized option 'vsync'`). Keep default FFmpeg arguments compatible across Ubuntu 22.04 (FFmpeg 4.4), Ubuntu 24.04 (FFmpeg 6.1), and Windows FFmpeg 7–9+.

## 6. Commercial VMS / Zero-Hardcoding & Component-Isolation Rule (MANDATORY)

TNS Surveillance is built as **commercial, production-grade VMS/NVR software** (CP Plus, Hikvision, Dahua, Axis standard). Every task, feature, bug fix, API, config schema, migration, UI screen, test, and installer change MUST follow these rules without exception:

- **Zero Camera / Vendor / Environment Hardcoding**:
  - Never hardcode camera IDs, display names, channel numbers, fixed channel counts (e.g., assuming 1, 4, 16, or 32 cameras), IP addresses, subnets, RTSP/HTTP URLs, credentials, vendor-specific quirks as global assumptions, or developer-machine paths into runtime code, defaults, migrations, UI layouts, or installers.
  - Drive all behavior from user configuration, runtime discovery, and capability/domain registries. Put any vendor-specific handling (CP Plus, Hikvision, Dahua, Uniview, Axis, generic ONVIF/RTSP) inside explicit preset/adapter modules with generic fallbacks.
  - Use synthetic/mock fixtures in tests — never depend on real customer/developer cameras being online.
- **Dynamic Add / Remove / Lifecycle Safety (`0`, `1`, or `N` Cameras)**:
  - Every backend loop, worker, API, storage path, `go2rtc` stream, file watcher, cache, database query, and frontend view MUST handle `0` cameras, `1` camera, and arbitrary `N` cameras cleanly.
  - Hot-adding, editing, disabling, retrying, or removing any camera or NVR at runtime MUST NOT require an app restart, leave orphaned processes/threads/watchers/sockets/DB rows/temp files, or interrupt or corrupt any other camera.
  - **Fault Isolation**: One offline, misconfigured, slow, or unsupported camera MUST fail gracefully on its own and never crash the server, stall healthy cameras, or block startup/shutdown.
- **Strict Component Isolation & Forward Compatibility**:
  - Never assume any optional component, domain, detector, or accelerator is enabled or disabled (across all 25 backend components, 8 domains, and any future user-added components).
  - Never overwrite, break, mutate, or conflict with config keys, database schemas/migrations, API routes, event/data-stream topics, storage folders, ports, or UI state belonging to preexisting or future user-enabled components.
  - Gate optional features behind explicit opt-in defaults, capability/registry checks, and namespaced keys/paths. Degrade gracefully when optional Python packages, binaries, or hardware accelerators (CUDA/OpenVINO/VA-API/EdgeTPU/Hailo) are absent.
- **Clean-Install & Multi-Customer Portability**:
  - Fresh installs on any Windows or Ubuntu machine must boot cleanly with zero pre-populated cameras, sensible empty states, validated user input, backward-compatible migrations, and safe defaults.
- **Pre-Completion Self-Check (Every Task)**:
  Before reporting a task done, confirm: (1) no hardcoded camera/vendor/IP/path/count assumptions, (2) works for `0` / `1` / `N` cameras and hot add/remove, (3) one failing camera cannot affect others, (4) does not conflict with existing or future user-enabled components, and (5) degrades cleanly on fresh installs / missing optional hardware.

## OS Platform Guides Sync Rule (MANDATORY)

Every code, config, component, dependency, API, UI, or runtime change (fixes, UI tweaks, new endpoints, behavior changes, new binaries/packages) MUST update **both** OS platform guides in the same turn/commit:
1. `.gsd/LINUX_GUIDE.md` — keep Linux setup, paths, dependencies, components matrix, features, env vars, testing notes, and Section 8 Linux Change History current.
2. `.gsd/WINDOWS_GUIDE.md` — keep Windows setup, paths, dependencies, components matrix, features, env vars, testing notes, and Section 7 Windows Change History current.

Update `.gsd/DEBUG.md` when resolving cross-OS bugs. Phase 6 reads both OS guides plus `.gsd/LINUX_VERIFICATION.md`. Never finish a change without updating them.
