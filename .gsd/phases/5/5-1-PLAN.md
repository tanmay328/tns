---
phase: 5
plan: 1
wave: 1
depends_on: []
files_modified:
  - viseron/frontend/src/types/GridLayoutTypes.ts
  - viseron/frontend/src/stores/GridLayoutStore.ts
  - viseron/frontend/src/components/player/grid/SurveillanceGridMatrix.tsx
  - viseron/frontend/src/components/player/grid/GridLayoutSelectorDialog.tsx
  - viseron/frontend/src/pages/Live.tsx
  - viseron/frontend/tests/pages/LiveGrid.test.tsx
autonomous: true
gap_closure: false
must_haves:
  truths:
    - "Live view (/live) supports high-density surveillance matrix presets (4, 8, 16, 32, 48, 64) alongside auto/custom layouts using existing LivePlayer/VideoRTC streaming logic"
    - "Selecting a matrix size paginates cameras across pages, renders empty slots cleanly, and persists selection in GridLayoutStore"
    - "All existing and new frontend Vitest tests, ESLint, and TypeScript checks pass"
  artifacts:
    - "viseron/frontend/src/components/player/grid/SurveillanceGridMatrix.tsx exists"
    - "viseron/frontend/src/pages/Live.tsx integrates SurveillanceGridMatrix for numeric matrix presets"
    - "viseron/frontend/tests/pages/LiveGrid.test.tsx passes under Vitest"
  key_links:
    - "Live.tsx reads numeric slot preset (4|8|16|32|48|64) from useGridLayoutStore and renders SurveillanceGridMatrix with existing CameraPlayer"
---

# Plan 5.1: Live Grid Layout UI (`4, 8, 16, 32, 48, 64` Matrix)

## Objective
Port the high-density `SurveillanceGridMatrix` UI and `4, 8, 16, 32, 48, 64` layout presets from `viseron_old` into our `Live.tsx` view while preserving our existing `LivePlayer` / `VideoRTC` (`/live?src=...`) and `MjpegPlayer` streaming logic intact.

## Context
Load these files for context:
- `.gsd/phases/5/RESEARCH.md`
- `viseron_old/viseron/client/src/components/player/grid/SurveillanceGridMatrix.tsx`
- `viseron_old/viseron/client/src/pages/Live.tsx` (lines 798-900)
- `viseron/frontend/src/types/GridLayoutTypes.ts`
- `viseron/frontend/src/stores/GridLayoutStore.ts`
- `viseron/frontend/src/components/player/grid/GridLayoutSelectorDialog.tsx`
- `viseron/frontend/src/pages/Live.tsx`

## Tasks

<task type="auto">
  <name>Add numeric matrix presets and SurveillanceGridMatrix component</name>
  <files>
    viseron/frontend/src/types/GridLayoutTypes.ts
    viseron/frontend/src/stores/GridLayoutStore.ts
    viseron/frontend/src/components/player/grid/SurveillanceGridMatrix.tsx
  </files>
  <action>
    1. Update `viseron/frontend/src/types/GridLayoutTypes.ts` and `GridLayoutStore.ts` to include `"4" | "8" | "16" | "32" | "48" | "64"` in `GridLayoutType` and `GRID_LAYOUT_NAMES` (alongside existing `"auto"`, `"3plus1"`, `"lshape"`, `"square_center"`, `"2plus1"`, `"custom"` so no existing layout breaks).
    2. Create `viseron/frontend/src/components/player/grid/SurveillanceGridMatrix.tsx` referencing `viseron_old`'s matrix component (`MATRIX_LAYOUT_SPECS` for `4, 8, 16, 32, 48, 64`, pagination controls, empty slot placeholders with clean "Configure / Select Camera" trigger via callback).
    AVOID: Modifying `VideoRTC` or `/live` WebSocket URL construction; keep `SurveillanceGridMatrix` strictly a layout/pagination wrapper over `renderPlayer`.
  </action>
  <verify>Push-Location viseron\frontend; npm run lint:types; Pop-Location</verify>
  <done>`SurveillanceGridMatrix.tsx` and updated grid types/store compile cleanly under `tsc --noEmit`.</done>
</task>

<task type="auto">
  <name>Integrate matrix presets into GridLayoutSelectorDialog and Live.tsx</name>
  <files>
    viseron/frontend/src/components/player/grid/GridLayoutSelectorDialog.tsx
    viseron/frontend/src/pages/Live.tsx
  </files>
  <action>
    1. Add a Matrix Presets section (`4, 8, 16, 32, 48, 64`) with grid preview thumbnails inside `GridLayoutSelectorDialog.tsx` alongside existing layouts.
    2. Update `viseron/frontend/src/pages/Live.tsx` to render `<SurveillanceGridMatrix />` when `currentLayout` is one of `"4" | "8" | "16" | "32" | "48" | "64"`, passing our existing `CameraPlayer` (which uses `LivePlayer` / `MjpegPlayer` and our native `/live` proxy) and quick matrix preset buttons or layout selector trigger, while retaining `PlayerGrid` / `CustomGridLayout` for `auto` / `custom` layouts.
    AVOID: Importing `AddCameraDialog` or `viseron_old` NVR/Room stores that do not exist in our codebase; navigate to `/settings/configuration` or open `CameraPickerDialog` for empty slot clicks.
  </action>
  <verify>Push-Location viseron\frontend; npx eslint src/pages/Live.tsx src/components/player/grid/SurveillanceGridMatrix.tsx src/components/player/grid/GridLayoutSelectorDialog.tsx; Pop-Location</verify>
  <done>`Live.tsx` renders `SurveillanceGridMatrix` for `4/8/16/32/48/64` and passes ESLint and `tsc` with zero errors.</done>
</task>

<task type="auto">
  <name>Add Vitest coverage for Live SurveillanceGridMatrix</name>
  <files>
    viseron/frontend/tests/pages/LiveGrid.test.tsx
  </files>
  <action>
    Create `viseron/frontend/tests/pages/LiveGrid.test.tsx` verifying:
    1. `SurveillanceGridMatrix` renders exact slot counts (`4`, `8`, `16`) and paginates properly when camera count exceeds `slotCount` (e.g., 6 cameras on `slotCount=4` renders 4 players on page 1 and 2 players + 2 empty slots on page 2).
    2. Clicking an empty slot invokes `onEmptySlotClick` / `onAddCamera`.
    Run `npx vitest run tests/pages/LiveGrid.test.tsx`.
  </action>
  <verify>Push-Location viseron\frontend; npx vitest run tests/pages/LiveGrid.test.tsx; Pop-Location</verify>
  <done>`LiveGrid.test.tsx` passes all assertions under Vitest.</done>
</task>

## Must-Haves
- [ ] `Live.tsx` supports `4, 8, 16, 32, 48, 64` matrix layouts cleanly via `SurveillanceGridMatrix.tsx`
- [ ] Underlying `LivePlayer` / `VideoRTC` / `/live` proxy logic remains unchanged
- [ ] `LiveGrid.test.tsx`, `eslint`, and `tsc` pass

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
