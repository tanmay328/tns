# Technology Stack

> Updated on 2026-12-30 from `viseron/requirements.txt` and `viseron/frontend/package.json`. The first part is the target (DECISION-029), the rest is what runs today.

## Target for 300+ cameras

| Part | Technology | State today |
|---|---|---|
| Recorder | Go, Windows service | Python with one FFmpeg process per camera |
| Management, API, alarms | Python, Tornado, own service | one process with everything |
| AI | Python, own process; OpenVINO, and CUDA or TensorRT for NVIDIA | threads in the main process; OpenVINO and DirectML |
| Database | PostgreSQL | the same |
| Web interface | React, TypeScript | the same |
| Operator PC | Electron | browser |
| Export, conversion | FFmpeg without GPL parts | the same |

DirectML still works, but Microsoft puts new development into Windows ML ([source](https://learn.microsoft.com/en-us/windows/ai/directml/dml)).

## Runtime

| Technology | Version / Target | Packaging | Purpose |
|---|---|---|---|
| Python | `3.12` (pinned in `.venv` & portable bundle) | Portable `python-build-standalone` + prebuilt venv | Core NVR engine, AI pipelines & Tornado backend |
| Electron | `electron-builder`, not used yet | Installer TNS Client | Window for operators, no server parts |
| Node.js | v22 / v24 LTS | Build-time only | Frontend Vite build, lint, Vitest & Electron packaging |
| PostgreSQL | `16` (or `18` on newer Ubuntu) | Bundled binaries on dedicated port `55432` | Recordings, events, files, Alembic schema |
| FFmpeg / FFprobe | 7.x / 8.x / 9.x, no GPL encoder needed (DECISION-028) | Bundled binaries (`TNS_FFMPEG_PATH` / `TNS_FFPROBE_PATH`) | Stream decoding, HLS segments, `.mp4` compaction, transcoding |
| `go2rtc` | Native binary (`go2rtc.exe` / `go2rtc`) | Bundled binary (`TNS_GO2RTC_BIN`, port `1984`) | WebRTC / MSE / RTSP live streaming |

## Core Backend Dependencies (`viseron/requirements.txt` + Native Extras)
- **Web & Async:** `tornado`, `aiofiles`, `httpx`, `requests`, `pyjwt`, `bcrypt`.
- **Database:** `sqlalchemy`, `alembic`, `psycopg2-binary`.
- **Config & Validation:** `PyYAML`, `ruamel.yaml`, `pydantic`, `voluptuous`, `Jinja2`.
- **Scheduling & System:** `apscheduler`, `psutil`, `watchdog`, `setproctitle`.
- **Computer Vision & AI:** `openvino`, `onnxruntime-directml` (Windows), `numpy`, `pillow`, `fast-alpr[onnx]`, `dlib`, `face-recognition`, `deepstack-python`, `codeproject-ai-api`, `imutils`, `scikit-learn`, `scipy`. `opencv-python` and `opencv-contrib-python` come from `viseron/requirements_native.txt`. `ultralytics` and `torch` are only in `viseron/requirements_yolo.txt` (locked, DECISION-025).
- **Protocols:** `paho-mqtt`, `onvif-python`, `python-telegram-bot`; `zeep` and `compreface-sdk` from `viseron/requirements_native.txt`.

## Frontend Stack (`viseron/frontend/package.json`)
- **UI Framework:** `react` (`19.3.1`), `react-dom` (`19.3.1`), `typescript` (`^5.9.3`), `@mui/material` (`^7.3.4`), `@mui/icons-material` (`^7.3.11`), `@mui/x-date-pickers` (`^9.17.0`).
- **State & Routing:** `zustand` (`^5.0.16`), `@tanstack/react-query` (`^5.105.0`), `react-router-dom` (`^7.18.5`).
- **Media:** `hls.js` (`^1.7.4`).
- **Build & Test:** `vite` (`^8.3.5`), `vitest` (`^5.0.0`), `@playwright/test` (`^1.64.1`), `msw` (`^3.0.3`), `eslint` (`^9.39.5`), `prettier` (`^3.9.10`).

## Linting & Quality Config
- **Python:** Ruff (`viseron/pyproject.toml`, `os.path` preferred over `pathlib`, Google docstrings), `pytest` (`viseron/requirements_test.txt`).
- **Frontend:** `npm run lint:eslint`, `npx tsc --noEmit`, `npm run test -- --run`, `npm run build`.
