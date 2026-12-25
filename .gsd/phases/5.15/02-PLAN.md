---
phase: 5.15
plan: 02
wave: 1
depends_on: []
files_modified:
  - viseron/tns/domains/events/__init__.py
  - viseron/tns/domains/events/registry.py
  - viseron/tns/components/storage/models.py
  - viseron/tns/components/storage/alembic/versions/a1b2c3d4e5f6_widen_recording_trigger_types_to_string.py
  - viseron/tns/components/webserver/api/v1/events.py
  - viseron/tests/domains/events/test_event_type_registry.py
autonomous: true
---

# Plan 5.15.02: Extensible Event Type Registry & Backward-Compatible DB Migration

## Objective
Replace the closed PostgreSQL `triggertypes` enum bottleneck with a dynamic, plugin-friendly `EventTypeRegistry` and `VARCHAR(64)` storage columns so future AI scenarios (`fighting`, `door_open`, `fall_detected`, custom customer plugins) plug in with **zero DB migrations** — while preserving 100% compatibility with today's afternoon work (`e2a7c4b9d1f3` `trigger_direction`, `f3b8d5c2a1e4` `tripwire_events`, `TriggerTypes` Python enum constants, and all existing recordings rows).

## Context
- `viseron/tns/components/storage/models.py` (`TriggerTypes`, `Recordings.trigger_type`, `Recordings.initial_trigger_type`, `Recordings.trigger_direction`, `TripwireEvents`)
- Latest Alembic chain verified on disk:
  `c4a91e2b7d10` -> `d8f1a2c3e4b5` -> `e2a7c4b9d1f3` (`trigger_direction`) -> **`f3b8d5c2a1e4` (`tripwire_events` HEAD)**
- **Critical PG detail:** `c4a91e2b7d10` stored uppercase enum labels (`'TRESPASS'`, `'PEOPLE_COUNTER'`, `'LICENSE_PLATE'`, etc.) in `triggertypes`. Migration MUST normalize with `LOWER(col::text)` so existing rows match lowercase registry keys cleanly.
- `viseron/tns/components/webserver/api/v1/events.py` (`EventsAPIHandler`)
- `viseron/tests/components/webserver/api/v1/test_tripwire_events_and_people_counter.py` (must stay green!)

## Tasks

<task type="auto">
  <name>Create EventTypeRegistry and expose GET /api/v1/events/types</name>
  <files>viseron/tns/domains/events/__init__.py, viseron/tns/domains/events/registry.py, viseron/tns/components/webserver/api/v1/events.py</files>
  <action>
    Create `viseron/tns/domains/events/registry.py` (and `__init__.py` re-export):
    - `EventTypeSpec` frozen dataclass:
      - `event_type: str` (validated regex `^[a-z][a-z0-9_]{1,63}$`)
      - `display_name: str`
      - `category: str` (`"core"` | `"analytics"` | `"custom"`)
      - `storage_subdir: str | None` (`None` = standard recordings folder; string e.g. `"trespass"` = `event_clips/<subdir>/<camera>/`)
      - `source_component: str`
      - `supports_snapshots: bool = False`
      - `supports_direction: bool = False`
      - `default_enabled: bool = False`
    - `EventTypeRegistry` (thread-safe via `threading.RLock`) with:
      - `register(spec, *, allow_override=False)` (raises `ValueError` on invalid slug or conflicting re-registration with different spec unless `allow_override=True`)
      - `unregister(event_type)` (safe on plugin unload)
      - `get(event_type) -> EventTypeSpec | None`
      - `list_all() -> list[EventTypeSpec]`
      - `normalize_event_type(value: str | Enum | None) -> str | None` (accepts `TriggerTypes`, uppercase PG strings like `"TRESPASS"`, or lowercase slugs and returns normalized lowercase key)
    - Pre-register the 6 existing built-in types on default registry initialization:
      - `motion`, `object`, `manual` (`category="core"`, `storage_subdir=None`)
      - `trespass`, `people_counter` (`category="analytics"`, `supports_snapshots=True`, `supports_direction=(event_type == "people_counter")`, `storage_subdir=event_type`)
      - `license_plate` (`category="analytics"`, `supports_snapshots=True`, `storage_subdir="license_plate"`)
    - Add route `GET /api/v1/events/types` (`requires_role: [Role.ADMIN, Role.WRITE, Role.READ]`) in `EventsAPIHandler` returning JSON `{"event_types": [...]}` from the global registry.
    - Note: place route pattern BEFORE `/events/(?P<camera_identifier>...)` so `"types"` is never captured as a camera identifier!
  </action>
  <verify>.\.venv\Scripts\python.exe -c "from tns.domains.events.registry import get_event_type_registry, EventTypeSpec; r = get_event_type_registry(); assert 'trespass' in {s.event_type for s in r.list_all()}; assert r.normalize_event_type('PEOPLE_COUNTER') == 'people_counter'; print('ok')"</verify>
  <done>`EventTypeRegistry` validates slugs, prevents accidental conflicts, normalizes enum/uppercase values, pre-registers all 6 existing types, and `GET /api/v1/events/types` is registered before the dynamic camera route.</done>
</task>

<task type="auto">
  <name>Migrate Recordings trigger columns to VARCHAR(64) chained off f3b8d5c2a1e4</name>
  <files>viseron/tns/components/storage/models.py, viseron/tns/components/storage/alembic/versions/a1b2c3d4e5f6_widen_recording_trigger_types_to_string.py, viseron/tests/domains/events/test_event_type_registry.py</files>
  <action>
    - Generate a unique Alembic revision ID (replace placeholder `a1b2c3d4e5f6` with a real hex id if preferred) with `down_revision = "f3b8d5c2a1e4"` (HEAD of today's `tripwire_events` migration!).
    - In `upgrade()`:
      - Inspect column types on `recordings`.
      - On PostgreSQL: convert `trigger_type` and `initial_trigger_type` to `VARCHAR(64)` via `USING LOWER(<col>::text)` (safe if already `VARCHAR`, idempotent!). Also keep `triggertypes` DB enum intact for safe rollback (do NOT drop it abruptly if downgrade may run).
      - On SQLite / non-PG dialects (used by tests): use `batch_alter_table` or no-op if already string-compatible.
      - Create index `idx_recordings_trigger_type` on `recordings (trigger_type)` if missing.
    - In `models.py`:
      - Keep `class TriggerTypes(Enum):` intact as a backward-compatible constant namespace (do NOT delete it — 12 backend modules import it!).
      - Add a SQLAlchemy `TypeDecorator` (`FlexibleTriggerType(TypeDecorator)`) backed by `String(64)`:
        - `process_bind_param`: accepts `TriggerTypes` enum OR any registered/custom string slug (stores lowercase string, validates non-empty <= 64 chars).
        - `process_result_value`: returns `TriggerTypes(val)` when `val` matches a known built-in member (so existing callers checking `rec.trigger_type == TriggerTypes.PEOPLE_COUNTER` keep passing unchanged!), and returns the plain `str` for custom future event types like `"fighting"` or `"door_open"`!
      - Do NOT alter `Recordings.trigger_direction` or `TripwireEvents`.
    - Add `viseron/tests/domains/events/test_event_type_registry.py` testing:
      1. Registering a synthetic custom event type (`custom_door_open`) succeeds and appears in `list_all()`.
      2. Invalid slug (`"Bad Type!"`, empty string) and conflicting duplicate registration raise `ValueError`.
      3. `FlexibleTriggerType` round-trips built-in `TriggerTypes.TRESPASS` -> `"trespass"` -> `TriggerTypes.TRESPASS`, uppercase `"MOTION"` -> `"motion"` -> `TriggerTypes.MOTION`, AND custom `"custom_fighting"` -> `"custom_fighting"` -> `"custom_fighting"` on a real SQLite table.
      4. `unregister()` cleanly removes custom types without affecting built-ins.
      5. Route ordering check verifying `/events/types` matches the types handler, not `camera_identifier="types"`.
  </action>
  <verify>.\.venv\Scripts\pytest.exe viseron/tests/domains/events/test_event_type_registry.py viseron/tests/components/webserver/api/v1/test_tripwire_events_and_people_counter.py -q</verify>
  <done>Migration chains cleanly from `f3b8d5c2a1e4`, `FlexibleTriggerType` preserves all built-in enum comparisons AND supports arbitrary custom strings, and both new + today's tripwire/people-counter test suites pass.</done>
</task>

## Success Criteria
- [ ] Single Alembic head chained off `f3b8d5c2a1e4`; `trigger_direction` and `TripwireEvents` untouched.
- [ ] Existing PG uppercase enum rows convert cleanly via `LOWER(col::text)`.
- [ ] Custom event types (`custom_door_open`, `fighting`) round-trip through SQLAlchemy with zero migrations.
- [ ] `GET /api/v1/events/types` returns built-in + dynamically registered types without colliding with `/events/<camera_identifier>`.
