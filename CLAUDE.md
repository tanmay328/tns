# CLAUDE.md — TNS Surveillance

> **Canonical Sources (read, don't duplicate):** [`AGENTS.md`](AGENTS.md) · [`PROJECT_RULES.md`](PROJECT_RULES.md) · [`.agents/rules/viseron-native.md`](.agents/rules/viseron-native.md) · [`.gsd/STATE.md`](.gsd/STATE.md) · [`.gsd/ARCHITECTURE.md`](.gsd/ARCHITECTURE.md)
>
> **Before planning or editing:** read `.gsd/STATE.md` and the host OS guide — `.gsd/WINDOWS_GUIDE.md` (Windows) or `.gsd/LINUX_GUIDE.md` + `.gsd/LINUX_VERIFICATION.md` (Linux); read both for cross-platform work.

## What this is

**TNS Surveillance** is commercial, production-grade VMS/NVR software (the bar is CP Plus, Hikvision, Dahua, Axis) — a native **Windows 10/11 + Ubuntu** fork of Viseron with **zero Docker, s6-overlay, or Nginx**. One Tornado process on `:8888` serves the built React UI, REST APIs, WebSocket, and an authenticated live proxy, and supervises managed **PostgreSQL 16** (`:55432`) and **go2rtc** (`:1984`). The goal is a drop-in replacement for commercial VMS where the operator never has to leave the app — including camera-side configuration.

## Non-Negotiable Rules (full spec: `.agents/rules/viseron-native.md` §6)

1. **Zero Hardcoding** — never hardcode camera IDs/names/channel numbers/counts, IPs, subnets, URLs, credentials, vendor quirks as global logic, or developer paths. Use dynamic config/discovery + explicit vendor adapters with generic fallbacks.
2. **Dynamic `0`/`1`/`N` Lifecycle** — handle 0, 1, or arbitrary N cameras everywhere; runtime hot-add / edit / disable / retry / remove must work with no restarts, leaks, or disturbing other cameras.
3. **Fault Isolation** — one offline/misconfigured/slow camera must never crash the server, stall healthy cameras, or block startup/shutdown.
4. **Strict Component Isolation** — never conflict with, break, overwrite, or assume state of any of the 25 backend components, 8 domains, optional accelerators, or future user-enabled components. Opt-in defaults, capability/registry checks, namespaced keys/paths, graceful degradation.
5. **Clean-Install Portability** — fresh installs on any customer machine boot cleanly with zero pre-populated cameras, clear empty states, validated inputs, safe migrations.

## Hard conventions

- **PowerShell 5.1 shell** — never chain commands with `&&` or `||`; use separate commands or `;`. Git Bash is also available for POSIX scripts.
- **Branding** — "TNS" / "TNS Surveillance" everywhere user-facing. The upstream name is Viseron; do not surface it.
- **OS-guide sync is mandatory** — every code/component/dependency/API/UI/runtime change updates **both** `.gsd/WINDOWS_GUIDE.md` (§7 change history) **and** `.gsd/LINUX_GUIDE.md` (§8), in the same change. Bug fixes also touch `.gsd/DEBUG.md`.
- **Rebuild the frontend** — after any `viseron/frontend/src` change, rebuild `viseron/frontend/dist/` (Tornado serves the built bundle, not a dev server, in production).
- **No comments unless the "why" is non-obvious.** No new `.md` planning/analysis files unless asked.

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
.agents/ .agent/                 GSD skills, agents, workflows, rules (the dev methodology toolkit — in use)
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

- **YOLO on this box is CPU-only** and overloaded: infer spikes to 4-20s/frame under 16-camera load, which starves the shared GIL and Tornado executor → live view stalls, `motion_detector` mass-timeouts, `-10054` RTSP resets. Do **not** auto-bump YOLO fps; the saved fps is honored as-is. The 3-tier runtime (Phase 5.10, CUDA→OpenVINO→bounded CPU) is not selecting the iGPU here.
- **Long-running endpoints must be fire-and-forget.** `delete_all_recordings` and `reset_people_counter_api` respond immediately and run the purge on `_PURGE_EXECUTOR` (single-worker, serialized) so the UI never freezes. `wait_pending_background_purges()` exists for tests.
- **Snapshots/tripwire** — one capture per crossing with its own exact-moment frame (ring buffer, smallest `|signed_side|`); `_in.jpg`/`_out.jpg` only, no new `_both.jpg`. Frontend direction filter is strict (IN shows only IN).
- **Live view** is HLS off the mainstream; camera substream GOP is too long here (9-20s first-keyframe). Full fix = Camera Control Plane (set GOP/fps via ONVIF) — see Phase 5.15+ discussion.

## Active work

Phase **5.15** (camera lifecycle: `CameraAttachment` contract, event-type registry, per-camera state machine, synthetic verification) is in flight — see `.gsd/phases/5.15/`. Proposed follow-ups: 5.15.05 backpressure/concurrency, 5.16+ Camera Control Plane (ONVIF encoder/image/OSD/privacy/PTZ-presets/firmware so operators never leave TNS).
