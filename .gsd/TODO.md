# TODO.md — Backlog & Open Questions

## Open User Clarifications
- [ ] **Frontend Brand Spelling:** Confirm `"TNS Surveillance"` (standard English spelling) vs literal `"TNS survilliance"`.
- [ ] **Additional UI Edits (Phase 4):** Confirm if any layout, dashboard, theme colors, or page changes are desired beyond replacing all Viseron text/logos with `"TNS Surveillance"` and `assets/tns-logo.png`.
- [ ] **Windows Installer Format (Phase 5):** Confirm Inno Setup (`.exe`) vs MSIX/WiX, and offline bundle vs online download for PostgreSQL/FFmpeg/Python.
- [ ] **Ubuntu Installer Format (Phase 5):** Confirm `.deb` package vs standalone `install.sh` (or both).
- [ ] **Python Runtime Version:** Confirm pinning Python 3.11 or 3.12 venv for native ML dependencies (`torch`, `dlib`, `fast-alpr`, `ultralytics`).

## Technical Follow-Ups
- [ ] Verify Windows `SharedMemory` behavior under `spawn` in `tns/helpers/mprt_monkeypatch.py` and `tns/domains/camera/shared_frames.py`.
- [ ] Check `tns/components/ffmpeg/` Windows DirectShow / D3D11VA / NVDEC flags.
- [ ] Audit `tns/components/storage/alembic/` migrations on native Windows PostgreSQL 16.
