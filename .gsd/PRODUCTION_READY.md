# Production-Ready Software Checklist (Bare Metal Win + Linux)

Future work: turn TNS into a downloadable installer for Windows and Linux.  
Target: different machines, different cameras, different recording presets, different storage paths.  
Assumption: **no Docker** — everything runs bare metal on the host.

Last updated: 2026-12-15

---

## Goal

Ship a clean product where:

- Fresh install has **no** developer/NVR-specific config
- Config and recordings live under **per-user OS defaults** (or user-chosen paths)
- FFmpeg / go2rtc / models are found via install layout or PATH
- Linux does not accidentally pick up leftover Docker path heuristics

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

## Must-fix before production (Docker leftovers on bare metal)

These still treat “folder exists” as Docker and can break **native Linux**:

### 1. Config dir fallback

`get_default_config_dir()` returns `/config` when:

- `is_container()`, **or**
- not Windows **and** `os.path.isdir("/config")`

**Risk:** If someone creates `/config` on a bare-metal Linux host, TNS uses Docker paths instead of `~/.config/tns`.

**Fix (future):** Only use `/config` when `is_container()` is true. Remove the “directory exists” heuristic for native installs.

### 2. Storage tier root fallback

`get_default_tier_path()` returns `/` when:

- `is_container()`, **or**
- not Windows **and** `os.path.isdir("/segments")`

**Risk:** Bare-metal Linux with a `/segments` folder → default storage root becomes filesystem root.

**Fix (future):** Only use `/` (or container layout) when `is_container()`. Native → always `get_default_data_dir()`.

### 3. Segments folder default

`DEFAULT_SEGMENTS_FOLDER` in `ffmpeg/const.py`:

- Uses `/segments` if that directory exists
- Else `CONFIG_DIR/segments`

**Fix (future):** Prefer data-dir / config-dir on native; `/segments` only in container.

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
| go2rtc API | `1984` |
| go2rtc RTSP | `8554` |

**Risk:** Conflict with other software on customer machines.

**Fix (future):** Document clearly; optionally allow override in settings / env for production SKUs.

---

## Binaries and models (bare metal)

Installers must provide or discover:

- **FFmpeg** (and related tools as needed)
- **go2rtc**
- Optional AI models (e.g. `yolov8n.pt` default name only — file must exist or be downloaded)

Search helpers already look at env vars, PATH, config `bin`, Program Files (Windows).  
Do **not** rely on Docker mounts or `/home/abc/bin`.

---

## Recording / Live behavior (product expectations)

Already decided in product (keep for production docs):

| Concern | Behavior |
|---------|----------|
| Recording Format **Stream Copy** | Remux **main** stream (HD); zero re-encode — recommended |
| Live multi-grid (>4 tiles) | Stays on **SD substream** for smoothness |
| Live HD 16-grid 24/7 | Not supported / not smooth — by design |
| Motion event clips | Same continuous segment store as 24/7 (main after HD recording fix) |
| `create_event_clip: false` | UI motion rows ≠ files under `event_clips/`; video lives under `segments/` |

---

## Installer / packaging checklist

- [ ] Ship **empty** default `config.yaml` (or generate on first run)
- [ ] Never copy a developer `%LOCALAPPDATA%\TNS\config` into the installer
- [ ] First-run wizard: storage path + optional “use default data dir”
- [ ] Bundle FFmpeg + go2rtc for Win and Linux (or documented install deps)
- [ ] Remove or gate Docker path heuristics (`/config`, `/segments`, tier `/`)
- [ ] Replace “mount to container” user-facing errors
- [ ] Document ports 8888 / 1984 / 8554 and firewall needs
- [ ] Windows: Job Object / process tree cleanup already present — verify installer service vs desktop app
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

1. Sanitize defaults + remove Docker path heuristics  
2. First-run empty config + storage picker  
3. Binary bundling (Win MSI/NSIS + Linux AppImage/deb)  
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
