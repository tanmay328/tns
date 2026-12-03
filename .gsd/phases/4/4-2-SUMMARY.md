---
phase: 4
plan: 2
completed_at: 2026-12-03T22:42:30+05:30
duration_minutes: 5
---

# Summary: User-Facing Copy Rebrand & `restart_tns` WebSocket Protocol Alignment

## Results
- 2 tasks completed across 8 files in `viseron/frontend/`
- All verifications passed (`prettier --check`, `eslint`, `tsc --pretty --noEmit`, Vitest, and Python protocol/copy assertions)
- Both task commits landed in `viseron/` (`00b11e24`, `e8614167`)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Rebrand page titles, editor dialogs, system events, and tuning tooltips to TNS Surveillance | `00b11e24` | ✅ |
| 2 | Update WebSocket restart command to `restart_tns` in messages and MSW handlers | `e8614167` | ✅ |

## Deviations Applied
None — executed as planned.

## Files Changed
- `viseron/frontend/src/hooks/UseTitle.tsx` — Updated `document.title` suffix from `| Viseron` to `| TNS Surveillance`.
- `viseron/frontend/src/components/editor/Editor.tsx` — Rebranded restart confirmation text and dialog title to `"TNS Surveillance"`, and fixed the `"synxat"` -> `"syntax"` typo.
- `viseron/frontend/src/pages/settings/SystemEvents.tsx` — Updated event log subtitle from `"Viseron"` to `"TNS Surveillance"`.
- `viseron/frontend/src/components/tuning/config/LabelsSection.tsx` — Updated Labels tooltip text to `"TNS Surveillance"`.
- `viseron/frontend/src/components/tuning/config/MiscellaneousSection.tsx` — Updated Configurations tooltip text to `"TNS Surveillance"`.
- `viseron/frontend/src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx` — Updated Date & Time `DESC` string from `"Viseron profile"` to `"TNS Surveillance profile"`.
- `viseron/frontend/src/lib/messages.ts` — Updated `restartViseron()` payload from `{ type: "restart_viseron" }` to `{ type: "restart_tns" }` (matching backend `viseron/tns/components/webserver/websocket_api/commands.py:418`) and exported `export const restartTns = restartViseron;` for backward-compatible callers.
- `viseron/frontend/tests/mocks/wsHandlers.ts` — Updated MSW WebSocket `switch (type)` handler from `case "restart_viseron":` to `case "restart_tns":`.

## Verification
- Task 1 `npx prettier --check` on the 6 modified UI files: ✅ Passed (`All matched files use Prettier code style!`)
- Task 1 `npx eslint` on the 6 modified UI files: ✅ Passed (exit code 0)
- Task 2 `npx prettier --check src/lib/messages.ts tests/mocks/wsHandlers.ts`: ✅ Passed (`All matched files use Prettier code style!`)
- Task 2 `npx eslint src/lib/messages.ts tests/mocks/wsHandlers.ts`: ✅ Passed (exit code 0)
- TypeScript check (`npm run lint:types` / `tsc --pretty --noEmit`): ✅ Passed (exit code 0)
- Vitest (`npx vitest run tests/context/AuthContext.test.tsx tests/lib/websocketsServerControlled.test.ts tests/mocks/handlers.test.ts`): ✅ Passed (`Test Files 3 passed (3)`, `Tests 31 passed (31)`)
- Python must-have check across all 8 files (`ALL MUST-HAVES VERIFIED`): ✅ Passed
