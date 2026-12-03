---
phase: 5
plan: 1
completed_at: 2026-12-04T02:11:30+05:30
---

# Summary: Live Grid Layout UI (`4, 8, 16, 32, 48, 64` Matrix)

## Results
- 3 tasks completed
- All verifications passed (`npm run lint:types`, `npx eslint ...`, `npx vitest run tests/pages/LiveGrid.test.tsx`, `npx vitest run tests/components/player/LivePlayer.test.tsx`)
- Preserved existing `LivePlayer`, `VideoRTC`, `/live` WebSocket proxy URL construction, `MjpegPlayer`, `CameraPlayer`, `PlayerGrid`, `CustomGridLayout`, and `useGridLayoutStore` persistence cleanly

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Add numeric matrix presets (`4`, `8`, `16`, `32`, `48`, `64`) and `SurveillanceGridMatrix` component | deferred (parallel Wave 1 safety — no `git commit` inside `viseron/`) | ✅ |
| 2 | Integrate matrix presets into `GridLayoutSelectorDialog.tsx` and `Live.tsx` | deferred (parallel Wave 1 safety — no `git commit` inside `viseron/`) | ✅ |
| 3 | Add Vitest coverage in `viseron/frontend/tests/pages/LiveGrid.test.tsx` | deferred (parallel Wave 1 safety — no `git commit` inside `viseron/`) | ✅ |

## Deviations Applied
- [Rule 1 - Bug] Updated `SurveillanceGridMatrix.tsx` to derive `safePage` from `(page, slotCount)` state instead of syncing via `useEffect` (`setPage`), avoiding `react-hooks/set-state-in-effect` and stale pagination state across `slotCount` switches.
- [Rule 2 - Missing Critical] Updated `needsMainSlot` and `MenuProvider` custom-layout checks in `GridLayoutSelectorDialog.tsx` and `Live.tsx` to exclude numeric matrix layouts (`isNumericGridLayout`), preventing the Apply button from disabling when selecting a matrix preset without a main camera and hiding custom-only `"Set as Main Camera"` menu items in matrix mode.
- [Rule 3 - Blocking] Added a local `IntersectionObserverMock` inside `LiveGrid.test.tsx` so opening `CameraPickerDialog` (which mounts `CameraCard` / `UseOnScreen`) runs cleanly under jsdom without touching shared test setup files outside plan scope.

## Files Modified / Created
- `viseron/frontend/src/types/GridLayoutTypes.ts` (modified) — Added `NumericGridLayoutType` (`"4" | "8" | "16" | "32" | "48" | "64"`), `NUMERIC_GRID_LAYOUTS`, `NUMERIC_GRID_LAYOUT_TYPES`, `isNumericGridLayout`, `getNumericGridSlotCount`, and `GRID_LAYOUT_NAMES` labels while keeping `"auto"`, `"3plus1"`, `"lshape"`, `"square_center"`, and `"2plus1"`.
- `viseron/frontend/src/stores/GridLayoutStore.ts` (modified) — Updated `setLayout` to clear custom `mainSlot`/`sideSlots` bindings when switching to `"auto"` or numeric matrix presets, and kept `layoutConfig.type` synchronized in `setCurrentLayout`.
- `viseron/frontend/src/components/player/grid/SurveillanceGridMatrix.tsx` (created) — Added `MATRIX_LAYOUT_SPECS` (`4, 8, 16, 32, 48, 64`), responsive CSS grid layout, pagination controls (`Previous camera page` / `Next camera page` / `Page X of Y (N cameras)`), and clickable `Empty Slot` placeholders invoking `onEmptySlotClick` / `onAddCamera`.
- `viseron/frontend/src/components/player/grid/GridLayoutSelectorDialog.tsx` (modified) — Added dedicated `"Matrix Presets"` (`4, 8, 16, 32, 48, 64`) section with grid preview thumbnails alongside `"Adaptive & Custom Layouts"`, added matrix descriptions, refreshed dialog state on open, and exempted matrix presets from `needsMainSlot`.
- `viseron/frontend/src/pages/Live.tsx` (modified) — Added quick matrix preset toolbar (`Auto, 4, 8, 16, 32, 48, 64` + `Layouts` + `Select Cameras`), routed numeric layouts to `<SurveillanceGridMatrix />` using existing `CameraPlayer` (`LivePlayer` / `MjpegPlayer` + `/live?src=...`), wired empty-slot clicks to `CameraPickerDialog`, and retained `PlayerGrid` / `CustomGridLayout` for `auto` and custom layouts.
- `viseron/frontend/tests/pages/LiveGrid.test.tsx` (created) — Added 10 Vitest tests covering exact slot counts (`4, 8, 16, 32, 48, 64`), 6-camera pagination across 2 pages on `slotCount=4`, empty slot click callbacks, `GridLayoutSelectorDialog` matrix preset selection, and `Live` page matrix integration preserving `/live?src=...` and toggling back to `Auto`.
- `.gsd/phases/5/5-1-SUMMARY.md` (created) — Phase 5 Plan 5.1 execution summary.

## Verification Outputs (Run After Final Edit)
- `Push-Location viseron\frontend; try { npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }`:
  - Exit code `0` (`tsc --pretty --noEmit` completed with zero errors).
- `Push-Location viseron\frontend; try { npx eslint src/pages/Live.tsx src/components/player/grid/SurveillanceGridMatrix.tsx src/components/player/grid/GridLayoutSelectorDialog.tsx src/types/GridLayoutTypes.ts src/stores/GridLayoutStore.ts tests/pages/LiveGrid.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }`:
  - Exit code `0` (0 errors, 0 warnings across all 6 files).
- `Push-Location viseron\frontend; try { npx vitest run tests/pages/LiveGrid.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }`:
  - Exit code `0` (`Test Files  1 passed (1)`, `Tests  10 passed (10)`).
- `Push-Location viseron\frontend; try { npx vitest run tests/components/player/LivePlayer.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }`:
  - Exit code `0` (`Test Files  1 passed (1)`, `Tests  1 passed (1)`).
