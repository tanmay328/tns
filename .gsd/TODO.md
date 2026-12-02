# TODO.md — Backlog & Open Questions

## Open User Clarifications
- [ ] **UI Edits (Phase 4):** Specify exact branding, layout, theme, or page changes wanted in `viseron/frontend/`.
- [ ] **Windows Installer Format (Phase 5):** Confirm Inno Setup (`.exe`) vs MSIX/WiX, and whether to bundle PostgreSQL/FFmpeg/Python offline or download during setup.
- [ ] **Ubuntu Installer Format (Phase 5):** Confirm `.deb` package vs standalone `install.sh` (or both).
- [ ] **Python Runtime Version:** Confirm pinning Python 3.11 or 3.12 venv for native ML dependencies (`torch`, `dlib`, `fast-alpr`, `ultralytics`).

## Technical Follow-Ups
- [ ] Verify Windows `SharedMemory` behavior under `spawn` in `viseron/helpers/mprt_monkeypatch.py` and `viseron/domains/camera/shared_frames.py`.
- [ ] Check `viseron/components/ffmpeg/` Windows DirectShow / D3D11VA / NVDEC flags.
- [ ] Audit `viseron/components/storage/alembic/` migrations on native Windows PostgreSQL 16.
