# TODO.md — Active Backlog & Follow-Ups

> Cleaned on 2026-12-11 (pre-Phase 1 branding/installer/Python questions resolved in `[DECISION-004]` through `[DECISION-011]`).

## Active Cross-Platform Follow-Ups

- [ ] **Phase 5.10 Audit:** Verify all 7 recording modes, hourly `.mp4` compaction, retention/disk quotas, `Events`/`Timeline`/continuous playback, and Option C idle wake-up end-to-end.
- [ ] **Linux Verification Gate (`.gsd/LINUX_VERIFICATION.md`):**
  - Run full backend `pytest tests` on Ubuntu Linux (`localhost:55432` stopped) with `pytest-alembic` installed (`test_migrations.py`).
  - Guard `datetime.datetime.fromtimestamp(...)` overflow in `viseron/tns/components/webserver/api/v1/events.py:105` for large `time_to` values on Windows CRT.
  - Guard zero elapsed frame interval in `viseron/tns/domains/object_detector/__init__.py:574` (`ZeroDivisionError`).
  - Triage `tests/helpers/test_filter.py::test_should_store` and `tests/components/webserver/api/v1/test_tune.py` on Ubuntu Linux.
- [ ] **Phase 6 Packaging Prep:** Ensure prebuilt `dlib` wheels for Python 3.12 (Windows x64 & Ubuntu x86_64) are verified for the 100% offline bundle.
