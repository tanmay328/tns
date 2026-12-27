# CLAUDE.md — TNS Surveillance

> **This file is the single canonical source for TNS engineering rules.** The only other docs you read are in `.gsd/`: [`.gsd/ARCHITECTURE.md`](.gsd/ARCHITECTURE.md) (system map + "where to change X"), [`.gsd/STATE.md`](.gsd/STATE.md) (active phase/blockers), and the host OS guide. The former per-IDE rule mirrors (`AGENTS.md`, `PROJECT_RULES.md`, `.agents/rules/viseron-native.md`, `.github/`, `.cursor/`) were removed to stop rule drift; the Gemini entry files (`GEMINI.md`, `.gemini/`) now point here too.
>
> **Before planning or editing:** always read `.gsd/STATE.md` (active phase/blockers) — it's short. **Read the host OS guide only when the task needs it** — setup/bootstrap, packaging, dependencies, OS-specific behavior, ports/paths, or debugging: `.gsd/WINDOWS_GUIDE.md` (Windows) or `.gsd/LINUX_GUIDE.md` + `.gsd/LINUX_VERIFICATION.md` (Linux); read both for cross-platform work. The must-know-every-session essentials (shell discipline, zero-hardcoding, native invariants) are in this file, so a routine code edit does **not** require reading the full guide. You must still **append a change-history entry** to both guides for every runtime/code change (see Hard conventions) — appending at the top needs no full read.

## What this is

**TNS Surveillance** is commercial, production-grade VMS/NVR software (the bar is CP Plus, Hikvision, Dahua, Axis) — a native **Windows 10/11 + Ubuntu** fork of Viseron with **zero Docker, s6-overlay, or Nginx**. One Tornado process on `:8888` serves the built React UI, REST APIs, WebSocket, and an authenticated live proxy, and supervises managed **PostgreSQL 16** (`:55432`) and **go2rtc** (`:1984`). The goal is a drop-in replacement for commercial VMS where the operator never has to leave the app — including camera-side configuration.

## Non-Negotiable Rules (Commercial VMS / Zero-Hardcoding & Component Isolation — MANDATORY)

TNS is **commercial, production-grade VMS/NVR software** (the bar is CP Plus, Hikvision, Dahua, Axis). Every task, feature, bug fix, API, config schema, migration, UI screen, test, and installer change follows these without exception:

1. **Zero Hardcoding** — never hardcode camera IDs/display names/channel numbers/fixed counts (e.g. assuming 1/4/16/32), IPs, subnets, RTSP/HTTP URLs, credentials, vendor quirks as global logic, or developer-machine paths — in runtime code, defaults, migrations, UI, or installers. Drive behavior from user config, runtime discovery, and capability/domain registries; put vendor-specific handling (CP Plus, Hikvision, Dahua, Uniview, Axis, generic ONVIF/RTSP) in explicit preset/adapter modules with generic fallbacks. Tests use synthetic/mock fixtures — never a real camera being online.
2. **Dynamic `0`/`1`/`N` Lifecycle** — every backend loop, worker, API, storage path, `go2rtc` stream, file watcher, cache, DB query, and UI view handles 0, 1, or arbitrary N cameras cleanly. Runtime hot-add / edit / disable / retry / remove must work with no restart, no orphaned processes/threads/watchers/sockets/DB rows/temp files, and no disruption to other cameras.
3. **Fault Isolation** — one offline/misconfigured/slow/unsupported camera fails gracefully on its own and never crashes the server, stalls healthy cameras, or blocks startup/shutdown.
4. **Strict Component Isolation & Forward Compatibility** — never conflict with, overwrite, break, or assume the enabled/disabled state of any of the 25 backend components, 8 domains, optional accelerators, or future user-enabled components. Gate optional features behind opt-in defaults, capability/registry checks, and namespaced keys/paths; degrade gracefully when optional packages/binaries/accelerators (CUDA/OpenVINO/VA-API/EdgeTPU/Hailo) are absent.
5. **Clean-Install Portability** — fresh installs on any customer Windows/Ubuntu machine boot cleanly with zero pre-populated cameras, clear empty states, validated inputs, and backward-compatible migrations.

**Pre-completion self-check (every task):** before reporting done, confirm (1) no hardcoded camera/vendor/IP/path/count assumptions, (2) works for 0/1/N cameras and hot add/remove, (3) one failing camera can't affect others, (4) no conflict with existing or future user-enabled components, (5) degrades cleanly on fresh installs / missing optional hardware.

## Hard conventions

- **PowerShell 5.1 shell** — never chain commands with `&&` or `||`; use separate commands or `;`. Git Bash is also available for POSIX scripts.
- **Branding** — "TNS" / "TNS Surveillance" everywhere user-facing. The upstream name is Viseron; do not surface it.
- **OS-guide sync is mandatory** — every code/component/dependency/API/UI/runtime change updates **both** `.gsd/WINDOWS_GUIDE.md` (§7 change history) **and** `.gsd/LINUX_GUIDE.md` (§8), in the same change. Bug fixes also touch `.gsd/DEBUG.md`. Add each new entry at the **top** of the change-history section.
- **Change-history cap (12)** — the two OS guides keep only the newest **12** change-history Items so the session-loaded guides stay lean. After adding an entry, run `npm run changelog:rotate` (`scripts/rotate-changelog.mjs`) to push older Items into `.gsd/CHANGELOG_ARCHIVE.md`. It's deterministic and idempotent (a no-op at ≤12); never hand-trim or hand-move entries.
- **Rebuild the frontend** — after any `viseron/frontend/src` change, rebuild `viseron/frontend/dist/` (Tornado serves the built bundle, not a dev server, in production).
- **No comments unless the "why" is non-obvious.** No new `.md` planning/analysis files unless asked.

## Cross-platform native invariants (Windows + Ubuntu)

- **No Docker / s6 / Nginx assumptions** — never assume `/config`, `/tmp/viseron`, `/segments`, `s6-setuidgid`, or an external Nginx container.
- **Guard POSIX APIs** with `sys.platform == "win32"`: `signal.SIGHUP/SIGKILL/pause`, `os.setsid/getpgid/killpg`, `resource`, `pwd`, `grp`, `fcntl`. Multiprocessing uses `"spawn"` on Windows / `"forkserver"` on POSIX via `tns.helpers.child_process_context`; worker payloads stay picklable. Ruff `PTH` ignore — prefer `os.path` over `pathlib`.
- **Managed PostgreSQL** defaults to port `55432` (`DEFAULT_PG_PORT`, `storage/const.py`) so it never collides with a host `5432`.
- **Bundled `go2rtc`** must be auto-discoverable (`<venv>/Scripts`, `tns/bin`, `<CONFIG_DIR>/bin`, `PATH`) or set `TNS_GO2RTC_BIN`; stale `go2rtc` on `:1984` is terminated on start.
- **Windows path escaping in Tornado routes** — convert `\`→`/` and `re.escape(...)` any filesystem path in a URL regex/redirect; build `/files` URLs with `to_files_url()` (`helpers/platform.py`).
- **FFmpeg** — pass full `<segments>/init.mp4` to `-hls_fmp4_init_filename` on Windows, relative `"init.mp4"` on POSIX; never pass the removed `-vsync` flag (breaks FFmpeg 8/9+). Avoid `psutil.Process.open_files()` on Windows FFmpeg pipes.
- **Default object detector** is `yolo` (Ultralytics, auto-downloading), not `darknet`. Percent-encode reserved chars in `go2rtc` RTSP creds (`@`→`%40`).

## Layout

```
viseron/tns/                     Backend (Python, ~313 files)
  __main__.py / __init__.py      Entrypoint + built-in supervisor (exit 100 = restart unless TNS_NO_SUPERVISOR=1)
  reload.py                      Non-disruptive per-camera reload
  helpers/                       platform.py (OS paths), recording_config.py (presets/tiers/schedule), __init__.py (cv2 draw helpers)
  components/                    25 components (see below)
  domains/                       8 domains: camera, nvr, object_detector, motion_detector,
                                 face_recognition, image_classification, license_plate_recognition, post_processor
  components/webserver/api/v1/   REST endpoints (recordings, cameras, onvif, hls, events, tune, …)
viseron/frontend/src/            React 19 + TS + Vite + MUI v7 + Zustand + TanStack Query (~310 files)
  pages/ components/ stores/ lib/api/ hooks/
viseron/tests/                   Backend pytest (~170 test files)
.gsd/                            GSD methodology: STATE, ARCHITECTURE, OS guides, DEBUG, phases/, templates/
.agents/ .agent/                 GSD skills, agents, workflows (the dev methodology toolkit — in use)
scripts/dev.mjs                  Dev launcher          .claude/launch.json   preview_start config (name: tns-dev, port 8888)
```

**Components (`viseron/tns/components/`):** ffmpeg, gstreamer, go2rtc, nvr, webserver, storage, data_stream, logger, registry, onvif, mqtt, webhook, discord, gotify, telegram, yolo, darknet, edgetpu, hailo, deepstack, codeprojectai, compreface, dlib, fastalpr, mog2, background_subtractor.

## Run / build / test

```powershell
npm run dev
```
Launches Tornado `:8888` + go2rtc `:1984` + managed PostgreSQL `:55432`. In this session use the built-in browser `preview_start` (name `tns-dev`) instead.

```powershell
cd viseron\frontend; npm run build
```
Rebuilds `dist/` — required after any frontend source change.

```powershell
cd viseron; ..\.venv\Scripts\pytest.exe tests\path\to\test_x.py -q
```
Backend tests. Run from `viseron/` so the `tns` package resolves. `pytest` needs a live PostgreSQL (DatabaseJanitor) — slow (~15-50s per file); background long runs.

**Runtime data (this dev machine):** config + recordings under `C:\Users\ACER\Desktop\tns recordings\`; logs at `%LOCALAPPDATA%\TNS\config\tns.log` (absolute: `C:\Users\ACER\AppData\Local\TNS\config\tns.log`). These paths are machine-specific — never hardcode them in product code.

## Gotchas learned

- **YOLO on this box** — `helpers/accelerators.py` auto-picks the best device; here that is OpenVINO on the Iris Xe iGPU (`xpu:0`, ~19 ms/frame 1080p yolov8n) vs torch CPU ~86 ms (OpenVINO CPU is slower still, ~110 ms). On CPU, infer spikes to 4-20 s/frame under 16-camera load starved the GIL/Tornado executor → live-view stalls, `motion_detector` mass-timeouts, `-10054` RTSP resets. Do **not** auto-bump YOLO fps; the saved fps is honored as-is.
- **Long-running endpoints must be fire-and-forget.** `delete_all_recordings` and `reset_people_counter_api` respond immediately and run the purge on `_PURGE_EXECUTOR` (single-worker, serialized) so the UI never freezes. `wait_pending_background_purges()` exists for tests.
- **Snapshots/tripwire** — crossing = hysteresis side flip **and** the feet movement segment intersecting the drawn line (`line_mode: segment` default; `extended` = edge-to-edge via `effective_line`, mirrored in `frontend/src/lib/tripwireGeometry.ts`). Evidence (`tw_<epoch_ms>_<seq>_<in|out>.jpg`, mtime = crossed_at, + `tripwire_events` row) is written at the crossing by `object_detector/tripwire_capture.py`, **never** by the recorder and never dependent on a clip; the NVR only starts/extends clips from a `SimpleQueue`. Saved frames are BGR (`helpers/__init__.py` colours are BGR). Frontend direction filter is strict (IN shows only IN).
- **Live pictures fill their tile** (`LIVE_PICTURE_FIT = "fill"`), never `contain` or `cover`: sub streams are squeezed (704x576 for 16:9), so the shape of a stream is not the shape of its picture. If a layout distorts, change the shape of its tiles (`GridLayoutTypes.ts`, `CUSTOM_LAYOUT_SPECS`); `videoFit.test.ts` checks every layout.
- **Live view / GOP** — measured on-site 2026-12-22 (LAPI + ffprobe): the NVR substreams already run a 2–3.3 s keyframe interval with the first keyframe ≤0.1 s after connect, so a long source GOP is **not** the live-view stall cause here; look at host load (CPU YOLO, concurrent pulls) first. The site NVR is a CP Plus **Uniview OEM** (LAPI), not Dahua — CP Plus ships both, so never infer a native-API dialect from the brand; `resolve_adapter` probes.

## Active work

Phase **5.15** (camera lifecycle: `CameraAttachment` contract, event-type registry, per-camera state machine, synthetic verification) is in flight — see `.gsd/phases/5.15/`. Proposed follow-ups: 5.15.05 backpressure/concurrency, 5.16+ Camera Control Plane (ONVIF encoder/image/OSD/privacy/PTZ-presets/firmware so operators never leave TNS).
