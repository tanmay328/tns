# TODO.md — Active Backlog & Follow-Ups

> Updated 2026-12-17 (Phase 5.12 catch-up). Phase 5.10 audit items below remain useful as ongoing regression checks.

## Immediate (Phase 5.12 wrap)

- [ ] **Commit Phase 5.12** when user requests: analytics / tripwire / compute / recordings UI / tests / alembic / guide diffs (see `.gsd/phases/5.12/HANDOFF.md`).
- [ ] **Rebuild** `viseron/frontend` production `dist/` after UI changes if serving without Vite.
- [ ] **Alembic** on real PG for `c4a91e2b7d10` analytics trigger enums.
- [ ] **Focused verify:** pytest analytics/compute/tripwire/snapshot suites + Vitest `components/recording/*`.

## Next Product Phase

- [ ] **Phase 5.11 (`/plan 5.11`) — Granular Per-User RBAC** (`REQ-20`, `DECISION-010`). Do not reuse 5.11 for analytics follow-ups.

## Active Cross-Platform Follow-Ups

- [ ] **Phase 5.10 / 5.12 Regression:** Spot-check 7 recording modes, hourly `.mp4` compaction, retention, Events/Timeline, Option C idle wake, analytics off-by-default, and Compute tab save/restart on a single TNS instance.
- [ ] **Linux Verification Gate (`.gsd/LINUX_VERIFICATION.md`):**
  - Run full backend `pytest tests` on Ubuntu Linux (`localhost:55432` stopped) with `pytest-alembic` installed (`test_migrations.py`).
  - Guard `datetime.datetime.fromtimestamp(...)` overflow in `viseron/tns/components/webserver/api/v1/events.py` for large `time_to` values on Windows CRT.
  - Guard zero elapsed frame interval in `viseron/tns/domains/object_detector/__init__.py` (`ZeroDivisionError`).
  - Triage `tests/helpers/test_filter.py::test_should_store` and `tests/components/webserver/api/v1/test_tune.py` on Ubuntu Linux.
- [ ] **Phase 6 Packaging Prep:** Ensure prebuilt `dlib` wheels for Python 3.12 (Windows x64 & Ubuntu x86_64) are verified for the 100% offline bundle.

## Ops Reminders

- Only one `npm run dev` / `python -m tns` at a time (`WinError 10048` otherwise).
- ONVIF `GetStreamUri` timeouts can be ignored if Live RTSP works.
- Draw tripwires under **Per-Camera Overrides**, not global-only Analytics.
