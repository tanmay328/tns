---
phase: 4
plan: 2
wave: 1
depends_on: []
files_modified:
  - viseron/frontend/src/hooks/UseTitle.tsx
  - viseron/frontend/src/components/editor/Editor.tsx
  - viseron/frontend/src/pages/settings/SystemEvents.tsx
  - viseron/frontend/src/components/tuning/config/LabelsSection.tsx
  - viseron/frontend/src/components/tuning/config/MiscellaneousSection.tsx
  - viseron/frontend/src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx
  - viseron/frontend/src/lib/messages.ts
  - viseron/frontend/tests/mocks/wsHandlers.ts
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "Document titles set via `useTitle(...)` display `<Page> | TNS Surveillance` instead of `| Viseron`"
    - "User-facing copy in Config Editor restart dialogs, System Events description, Tuning tooltips (LabelsSection, MiscellaneousSection), and ONVIF Date & Time description uses \"TNS Surveillance\""
    - "WebSocket restart command emits `{ type: \"restart_tns\" }` matching backend `tns.components.webserver.websocket_api.commands` (`@websocket_command({vol.Required(\"type\"): \"restart_tns\"})`), and MSW `wsHandlers.ts` handles `restart_tns`"
  artifacts:
    - "viseron/frontend/src/hooks/UseTitle.tsx formats document.title with `| TNS Surveillance`"
    - "viseron/frontend/src/lib/messages.ts sends `type: \"restart_tns\"` (preserving `restartViseron` export for backward compatibility plus exporting `restartTns`)"
    - "viseron/frontend/tests/mocks/wsHandlers.ts handles `case \"restart_tns\":`"
  key_links:
    - "Editor.tsx calls `restartViseron(connection)` -> `lib/commands.ts` -> `lib/messages.ts` -> sends `{ type: \"restart_tns\" }` aligned with backend `commands.py:418`"
---

# Plan 4.2: User-Facing Copy Rebrand & `restart_tns` WebSocket Protocol Alignment

## Objective
Replace all user-facing `"Viseron"` text in document titles, configuration editor restart dialogs, system events copy, and camera/ONVIF tuning tooltips with **"TNS Surveillance"**, and fix the WebSocket protocol mismatch so the frontend sends `{ type: "restart_tns" }` matching the rebranded Python backend.

Purpose: Eliminate stale `"Viseron"` wording in operational dialogs/tooltips and fix the broken WebSocket restart command (`restart_viseron` -> `restart_tns`) while keeping internal TypeScript/test symbols (`ViseronContext`, `viseronOverrides`, `restartViseron` function alias) backward-compatible.
Output: 8 updated TypeScript/TSX files cleanly passing ESLint, `tsc`, Prettier, and Vitest.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/4/RESEARCH.md
- viseron/frontend/src/hooks/UseTitle.tsx
- viseron/frontend/src/components/editor/Editor.tsx
- viseron/frontend/src/pages/settings/SystemEvents.tsx
- viseron/frontend/src/components/tuning/config/LabelsSection.tsx
- viseron/frontend/src/components/tuning/config/MiscellaneousSection.tsx
- viseron/frontend/src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx
- viseron/frontend/src/lib/messages.ts
- viseron/frontend/tests/mocks/wsHandlers.ts

## Tasks

<task type="auto">
  <name>Rebrand page titles, editor dialogs, system events, and tuning tooltips to TNS Surveillance</name>
  <files>
    viseron/frontend/src/hooks/UseTitle.tsx
    viseron/frontend/src/components/editor/Editor.tsx
    viseron/frontend/src/pages/settings/SystemEvents.tsx
    viseron/frontend/src/components/tuning/config/LabelsSection.tsx
    viseron/frontend/src/components/tuning/config/MiscellaneousSection.tsx
    viseron/frontend/src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx
  </files>
  <action>
    Update user-facing strings across these 6 files while preserving existing component props, TypeScript symbols (`ViseronContext`), and formatting rules:
    1. `viseron/frontend/src/hooks/UseTitle.tsx`: change `` document.title = `${title} | Viseron`; `` to `` document.title = `${title} | TNS Surveillance`; ``.
    2. `viseron/frontend/src/components/editor/Editor.tsx`:
       - Line 193: `"Are you sure you want to restart TNS Surveillance?"`
       - Line 195: fix typo `"synxat"` -> `"syntax"` (`You have syntax errors in your config. ${text}`)
       - Line 197: `` `You have unsaved changes to your config. Do you want to restart TNS Surveillance anyway?` ``
       - Line 366: `<DialogTitle id="alert-dialog-title">Restart TNS Surveillance.</DialogTitle>`
    3. `viseron/frontend/src/pages/settings/SystemEvents.tsx`:
       - Line 123: `"fired since the last restart of TNS Surveillance."`
    4. `viseron/frontend/src/components/tuning/config/LabelsSection.tsx`:
       - Line 47: `"Labels are used to tell TNS Surveillance what objects to look for and keep recordings of. The available labels depends on what detection model you are using."`
    5. `viseron/frontend/src/components/tuning/config/MiscellaneousSection.tsx`:
       - Line 158: `"The TNS Surveillance configuration for this component based on the camera you choose."`
    6. `viseron/frontend/src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx`:
       - Line 58: `"Manage ONVIF camera date and time settings. Browser Time is a time marker based on the timezone you select in your TNS Surveillance profile."`
    7. Format the 6 modified files with Prettier (`npx prettier --write ...`) so LF endings and import order match `.prettierrc.json`.

    AVOID: Renaming `ViseronContext` or `viseron` local variables here because 19+ untouched files and `tests/utils/renderWithContext.tsx` rely on `ViseronContext`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/hooks/UseTitle.tsx src/components/editor/Editor.tsx src/pages/settings/SystemEvents.tsx src/components/tuning/config/LabelsSection.tsx src/components/tuning/config/MiscellaneousSection.tsx src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/hooks/UseTitle.tsx src/components/editor/Editor.tsx src/pages/settings/SystemEvents.tsx src/components/tuning/config/LabelsSection.tsx src/components/tuning/config/MiscellaneousSection.tsx src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    All 6 UI files use "TNS Surveillance" in user-facing titles/copy/tooltips and pass Prettier + ESLint cleanly.
  </done>
</task>

<task type="auto">
  <name>Update WebSocket restart command to restart_tns in messages and MSW handlers</name>
  <files>
    viseron/frontend/src/lib/messages.ts
    viseron/frontend/tests/mocks/wsHandlers.ts
  </files>
  <action>
    1. In `viseron/frontend/src/lib/messages.ts`, update `restartViseron()` (lines 133-137) so its returned payload is `{ type: "restart_tns" }`, and export `export const restartTns = restartViseron;` so existing callers (`src/lib/commands.ts` importing `messages.restartViseron()`) emit `"restart_tns"` without breaking any imports.
    2. In `viseron/frontend/tests/mocks/wsHandlers.ts` (line 133), change `case "restart_viseron":` to `case "restart_tns":` so MSW WebSocket mocks enforce the updated protocol.
    3. Format both files with Prettier and verify ESLint + `tsc` + Vitest tests covering editor/WS pass.

    AVOID: Leaving `type: "restart_viseron"` in `messages.ts` because backend `viseron/tns/components/webserver/websocket_api/commands.py` only registers `"restart_tns"`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/lib/messages.ts tests/mocks/wsHandlers.ts; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/lib/messages.ts tests/mocks/wsHandlers.ts; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx vitest run tests/context/AuthContext.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "m=open('viseron/frontend/src/lib/messages.ts',encoding='utf-8').read(); w=open('viseron/frontend/tests/mocks/wsHandlers.ts',encoding='utf-8').read(); assert '\"restart_tns\"' in m and '\"restart_viseron\"' not in m and 'restartTns' in m and 'restartViseron' in m; assert '\"restart_tns\"' in w and '\"restart_viseron\"' not in w; print('OK restart_tns aligned')"
  </verify>
  <done>
    `messages.ts` emits `{ type: "restart_tns" }`, `wsHandlers.ts` handles `"restart_tns"`, and `tsc` + `eslint` + `prettier --check` + Vitest pass.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `UseTitle.tsx` appends `| TNS Surveillance`
- [ ] `Editor.tsx`, `SystemEvents.tsx`, `LabelsSection.tsx`, `MiscellaneousSection.tsx`, and `DeviceSystemDateAndTime.tsx` contain `"TNS Surveillance"` and zero user-facing `"Viseron"` strings
- [ ] `messages.ts` sends `"restart_tns"` and `wsHandlers.ts` handles `"restart_tns"`

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in tests
