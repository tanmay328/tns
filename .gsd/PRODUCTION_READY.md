# Production-Ready Software Checklist (Bare Metal Win + Linux)

Future work: turn TNS into a downloadable installer for Windows and Linux.  
Target: different machines, different cameras, different recording presets, different storage paths.  
Assumption: **no Docker** — everything runs bare metal on the host.

Last updated: 2026-12-30. Where this list speaks of one desktop app, DECISION-029 wins: a server with services, and a separate client.

---

## Goal

Ship a clean product where:

- Fresh install has **no** developer/NVR-specific config
- The server keeps settings in a folder of the machine, not of a user, and recordings on the drive the customer chooses
- FFmpeg / go2rtc / models are found via install layout or PATH
- Linux does not accidentally pick up leftover Docker path heuristics

---

## Done: fresh setup from GitHub (2026-12-16)

> Finished; kept as history. What comes next is in [`STATE.md`](STATE.md).

**Branch to pull on Linux:** `main` (`origin/main`).  
**Config on Linux:** **fresh setup** — do not copy Windows `%LOCALAPPDATA%\TNS\config`; re-add cameras and pick a Linux storage path in the UI.

### Already done (other chat)

- Removed duplicate tracked `client/` / `server/` / `viseron/_archive_client/`
- Ignored `viseron/_archive_server/` (GitHub 100MB limit on bundled ffmpeg/ffprobe)
- `.gitignore` updated; `win` pushed to GitHub

### Fresh-startup plan (Win + Linux) — implemented in tree

1. Root `README.md` + `scripts/setup-linux.sh` + `scripts/setup-windows.ps1`
2. **Docker path heuristics fixed** — `/config` and `/segments` only when `is_container()`
3. `viseron/requirements_native.txt` shared by both setup scripts + guides
4. Pull `main` → run OS setup script → `npm run dev` → add cameras + storage in UI

Canonical runtime tree: **`viseron/` only** (`npm run dev` → `python -m tns` cwd `viseron/`, UI from built `viseron/frontend/dist/`).

---

## Do not ship with the product

| Item | Why |
|------|-----|
| `%LOCALAPPDATA%\TNS\config\config.yaml` from a developer machine | Contains real NVR IPs, credentials, channel lists, and machine paths |
| Storage path like `C:\Users\ACER\Desktop\tns recordings\` | Invalid on other PCs / Linux |
| Camera passwords / ONVIF usernames from lab | Security + wrong device |
| Debug NDJSON under `.cursor\debug-*.log` | Dev-only |
| Hardcoded LAN IPs from tests/docs as “defaults” | Fine in tests; never in shipped default config |

**Rule:** Installer creates empty/default config only. User adds cameras and storage in the UI.

---

## Correct bare-metal defaults (already in code)

| Role | Windows | Linux |
|------|---------|--------|
| Config | `%LOCALAPPDATA%\TNS\config` | `~/.config/tns` (or `$XDG_CONFIG_HOME/tns`) |
| Data | `%LOCALAPPDATA%\TNS\data` | `~/.local/share/tns` (or `$XDG_DATA_HOME/tns`) |
| Temp | `%TEMP%\tns` | `$TMPDIR/tns` (or system temp) |

Overrides (optional for advanced installs):

- `TNS_CONFIG_DIR`
- `TNS_DATA_DIR`
- `TNS_TEMP_DIR`
- `TNS_SEGMENTS_DIR`
- `TNS_PG_*` (Postgres, if used)

Code: `viseron/tns/helpers/platform.py`

---

## Docker leftovers on bare metal — fixed

**Status:** Fixed in the Win+Linux fresh-startup work. Host folders `/config` / `/segments` no longer force container layout.

### 1. Config dir fallback

`get_default_config_dir()` returns `/config` **only** when `is_container()`.  
Native Linux → `~/.config/tns`.  
**File:** `viseron/tns/helpers/platform.py`

### 2. Storage tier root fallback

`get_default_tier_path()` returns `/` **only** when `is_container()`.  
Native → `get_default_data_dir()`.  
**File:** `viseron/tns/helpers/platform.py`

### 3. Segments folder default

`DEFAULT_SEGMENTS_FOLDER` uses `/segments` **only** when `is_container()`; else `CONFIG_DIR/segments`.  
**File:** `viseron/tns/components/ffmpeg/const.py`

### 4. Dead container-only paths (safe but clean up)

| Path / pattern | Notes |
|----------------|--------|
| `/home/abc/bin/...` FFmpeg/GStreamer symlinks | Gated by `is_container()` — no-op on bare metal; can remove later |
| Darknet / EdgeTPU / Hailo `/detectors/models/...` | Only used if those paths exist; native should use TNS models dir |
| Error text “Please mount it to the container” | Misleading for bare metal; reword |

### 5. `is_container()` itself

True if `/.dockerenv` exists or `TNS_DOCKER=1/true/yes`.

**Fix (future):** Ensure installers never set `TNS_DOCKER`. Prefer deleting container branches once Docker is fully retired.

---

## Fixed ports (document + optionally make configurable)

| Service | Default |
|---------|---------|
| Web UI | `8888` (`DEFAULT_PORT`) |
| go2rtc API (this PC only) | `1984` |
| go2rtc RTSP (this PC only) | `8554` |
| go2rtc WebRTC (live video to other computers) | `8555` |

**Risk:** Conflict with other software on customer machines.

**Fix (future):** Document clearly; optionally allow override in settings / env for production SKUs.

---

## Binaries and models (bare metal)

Installers must provide or discover:

- **FFmpeg** (and related tools as needed)
- **go2rtc**
- The four free AI models (`scripts/fetch_ai_models.py`); nothing is downloaded on the PC of the customer

Search helpers already look at env vars, PATH, config `bin`, Program Files (Windows).  
Do **not** rely on Docker mounts or `/home/abc/bin`.

---

## Recording / Live behavior (product expectations)

Already decided in product (keep for production docs):

| Concern | Behavior |
|---------|----------|
| Recording format | The **main** stream (HD) as the camera sends it; nothing to choose (DECISION-028) |
| Live multi-grid (>4 tiles) | AUTO: SD from 5 selected cameras, HD below. HD: all in HD, with a note that live view can buffer |
| Motion event clips | Same continuous segment store as 24/7 (main after HD recording fix) |
| `create_event_clip: false` | UI motion rows ≠ files under `event_clips/`; video lives under `segments/` |

---

## Installer / packaging checklist

- [ ] Ship **empty** default `config.yaml` (or generate on first run)
- [ ] Never copy a developer `%LOCALAPPDATA%\TNS\config` into the installer
- [ ] First-run wizard: storage path + optional “use default data dir”
- [ ] Bundle FFmpeg + go2rtc for Win and Linux (or documented install deps)
- [x] Remove or gate Docker path heuristics (`/config`, `/segments`, tier `/`)
- [x] Replace “mount to container” user-facing errors
- [ ] Document ports 8888 / 8555 and firewall needs (1984 and 8554 answer on this PC only)
- [ ] Windows: services start without a login, and end all their child processes
- [ ] Linux: XDG dirs; no root-owned `/config` by default
- [ ] Smoke test: fresh Win VM + fresh Linux VM, add one camera, record to custom path, restart, still finds data

---

## Related session fixes (already done — keep in prod builds)

These are implemented in tree; include in release notes when packaging:

1. **Continuous segments from main RTSP** (Stream Copy HD), Live/MOG2 stay on sub  
2. **Recording Format UI** copy clarifies codec ≠ resolution / Live unaffected  
3. **Large hourly MP4 ETag** — `AccessTokenStaticFileHandler.get_content_version` bypass for files > 64 MiB  
4. **ONVIF silent PullPoint → MOG2 fallback** after repeated empty subscriptions  
5. **Live proxy CancelledError** noise reduced on intentional close  

Optional follow-up (not required for packaging, UX polish):

- Quiet “Did not receive a frame” / restart spam during Ctrl+C shutdown (signal vs FFmpeg process-group race on Windows)

---

## Suggested future phase name

**Production packaging / bare-metal distribution**

Work items can be split as:

1. Sanitize defaults + remove Docker path heuristics — **done (fresh-startup plan)**  
2. First-run empty config + storage picker  
3. Installers TNS Server and TNS Client for Windows, Ubuntu later  
4. Port conflict docs / settings  
5. Clean uninstall (config/data retention policy)

---

## Quick reference — files to touch later

| Area | Files |
|------|--------|
| Path defaults | `viseron/tns/helpers/platform.py` |
| Segments default | `viseron/tns/components/ffmpeg/const.py` |
| Tier validation messages | `viseron/tns/components/storage/config.py` |
| Container FFmpeg symlinks | `viseron/tns/components/ffmpeg/stream.py`, `gstreamer/stream.py` |
| Detector container paths | `darknet/const.py`, `edgetpu/const.py`, `hailo/const.py` |
| Ports | `viseron/tns/const.py`, `go2rtc/const.py` |
| Large file static serve | `viseron/tns/components/webserver/static_file_handler.py` |
| HD continuous record | `viseron/tns/components/ffmpeg/stream.py` `build_segment_command` |
