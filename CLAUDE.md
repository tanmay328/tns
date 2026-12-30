# CLAUDE.md — TNS Surveillance

> **The only file with TNS engineering rules.** It wins over the GSD skills, agents and templates, also on commits and new files.

## Which document holds what

Every fact has one home. Link to it; never copy it to a second file.

| Fact | Home | Read it |
|---|---|---|
| Rules, commands, lessons | `CLAUDE.md` | always |
| What is happening now, blockers, owed checks, next steps | [`.gsd/STATE.md`](.gsd/STATE.md) | before planning or editing |
| Phase status | Progress table in [`.gsd/ROADMAP.md`](.gsd/ROADMAP.md) | when planning a phase |
| How TNS works, where to change X | [`.gsd/ARCHITECTURE.md`](.gsd/ARCHITECTURE.md) | when the task touches it |
| Design for 300+ cameras: format, IDs, API, services, security, updates, licences | [`.gsd/FOUNDATION.md`](.gsd/FOUNDATION.md) | before work on phases 6, 12 to 19 and 21 |
| What changed | [`.gsd/CHANGELOG.md`](.gsd/CHANGELOG.md) | when needed |
| Setup, paths, limits of one OS | [Windows](.gsd/WINDOWS_GUIDE.md), [Linux](.gsd/LINUX_GUIDE.md) guide | setup, packaging, dependencies |
| Causes of bugs | [`.gsd/DEBUG.md`](.gsd/DEBUG.md) | when debugging (search it) |
| Why something was decided | [`.gsd/DECISIONS.md`](.gsd/DECISIONS.md) | before changing it |

Never write down what the code or git already says: components (`viseron/tns/components/registry.py`), latest migration, file counts, commit state.

## What this is

**TNS Surveillance** is commercial, production-grade VMS software (the bar is CP Plus, Hikvision, Dahua, Axis, Milestone) that customers install on their own servers, with **300 cameras and more per server**, or on one PC with a few. It has **zero Docker, s6-overlay, or Nginx**. Goal: a drop-in replacement where the operator never has to leave the app, including camera-side configuration.

- **Target (DECISION-029):** Windows services: recorder (Go), management (Python), AI (Python), PostgreSQL. Operators use TNS Client (Electron) or the browser. Windows first; Ubuntu stays possible.
- **Today:** one Tornado process on `:8888` serves the built React UI, REST APIs, WebSocket and an authenticated live proxy, records with FFmpeg, and supervises **PostgreSQL 16** (`:55432`) and **go2rtc** (`:1984`). It began as a fork of Viseron.
- **DECISION-029 wins** over older statements in any document. Recording, storage and settings from Viseron may be replaced. New work for the target follows `.gsd/FOUNDATION.md`; the old recorder is only repaired.

## Non-Negotiable Rules (Commercial VMS / Zero-Hardcoding & Component Isolation — MANDATORY)

Every task, feature, bug fix, API, config schema, migration, UI screen, test, and installer change follows these without exception:

1. **Zero Hardcoding** — never hardcode camera IDs/display names/channel numbers/fixed counts (e.g. assuming 1/4/16/32), IPs, subnets, RTSP/HTTP URLs, credentials, vendor quirks as global logic, or developer-machine paths — in runtime code, defaults, migrations, UI, or installers. Drive behavior from user config, runtime discovery, and capability/domain registries; put vendor-specific handling (CP Plus, Hikvision, Dahua, Uniview, Axis, generic ONVIF/RTSP) in explicit preset/adapter modules with generic fallbacks. Tests use synthetic/mock fixtures — never a real camera being online.
2. **Dynamic `0`/`1`/`N` Lifecycle** — every backend loop, worker, API, storage path, `go2rtc` stream, file watcher, cache, DB query, and UI view handles 0, 1, or arbitrary N cameras cleanly. Runtime hot-add / edit / disable / retry / remove must work with no restart, no orphaned processes/threads/watchers/sockets/DB rows/temp files, and no disruption to other cameras.
3. **Fault Isolation** — one offline/misconfigured/slow/unsupported camera fails gracefully on its own and never crashes the server, stalls healthy cameras, or blocks startup/shutdown.
4. **Strict Component Isolation & Forward Compatibility** — never conflict with, overwrite, break, or assume the enabled/disabled state of any backend component, domain, optional accelerator, or future user-enabled component. Gate optional features behind opt-in defaults, capability/registry checks, and namespaced keys/paths; degrade gracefully when optional packages/binaries/accelerators (CUDA/OpenVINO/VA-API/EdgeTPU/Hailo) are absent.
5. **Clean-Install Portability** — fresh installs on any customer Windows/Ubuntu machine boot cleanly with zero pre-populated cameras, clear empty states, validated inputs, and backward-compatible migrations.
6. **Learn from the best** — the goal is to take the best quality of each product. Before designing or changing any logic, lifecycle, process or screen, compare TNS with the other products in this order (DECISION-027):
   1. **Read the user's research first:** the matching rows of the comparison sheet, then the matching file of the research folder (table "Research on other products" below). It covers Milestone XProtect, Genetec, i2V, Nx Witness, Avigilon, Axis, HikCentral, Dahua DSS Pro, CP Plus KVMS Pro, Viseron and Frigate.
   2. **Check the source of a fact before using it.** Some statements in the files cite manuals of other products. Known and not to be used: file 04 on CP Plus (Blue Iris, TRASSIR), on the watermark of HikCentral (Xeoma) and on AES-256 per frame at Axis (MultiFusion); file 03 on disk blocks of Avigilon (HPE) and `.idx` files of Nx; file 01 on BLK files and `tables.xml` of Milestone; file 08 on the accuracy of D-FINE and on WebFace4M and COCO-WholeBody as free.
   3. **Research before own knowledge.** Every statement about other products, formats, licences or law names its source. If the research has no answer, tell the user and search yourself, vendor manuals first. Still nothing: "not documented", never a guess. What is only own knowledge is called "my own knowledge, not checked" and decides nothing. If the research says something else, show it.
   4. **Write back** new facts, corrections and open questions, each with its source, into the matching cell of the sheet.
   5. **Show the user the comparison**, short and with sources, whenever it affects a decision; if it speaks against an earlier decision, ask. Never copy code, texts or design. Small repairs need none of this.
   6. **Test against the best:** list every control and behaviour the compared products have for this screen or feature. Each one TNS has gets an automatic test that uses it like a person: click, keys, and the picture or value the person sees, not only an internal value. Each one TNS lacks is built or named to the user. "It opens" or "it starts" is never the whole test (example: `tests/tns_player/test_player_features.py`).

**Pre-completion self-check (every task):** before reporting done, confirm (1) no hardcoded camera/vendor/IP/path/count assumptions, (2) works for 0/1/N cameras and hot add/remove, (3) one failing camera can't affect others, (4) no conflict with existing or future user-enabled components, (5) degrades cleanly on fresh installs / missing optional hardware, (6) design choices compared and the user told, (7) every feature the best products have is tested like a person uses it, or named as missing.

## Hard conventions

- **PowerShell 5.1 shell** — never chain commands with `&&` or `||`; use separate commands or `;`. Git Bash works for POSIX scripts.
- **Branding** — "TNS" / "TNS Surveillance" everywhere user-facing. The upstream name is Viseron; do not surface it.
- **After every finished stage of a plan** (or every single change outside a plan), not after each small step:
  1. Add **one** entry at the top of `.gsd/CHANGELOG.md`. If the systems differ, add a **Windows:** and a **Linux:** sentence to it. Then run `npm run changelog:rotate`; never trim by hand.
  2. If it changes how something works, correct its section in `.gsd/ARCHITECTURE.md` in the same change.
  3. Change an OS guide only if setup, paths or limits of that OS changed.
  4. For a bug fix, add a session at the top of `.gsd/DEBUG.md`.
  5. If it changes what TNS can do, update Google Drive in the same task: the TNS column, the status in "52 AI Use-Cases", and the document "TNS Upgrades". Compare with the code, not with memory. If the tools for Google are missing, tell the user what is owed.
- **`STATE.md` is replaced, not extended.** Remove what is no longer true. No session summaries.
- **`npm run docs:check` must pass** before you report done. It also runs before every commit. Fix the document, not the check.
- **Commit, push, tag only when asked**, files by name, to `main`. Large or risky work goes on a short branch `feature/...` that is merged and deleted; no OS branches (DECISION-020).
- **Do not publish project content outside this PC** (artifacts, shared documents) unless the user asks. Allowed by the user: the Drive folder below. Never put logins, addresses, or names of sites and cameras there, and never change who can open it.
- **Rebuild the frontend** — after any `viseron/frontend/src` change, rebuild `viseron/frontend/dist/` (Tornado serves the built bundle, not a dev server, in production).
- **No comments unless the "why" is non-obvious.**
- **No new `.md` planning or analysis files unless asked.** GSD plan and verification files are only for a phase the user asked for. Allowed: `.gsd/FOUNDATION.md` and the plans of its phases.

## How the user wants to work

- **Real cameras** — test on them only after the user says the PC is connected to the camera network. Until then use fake cameras.
- **Phone alerts wait** — do not set up or connect Telegram, Discord, Gotify, Webhook or MQTT messages until the user asks. Alerts inside TNS (the bell) are wanted.
- **Warnings name the cameras** — "1 camera (Gate)", never only a number. Use `namedCameras` (`lib/helpers/cameraNames.ts`) and `describe` (`helpers/alerts.py`).
- **Tell first** — before any change (code, documents, the Google sheet, a commit) say in simple words what will change, and wait for the OK. One OK covers one whole plan; what is outside the plan is told first. Reading and searching need no OK.
- **Finish an approved plan in one go** and test it yourself; do not stop to ask the user to test.
- **Live view freezes** — do not blame the camera Wi-Fi. Look for the cause in TNS or the PC.
- **Every recording downloads every way** — each kind of recording, also one added later, offers Download, Download with proof and TNS Video. One recording: use `RecordingDownloadButton` (`components/recording/`), never an own download button. A period: offer `exportTnsVideo` next to the plain download. `tests/components/recording/recordingDownloads.test.ts` fails otherwise.
- **Whole phase numbers** — new work gets the next whole number, no new 5.x sub-phases. Follow "Order of work" in `.gsd/ROADMAP.md`; it is not the order of the numbers.

## Native invariants (Windows first, Ubuntu possible)

The points about Python, go2rtc and FFmpeg describe the parts of today and hold until these are replaced (DECISION-029). A new part never depends on Windows only without an alternative for Ubuntu.

- **No Docker / s6 / Nginx assumptions** — never assume `/config`, `/tmp/viseron`, `/segments`, `s6-setuidgid`, or an external Nginx container.
- **Guard POSIX APIs** (Python parts) with `sys.platform == "win32"`: `signal.SIGHUP/SIGKILL/pause`, `os.setsid/getpgid/killpg`, `resource`, `pwd`, `grp`, `fcntl`. Multiprocessing uses `"spawn"` on Windows / `"forkserver"` on POSIX via `tns.helpers.child_process_context`; worker payloads stay picklable. Ruff `PTH` ignore — prefer `os.path` over `pathlib`.
- **Managed PostgreSQL** defaults to port `55432` (`DEFAULT_PG_PORT`, `storage/const.py`) so it never collides with a host `5432`.
- **Bundled `go2rtc`** must be auto-discoverable (`<venv>/Scripts`, `tns/bin`, `<CONFIG_DIR>/bin`, `PATH`) or set `TNS_GO2RTC_BIN`; stale ones are ended. No login: `1984`/`8554` stay on `127.0.0.1`.
- **Windows path escaping in Tornado routes** — convert `\`→`/` and `re.escape(...)` any filesystem path in a URL regex/redirect; build `/files` URLs with `to_files_url()` (`helpers/platform.py`).
- **FFmpeg** — never name an encoder outside `helpers/video_encoder.py`; `libx264` and `libx265` are GPL (DECISION-028), for every part of TNS. Old recorder only: pass full `<segments>/init.mp4` to `-hls_fmp4_init_filename` on Windows, relative `"init.mp4"` on POSIX; never pass the removed `-vsync` flag (breaks FFmpeg 8/9+). Avoid `psutil.Process.open_files()` on Windows FFmpeg pipes.
- **Default object detector** is `detr` (four free models, D-FINE nano first). `yolo` is locked and its libraries are never in `requirements.txt` or an installer (DECISION-025). TNS never downloads a model by itself. Percent-encode reserved chars in `go2rtc` RTSP creds (`@`→`%40`).

## Research on other products (Google Drive, private)

| What | Where |
|---|---|
| Folder, start with `00_INDEX` | [TNS VMS & Commercial AI Research](https://drive.google.com/drive/folders/1Y-N43YOdulcx3RJFFJbvPTSBhTas-dlR) |
| Comparison sheet: lifecycles, AI use cases, licences | [Master Comparison Tables](https://docs.google.com/spreadsheets/d/11GjD7vfV19klNa_BWjT9jneodxIWFnteNCYn-zimrQc) |
| What was and will be upgraded, in simple words | [TNS Upgrades](https://docs.google.com/document/d/1UI-uAL6l5WeLlewIpH0sEB16rSGLoMDyx8EWIQxnehs) |

Files 01 to 04: products. 05: architecture, protocols, security. 06: analytics and law. 07: traffic. 08: AI models and licences. 09 to 12: summaries. They show other products and ideas; decisions stay in `.gsd/DECISIONS.md` and the order of work in `.gsd/ROADMAP.md`. Edit the sheet and the document in place, never make a second copy.

## Layout

```
viseron/tns/                     Backend (Python)
  __main__.py / __init__.py      Entrypoint + built-in supervisor (exit 100 = restart unless TNS_NO_SUPERVISOR=1)
  reload.py                      Non-disruptive per-camera reload
  helpers/                       platform.py (OS paths), recording_config.py (modes/tiers), __init__.py (cv2 drawing)
  components/  domains/          Components (listed in components/registry.py) and domains
  components/webserver/api/v1/   REST endpoints
recorder/                        New recorder (Go), from phase 12 on; does not exist before
viseron/frontend/src/            React 19 + TS + Vite + MUI v7 + Zustand + TanStack Query
viseron/tests/                   Backend pytest
.gsd/                            Project documents (table above), phases/, templates/
.agents/                         GSD skills and agents, adjusted for this project
scripts/                         dev.mjs, selftest/, fetch_ai_models.py, fetch_ffmpeg.py, check-docs.mjs, setup
```

## Run / build / test

```powershell
npm run dev
```
Launches Tornado `:8888` + go2rtc `:1984` + managed PostgreSQL `:55432`. If the session has the `preview_start` tool, use it instead (name `tns-dev`).

```powershell
cd viseron\frontend; npm run build
```
Rebuilds `dist/` — required after any frontend source change.

```powershell
cd viseron; ..\.venv\Scripts\pytest.exe tests\path\to\test_x.py -q
```
Backend tests. Run from `viseron/` so the `tns` package resolves. Every test process gets its own database and folders (`tests/isolation.py`); never work around that, tests once deleted real recordings. ~15-50s a file; background long runs.

**Runtime data (this dev machine):** config + recordings under `C:\Users\ACER\Desktop\tns recordings\`; logs at `%LOCALAPPDATA%\TNS\config\tns.log`. These paths are machine-specific — never hardcode them in product code.

## Gotchas learned

- **AI** — `helpers/accelerators.py` picks the best device; a device that does not find the drawn stop sign is not used, DirectML can be wrong without an error. On the processor the AI can stall live view (`ARCHITECTURE.md` §4). Do **not** auto-bump its fps; the saved fps is honored as-is.
- **Long-running endpoints must be fire-and-forget.** `delete_all_recordings` and `reset_people_counter_api` respond immediately and run the purge on `_PURGE_EXECUTOR` (single-worker, serialized) so the UI never freezes. `wait_pending_background_purges()` exists for tests.
- **Came back several times:** (1) One camera never restarts another: no tile or stream depends on other cameras. (2) A saved picture is the picture the AI looked at; never search the HD picture afterwards. HD or small stream for the AI is a choice per camera (DECISION-024, DECISION-029). (3) Everything saved for the Recordings page is announced by `announce_recordings_changed`; no list has own events. `npm run selftest` checks 1 and 3.
- **Snapshots/tripwire** — evidence (`tw_<epoch_ms>_<seq>_<in|out>.jpg`) is written at the crossing by `tripwire_capture.py`, **never** by the recorder and never dependent on a clip (`ARCHITECTURE.md` §4). Saved frames are BGR. The direction filter is strict (IN shows only IN).
- **Live pictures fill their tile** (`LIVE_PICTURE_FIT = "fill"`), never `contain` or `cover`: sub streams are squeezed (704x576 for 16:9), so the shape of a stream is not the shape of its picture. If a layout distorts, change the shape of its tiles (`GridLayoutTypes.ts`, `CUSTOM_LAYOUT_SPECS`); `videoFit.test.ts` checks every layout.
- **Camera brands** — never infer a native API from the brand: CP Plus sells Uniview and Dahua devices; `resolve_adapter` probes. A long keyframe interval was not the cause of live-view stalls on site (`ARCHITECTURE.md` §4).
