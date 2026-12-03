---
phase: 5
plan: 3
wave: 1
depends_on: []
files_modified:
  - viseron/frontend/src/pages/settings/Logs.tsx
  - viseron/frontend/tests/pages/Logs.test.tsx
autonomous: true
gap_closure: false
must_haves:
  truths:
    - "Settings -> Logs provides Live Refresh toggle, Show all logs / Camera only toggle, dynamic Camera friendly-name dropdown, Event Category filter, and Log Level filter on top of existing /api/v1/logger/logs"
    - "All existing virtualized log list, search, ANSI stripping, and copy-to-clipboard features continue working"
    - "Vitest, ESLint, and tsc pass on Logs.tsx"
  artifacts:
    - "viseron/frontend/src/pages/settings/Logs.tsx updated with viseron_old log filtering and live refresh UX"
    - "viseron/frontend/tests/pages/Logs.test.tsx passes under Vitest"
  key_links:
    - "Logs.tsx populates camera filter options dynamically from useCamerasAll() without depending on viseron_old NVR/Room stores"
---

# Plan 5.3: Enhanced Surveillance Logs UI (`Settings → Logs`)

## Objective
Port the enhanced Surveillance Logs UI options from `viseron_old/viseron/client/src/pages/settings/Logs.tsx` (Live Refresh switch, `"Show all logs"` / `"Camera only"` toggle, dynamic Camera friendly-name dropdown, Event Category filter, and traceback/code filtering) on top of our existing `/api/v1/logger/logs` backend.

## Context
Load these files for context:
- `.gsd/phases/5/RESEARCH.md`
- `viseron_old/viseron/client/src/pages/settings/Logs.tsx`
- `viseron/frontend/src/pages/settings/Logs.tsx`
- `viseron/frontend/src/lib/api/logger.ts`
- `viseron/frontend/src/lib/api/cameras.ts`

## Tasks

<task type="auto">
  <name>Port enhanced log filters, camera dropdown, and Live Refresh controls into Logs.tsx</name>
  <files>
    viseron/frontend/src/pages/settings/Logs.tsx
  </files>
  <action>
    Update `viseron/frontend/src/pages/settings/Logs.tsx` referencing `viseron_old`'s Logs UI:
    1. Keep our existing `useLogs` hook, virtualized row rendering, ANSI color cleaning, search box, copy button, and log level filter (`All Levels`, `CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG`).
    2. Add the **Live Refresh** switch (non-overlapping fast polling toggle alongside Play/Pause), **`"Show all logs"` / `"Camera only"`** toggle switch, **Camera** selector dynamically populated from `useCamerasAll()` (`combinedData` friendly names + identifiers), **Event Category** filter (`All Events`, `Object Detections`, `Motion Events`, `Camera Lifecycle & Updates`, `Connection Status`, `Recordings & Snapshots`), and option to hide noisy raw Python tracebacks.
    AVOID: Importing `useNVRs` or `useRooms` from `viseron_old` because those stores are out of scope; source camera names strictly from `useCamerasAll()`.
    AVOID: React 19 `react-hooks/set-state-in-effect` errors — derive filtered entries via `useMemo` instead of syncing state in `useEffect`.
  </action>
  <verify>Push-Location viseron\frontend; npx eslint src/pages/settings/Logs.tsx; Pop-Location</verify>
  <done>`Logs.tsx` passes ESLint and `tsc` with zero errors.</done>
</task>

<task type="auto">
  <name>Add Vitest suite for enhanced Logs filters</name>
  <files>
    viseron/frontend/tests/pages/Logs.test.tsx
  </files>
  <action>
    Create `viseron/frontend/tests/pages/Logs.test.tsx` verifying:
    1. Logs page renders Live Refresh switch, Camera Only toggle, Level filter, Event Category filter, and Search field.
    2. Filtering by Camera Only / specific camera or Log Level filters visible log rows accurately without crashing.
    Run `npx vitest run tests/pages/Logs.test.tsx` and `npm run lint:types`.
  </action>
  <verify>Push-Location viseron\frontend; npx vitest run tests/pages/Logs.test.tsx; Pop-Location</verify>
  <done>`Logs.test.tsx` passes under Vitest and `tsc --noEmit` exits 0.</done>
</task>

## Must-Haves
- [ ] `Logs.tsx` includes Live Refresh switch, Show All / Camera Only toggle, Camera friendly-name dropdown, Event Category filter, and Level filter
- [ ] Zero dependency on `viseron_old` NVR/Room stores
- [ ] ESLint, `tsc`, and `Logs.test.tsx` pass

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
