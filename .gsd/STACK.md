# Technology Stack

> Auto-generated from `viseron/pyproject.toml`, `viseron/requirements.txt`, `viseron/frontend/package.json`, and `viseron/rootfs/` on 2026-12-03

## Runtime

| Technology | Upstream Version | Native Target (Windows & Ubuntu) | Purpose |
|------------|------------------|----------------------------------|---------|
| Python | 3.10+ (3.15 detected locally; pin compatible venv e.g. 3.11/3.12 for ML wheels) | Isolated native venv per OS | Core NVR engine & Tornado backend |
| Node.js | v24+ (v24.21.0 locally) | Build-time only | Frontend Vite build & lint/test |
| PostgreSQL | 16 | Native PostgreSQL 16 (managed or external URL) | Recordings, events, files, Alembic schema |
| FFmpeg / FFprobe | 8.1 (in v3.6+) | Native FFmpeg/FFprobe binaries in PATH/bundled | Stream decoding, segmenting, snapshots, timelapse |
| go2rtc | Bundled binary | Native `go2rtc.exe` / `go2rtc` managed by Viseron | WebRTC / MSE / RTSP live streaming |

## Core Backend Dependencies (`viseron/requirements.txt`)
- **Web & Async:** `tornado==6.6.1`, `aiofiles==25.1.0`, `httpx==0.28.1`, `requests==2.34.2`, `pyjwt==2.15.1`, `bcrypt==5.0.0`.
- **Database:** `sqlalchemy==2.1.6`, `alembic==1.20.1`, `psycopg2-binary==2.9.13`.
- **Config & Validation:** `PyYAML==6.0.3`, `ruamel.yaml==0.19.1`, `pydantic==2.14.1`, `voluptuous==0.16.0`, `Jinja2==3.1.6`.
- **Scheduling & System:** `apscheduler==3.11.3`, `psutil==7.2.2`, `watchdog==6.0.0`, `setproctitle==1.3.8`.
- **Computer Vision & AI:** `opencv` (via system/wheel), `numpy==1.26.4`, `pillow==13.0.0`, `ultralytics==8.4.185`, `torch==2.14.1`, `torchvision==0.29.1`, `supervision==0.31.1`, `fast-alpr[onnx]==0.4.0`, `dlib==20.0.1`, `face-recognition==1.3.0`, `deepstack-python==0.9`, `codeproject-ai-api==0.1`, `imutils==0.5.4`, `scikit-learn==1.9.1`, `scipy==1.17.1`.
- **Protocols:** `paho-mqtt==2.1.0`, `onvif-python==0.4.7`, `python-telegram-bot==22.8`.
- **Platform-sensitive packages to manage carefully in native installers:** `dlib` (C++/CMake build on Windows if no prebuilt wheel), `PyGObject` (GStreamer bindings, optional on Windows), `av`, `torch` (CPU vs CUDA variants), `edgetpu` / `hailort` (hardware-specific).

## Frontend Stack (`viseron/frontend/package.json`)
- **UI Framework:** `react` (`19.3.1`), `react-dom` (`19.3.1`), `typescript` (`^5.9.3`), `@mui/material` (`^7.3.4`), `@mui/icons-material` (`^7.3.11`), `@mui/x-date-pickers` (`^9.17.0`).
- **State & Routing:** `zustand` (`^5.0.16`), `@tanstack/react-query` (`^5.105.0`), `react-router-dom` (`^7.18.5`).
- **Media & Editors:** `hls.js` (`^1.7.4`), `@monaco-editor/react` (`^4.7.0`), `monaco-yaml` (`^5.5.1`), `@uiw/react-codemirror` (`^4.25.12`).
- **Build & Test:** `vite` (`^8.3.5`), `vitest` (`^5.0.0`), `@playwright/test` (`^1.64.1`), `msw` (`^3.0.3`), `eslint` (`^9.39.5`), `prettier` (`^3.9.10`).

## Linting & Quality Config
- **Python:** Ruff (`viseron/pyproject.toml`, `target-version = "py310"`, Google docstrings, `os.path` preferred over `pathlib`), Mypy (`.mypy.ini`), Pylint (`.pylintrc`), pytest (`requirements_test.txt`).
- **Frontend:** `npm run lint` (`prettier` + `eslint` + `tsc --noEmit`), `npm run test`, `npm run build`.

---

*Last updated: 2026-12-03*
