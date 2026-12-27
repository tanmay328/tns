# TNS Surveillance

Native Windows & Ubuntu NVR / AI computer vision. Runs bare metal (no Docker).

## Quick start (fresh clone)

Use branch `main` on Windows and Linux. Config and recordings are **per-user** — do not copy another machine’s `config.yaml`.

### Windows

1. Install **Python 3.12**, **Node.js 20/22**, **FFmpeg** (on `PATH`), and **PostgreSQL 16**.
2. From the repo root:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup-windows.ps1
npm run dev
```

3. Open http://localhost:8888 → add cameras/NVRs → set storage under **Settings → Recording & Storage**.

Defaults: `%LOCALAPPDATA%\TNS\config` and `%LOCALAPPDATA%\TNS\data`.

### Linux (Ubuntu / Debian)

1. Install system packages (see [`.gsd/LINUX_GUIDE.md`](.gsd/LINUX_GUIDE.md)), including `ffmpeg`, `postgresql-16`, Python 3.12, Node.js 20/22.
2. From the repo root:

```bash
bash scripts/setup-linux.sh
npm run dev
```

3. Open http://localhost:8888 → add cameras/NVRs → choose a Linux recording folder.

Defaults: `~/.config/tns` and `~/.local/share/tns`.

## Runtime layout

| Item | Location |
|------|----------|
| Backend package | `viseron/tns/` |
| Web UI (built) | `viseron/frontend/dist/` (gitignored — build via setup script) |
| Dev entry | `npm run dev` → `scripts/dev.mjs` → `python -m tns` |

## Ports

| Service | Port |
|---------|------|
| Web UI | `8888` |
| go2rtc API (this PC only) | `1984` |
| go2rtc RTSP (this PC only) | `8554` |
| go2rtc WebRTC (live video) | `8555` |
| Managed PostgreSQL | `55432` |

## Docs

- [Windows guide](.gsd/WINDOWS_GUIDE.md)
- [Linux guide](.gsd/LINUX_GUIDE.md)
- [Production-ready checklist](.gsd/PRODUCTION_READY.md)
- [Project state](.gsd/STATE.md) and [roadmap](.gsd/ROADMAP.md)

## Fresh install rules

- Empty config on first run is expected; add your own cameras and storage path.
- Different machines → different cameras, presets, and disk locations — nothing machine-specific is shipped in git.
- Electron offline installers are **Phase 6** (after this native bootstrap is solid).
