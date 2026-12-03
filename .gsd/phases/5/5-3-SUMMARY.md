---
phase: 5
plan: 3
completed_at: 2026-12-04T02:08:15+05:30
---

# Summary: Plan 5.3 — Enhanced Surveillance Logs UI (`Settings → Logs`)

## Results
- 2 tasks completed
- All verifications passed (`eslint`, `tsc --noEmit`, `prettier --check`, `vitest`)
- Git commits deferred per nested-repo parallel safety constraint (`5.1`, `5.2`, `5.3` running concurrently inside `viseron/`)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Port enhanced log filters, camera dropdown, and Live Refresh controls into `Logs.tsx` | deferred (parallel safety) | ✅ |
| 2 | Add Vitest suite for enhanced Logs filters in `Logs.test.tsx` | deferred (parallel safety) | ✅ |

## What Was Implemented
1. **`viseron/frontend/src/pages/settings/Logs.tsx`**:
   - Preserved existing `useLogs` hook (`/api/v1/logger/logs`), `Latest Lines` selector (`100`–`5000`), `@tanstack/react-virtual` virtualized row rendering, search input, Play/Pause live logging button (`START LIVE LOGGING` / `STOP LIVE LOGGING`), scroll-to-top/bottom FABs, and copy-to-clipboard action.
   - Added **Live Refresh** `<Switch>` implementing non-overlapping fast polling (`1000ms` recursive `setTimeout` waiting for `await refetch()` to settle before scheduling the next poll, alongside standard `3000ms` Play/Pause polling).
   - Added **`"Show all logs"` / `"Camera only"`** toggle `<Switch>` with `slotProps.input["aria-label"]` filtering camera-related logs (`camera`, `ffmpeg`, `gstreamer`, `go2rtc`, `recorder`, `motion_detector`, `object_detector`, `face_recognition`, `license_plate`, `rtsp://`, and configured camera identifiers/friendly names).
   - Added dynamic **Camera** dropdown (`All Cameras` + friendly names/identifiers populated strictly from `useCamerasAll().combinedData`, with zero `useNVRs`/`useRooms` dependencies).
   - Added **Event Category** dropdown (`All Events`, `Object Detections`, `Motion Events`, `Camera Lifecycle & Updates`, `Connection Status`, `Recordings & Snapshots`) and corresponding event-type badge + camera source column in `LogLine`.
   - Updated **Level** filter (`All Levels`, `CRITICAL`, `ERROR`, `WARNING`, `INFO`, `DEBUG`) to apply immediately both client-side and via `useLogs` (with `placeholderData` keeping previous data visible during refetch).
   - Added **Hide tracebacks** `<Switch>` (enabled by default) to filter unparsed stack-frame lines and Python code/traceback dumps while allowing inspection when toggled off.
   - Added ANSI escape sequence stripping (`cleanAnsi`) in both row rendering and clipboard copy output.
   - Derived `cameraList` and `displayLogs` via `useMemo` with zero `setState` calls in `useEffect` (compliant with React 19 `react-hooks/set-state-in-effect`).

2. **`viseron/frontend/tests/pages/Logs.test.tsx`**:
   - Added 3 Vitest tests covering rendering of all enhanced controls and dynamic camera dropdown options from `/api/v1/cameras`, filtering by Camera Only / Camera / Level / Event Category / Search + Clear Filters, ANSI stripping, Hide tracebacks toggle, sanitized clipboard copy, Play/Pause toggle, and Live Refresh non-overlapping polling.

## Deviations Applied
- [Rule 1 - Bug] Updated `<Switch>` accessibility prop in `Logs.tsx` from `inputProps` to `slotProps={{ input: { "aria-label": ... } }}` after initial Vitest DOM output showed MUI v7 `<Switch>` ignores `inputProps`.
- [Rule 3 - Formatting] Ran `npx prettier --write` on `src/pages/settings/Logs.tsx` and `tests/pages/Logs.test.tsx` and re-ran all checks afterwards.

## Files Changed
- `viseron/frontend/src/pages/settings/Logs.tsx` (modified)
- `viseron/frontend/tests/pages/Logs.test.tsx` (created)
- `.gsd/phases/5/5-3-SUMMARY.md` (created)

## Verification
All commands run inside `viseron\frontend` after the final edit:
- `npx eslint src/pages/settings/Logs.tsx`: ✅ Passed (exit code `0`)
- `npx eslint tests/pages/Logs.test.tsx`: ✅ Passed (exit code `0`)
- `npm run lint:types` (`tsc --pretty --noEmit`): ✅ Passed (exit code `0`)
- `npx prettier --check src/pages/settings/Logs.tsx tests/pages/Logs.test.tsx`: ✅ Passed (`All matched files use Prettier code style!`, exit code `0`)
- `npx vitest run tests/pages/Logs.test.tsx`: ✅ Passed (`Test Files 1 passed (1)`, `Tests 3 passed (3)`)
