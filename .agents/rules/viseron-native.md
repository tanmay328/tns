# TNS Surveillance Native — Project Rules

> Canonical methodology lives in [PROJECT_RULES.md](../../PROJECT_RULES.md). These rules bind all agent sessions working on the **TNS Surveillance** project.

## 1. Repository & GSD Discipline
- Follow **SPEC -> PLAN -> EXECUTE -> VERIFY -> COMMIT** strictly.
- Before modifying code, verify `.gsd/SPEC.md` is `FINALIZED`, check `.gsd/STATE.md` for active phase/blockers/decisions, and **read the OS platform guide matching the current host**:
  - On **Linux**: read `.gsd/LINUX_GUIDE.md` (plus `.gsd/LINUX_VERIFICATION.md` before running tests or Phase 6 Linux packaging).
  - On **Windows**: read `.gsd/WINDOWS_GUIDE.md`.
  - When making cross-platform changes or running `/plan 6`: read **both** `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md`.
- Single unified Git repository at workspace root (`c:\Users\ACER\Desktop\tns` -> `tanmay328/tns`): commit `.gsd/`, `PROJECT_RULES.md`, `.gemini/`, `assets/`, `native/`, `installers/`, AND all backend/frontend source edits inside `viseron/` together in the root repository (`viseron/.git` was removed per `[DECISION-008]`; `viseron_old/` is ignored in `.gitignore`).
- Always run separate shell commands (never chain with `&&` or `||` — Windows PowerShell 5.1 compatibility).

## 2. Branding & Naming Rules
- **Frontend:** Display name is **"TNS Surveillance"** everywhere; brand logo comes from `assets/tns-logo.png` (converted/scaled into SVG/PNG/ICO assets replacing `viseron-logo.svg` and Viseron icons).
- **Backend:** Replace `Viseron` / `viseron` with `TNS` / `tns` across Python package (`viseron/tns/`), symbols (`TNS` class, `TNS_SIGNAL_*`, `TNS_*` env vars), loggers (`tns.*`), paths (`TNS`, `tns.log`, `.tns`), database (`tns`), API/user strings, and Windows/systemd services (`tns`).
- Never reintroduce `Viseron` / `viseron` in newly written user-facing copy, UI strings, installer metadata, or default paths.

## 3. Cross-Platform Native Code Rules (Windows + Ubuntu)
- **No Docker / s6 / Nginx assumptions**: Never assume `/config`, `/tmp/viseron`, `/segments`, `/src/viseron/frontend`, `s6-setuidgid`, or an external Nginx container.
- **No unguarded POSIX APIs**: Guard or replace `signal.SIGHUP`, `signal.SIGKILL`, `signal.pause()`, `os.setsid()`, `os.getpgid()`, `os.killpg()`, `resource`, `pwd`, `grp`, and `fcntl` with `sys.platform == "win32"` cross-platform equivalents.
- **Multiprocessing safety**: Use `"spawn"` on Windows and `"forkserver"` on POSIX via `tns.helpers.child_process_context`; keep all worker payloads picklable.
- **Python style**: Adhere to `viseron/pyproject.toml` Ruff rules (`os.path` preferred over `pathlib` per Ruff `PTH` ignore, Google-style docstrings, type annotations).

## 4. UI & Installer Synchronization
- Frontend edits happen in `viseron/frontend/src/` (React 19 + TypeScript + MUI v7 + Zustand + TanStack Query). Verify with `npm run lint`, `npm run test`, and `npm run build`.
- Any dependency or service lifecycle change must update both `installers/windows/` and `installers/ubuntu/` specifications/scripts and `.gsd/REQUIREMENTS.md`.

## 5. Native Runtime & Packaging Invariants (Empirically Verified)
- **Dedicated Managed PostgreSQL Port (`55432`)**: TNS's managed local PostgreSQL cluster defaults to port `55432` (`DEFAULT_PG_PORT = 55432` in `tns/components/storage/const.py`) so it never collides with an existing host PostgreSQL service on `5432`. External `POSTGRES_DATABASE_URL` strings without an explicit port still default to `5432`.
- **Bundled `go2rtc` Binary**: Installers (Windows & Ubuntu) and local setups must place `go2rtc` (`go2rtc.exe` / `go2rtc`) in an auto-discovered binary folder (`<app>/bin`, `native/bin`, or `<CONFIG_DIR>/bin`) or set `TNS_GO2RTC_BIN`. Never assume `go2rtc` lives in `viseron/server/bin/`.
- **Windows Path Escaping in Tornado Routes**: Any filesystem path passed into a Tornado URL regex or redirect (e.g., `/files` routes in `storage/tier_handler.py` and redirects in `webserver/tiered_file_handler.py`) MUST convert `\` to `/` and escape the path prefix (`re.escape(...)`) so `C:\Users\...` never throws `re.error: incomplete escape \U`. Always build API `/files` URLs with `to_files_url(subpath, path)` (`tns.helpers.platform`) so Windows paths serialize as `/files/C:/...` instead of `/filesC:\...`, and roll back partial tier dictionaries if camera setup fails.
- **FFmpeg HLS `init.mp4` Placement**: Always pass `-hls_fmp4_init_filename <temp_segments_folder>/init.mp4` in `ffmpeg/stream.py` so Windows FFmpeg writes `init.mp4` into the camera temp segments folder rather than the working directory.
- **Avoid `psutil.Process.open_files()` on Windows FFmpeg Pipes**: `fragmenter_process.py` uses `index.m3u8` membership to select completed `.m4s` segments instead of scanning `ffmpeg.exe` handles with `psutil.Process.open_files()` (which stalls ~55s on Windows named pipes and causes HLS segments & `init.mp4` to age out before moving).
- **Orphaned `go2rtc` Cleanup**: `Go2RTC.start()` terminates any stale `go2rtc` process holding TNS's `GO2RTC_CONFIG` before starting a new instance so stale configs never squat on port `1984`.
- **Default Native Object Detector (`yolo` over `darknet`)**: Keep `darknet` supported for legacy `.weights`/`.cfg`/OpenVINO parity, but default native configs, starter templates, and installer examples to **`yolo` (Ultralytics `yolov8n.pt`, auto-downloading)** rather than `darknet` (which previously relied on Docker-bundled `/detectors/models/darknet/default.weights` and blocks `nvr` startup when weights are absent).
- **RTSP Special Characters in `go2rtc`**: When generating or documenting `go2rtc: streams:` RTSP URLs, percent-encode reserved characters in credentials (e.g., `@` -> `%40`).
- **FFmpeg 8/9+ Compatibility**: Never pass the removed `-vsync` flag in `CAMERA_INPUT_ARGS` (breaks FFmpeg 8/9+ on Windows with `Unrecognized option 'vsync'`). Keep default FFmpeg arguments compatible across Ubuntu 22.04 (FFmpeg 4.4), Ubuntu 24.04 (FFmpeg 6.1), and Windows FFmpeg 7–9+.

## Changelog & OS Platform Guides Sync Rule (MANDATORY)

Every code, config, component, dependency, API, UI, or runtime change made after Phase 5 (fixes, UI tweaks, new endpoints, behavior changes, new binaries/packages) MUST update **all three** GSD documents in the same turn/commit:
1. `.gsd/POST_PHASE_5_CHANGES.md` — commit hash, files, why, and any Phase 6 installer implications.
2. `.gsd/LINUX_GUIDE.md` — keep Linux setup, paths, dependencies, components matrix, features, env vars, testing notes, and the Section 7 Linux Change History current.
3. `.gsd/WINDOWS_GUIDE.md` — keep Windows setup, paths, dependencies, components matrix, features, env vars, testing notes, and the Section 7 Windows Change History current.

Phase 6 reads all three files (plus `.gsd/LINUX_VERIFICATION.md`). Never finish a change without updating them.
