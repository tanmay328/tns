# Technology Stack

> Updated on 2026-12-11 (`viseron/pyproject.toml`, `viseron/requirements.txt`, `viseron/frontend/package.json`, and Phase 6 Electron plan)

## Runtime

| Technology | Version / Target | Packaging Role (Phase 6 Offline Bundle) | Purpose |
|---|---|---|---|
| Python | `3.12` (pinned in `.venv` & portable bundle) | Portable `python-build-standalone` + prebuilt venv | Core NVR engine, AI pipelines & Tornado backend |
| Electron | `electron-builder` (Phase 6) | NSIS `.exe` (Windows) & `.deb`/`.AppImage` (Ubuntu) | Desktop window, system tray, backend child supervisor |
| Node.js | v22 / v24 LTS | Build-time only | Frontend Vite build, lint, Vitest & Electron packaging |
| PostgreSQL | `16` (or `18` on newer Ubuntu) | Bundled binaries on dedicated port `55432` | Recordings, events, files, Alembic schema |
| FFmpeg / FFprobe | 7.x / 8.x / 9.x (`libx264`, `libx265`) | Bundled binaries (`TNS_FFMPEG_PATH` / `TNS_FFPROBE_PATH`) | Stream decoding, HLS segments, `.mp4` compaction, transcoding |
| `go2rtc` | Native binary (`go2rtc.exe` / `go2rtc`) | Bundled binary (`TNS_GO2RTC_BIN`, port `1984`) | WebRTC / MSE / RTSP live streaming |

## Core Backend Dependencies (`viseron/requirements.txt` + Native Extras)
- **Web & Async:** `tornado`, `aiofiles`, `httpx`, `requests`, `pyjwt`, `bcrypt`.
- **Database:** `sqlalchemy`, `alembic`, `psycopg2-binary`.
- **Config & Validation:** `PyYAML`, `ruamel.yaml`, `pydantic`, `voluptuous`, `Jinja2`.
- **Scheduling & System:** `apscheduler`, `psutil`, `watchdog`, `setproctitle`.
- **Computer Vision & AI:** `opencv-python`, `opencv-contrib-python`, `numpy`, `pillow`, `ultralytics` (with pre-cached `yolov8n.pt` in Phase 6), `torch` + `torchvision` (full NVIDIA CUDA wheels with automatic CPU fallback in Phase 6), `supervision`, `fast-alpr[onnx]`, `dlib`, `face-recognition`, `deepstack-python`, `codeproject-ai-api`, `imutils`, `scikit-learn`, `scipy`.
- **Protocols:** `paho-mqtt`, `onvif-python`, `zeep`, `compreface-sdk`, `python-telegram-bot`.

## Frontend Stack (`viseron/frontend/package.json`)
- **UI Framework:** `react` (`19.3.1`), `react-dom` (`19.3.1`), `typescript` (`^5.9.3`), `@mui/material` (`^7.3.4`), `@mui/icons-material` (`^7.3.11`), `@mui/x-date-pickers` (`^9.17.0`).
- **State & Routing:** `zustand` (`^5.0.16`), `@tanstack/react-query` (`^5.105.0`), `react-router-dom` (`^7.18.5`).
- **Media & Editors:** `hls.js` (`^1.7.4`), `@monaco-editor/react` (`^4.7.0`), `monaco-yaml` (`^5.5.1`), `@uiw/react-codemirror` (`^4.25.12`).
- **Build & Test:** `vite` (`^8.3.5`), `vitest` (`^5.0.0`), `@playwright/test` (`^1.64.1`), `msw` (`^3.0.3`), `eslint` (`^9.39.5`), `prettier` (`^3.9.10`).

## Linting & Quality Config
- **Python:** Ruff (`viseron/pyproject.toml`, `os.path` preferred over `pathlib`, Google docstrings), `pytest` (`viseron/requirements_test.txt`).
- **Frontend:** `npm run lint:eslint`, `npx tsc --noEmit`, `npm run test -- --run`, `npm run build`.
