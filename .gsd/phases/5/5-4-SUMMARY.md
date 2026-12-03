---
phase: 5
plan: 4
completed_at: 2026-12-04T02:26:00+05:30
duration_minutes: 13
---

# Summary: Plan 5.4 — Frontend 3-Tier Role Labels, Access Requests UI & Route Guards

## Results
- 3 tasks completed and committed atomically inside `viseron/`
- All verifications passed (`tsc --noEmit`, `eslint`, `prettier --check`, and Vitest suites)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Add role labels, access-request API hooks, and request/approval dialogs | `bf658705` | ✅ |
| 2 | Wire 3-tier roles and access requests into Users, User dialogs, and Login | `46e44a29` | ✅ |
| 3 | Enforce Drawer/App playback guards for read users and add Vitest coverage | `f9ccd2f0` | ✅ |

## Deviations Applied
- `[Rule 2 - Missing Critical]` Added an exact boundary bypass (`/\/auth\/access_request(?:$|\?)/`) in `viseron/frontend/src/context/AuthContext.tsx` (`useAuthAxiosInterceptor`) so unauthenticated users on `/login` can submit `POST /api/v1/auth/access_request` while keeping `/auth/access_requests*` admin endpoints protected and preserving all existing token/cookie/refresh logic.
- `[Rule 1 - Bug]` Updated `useApproveAccessRequest` and `useRejectAccessRequest` in `viseron/frontend/src/lib/api/auth.ts` to call `useQueryClient()` from `@tanstack/react-query` instead of the module singleton `queryClient`, ensuring cache invalidation refreshes active queries across both production `QueryClientProvider` and isolated test providers.

## Files Changed
- `viseron/frontend/src/lib/types.ts` - Added `AccessRequest` and `AccessRequestsResponse` types.
- `viseron/frontend/src/lib/api/auth.ts` - Updated `ROLE_LABELS` (`admin` -> `Super Admin`, `write` -> `Live View + Playback`, `read` -> `Live View Only`) and added `useRequestAccess` (plus `useSubmitAccessRequest` alias), `useAccessRequests`, `useApproveAccessRequest`, and `useRejectAccessRequest` targeting `/auth/access_request*` from Plan 5.2.
- `viseron/frontend/src/context/AuthContext.tsx` - Allowed unauthenticated `POST /auth/access_request` calls in the Axios interceptor without altering token/cookie/refresh logic or `auth.enabled === false` behavior.
- `viseron/frontend/src/components/dialog/RequestAccessDialog.tsx` - Ported self-service access request modal allowing `Live View + Playback` (`write`) or `Live View Only` (`read`), excluding `"admin"`.
- `viseron/frontend/src/components/settings/user/ApproveRequestDialog.tsx` - Ported Super Admin review/approval modal with role selector (`write` / `read`) and `assigned_cameras` multi-select.
- `viseron/frontend/src/pages/settings/Users.tsx` - Added 2-tab layout (`Active Users` with friendly `ROLE_LABELS` chips & Camera Access summary; `Access Requests` with pending badge count, `ApproveRequestDialog`, and reject action).
- `viseron/frontend/src/components/settings/user/UserDialog.tsx` - Updated role options to `ROLE_LABELS` (`Super Admin`, `Live View + Playback`, `Live View Only`) and hardened empty camera list selection checkbox state.
- `viseron/frontend/src/components/settings/user/AddUserDialog.tsx` - Updated role options to `ROLE_LABELS` (`Super Admin`, `Live View + Playback`, `Live View Only`).
- `viseron/frontend/src/pages/Login.tsx` - Added `Request Access (Live View / Playback)` trigger and `RequestAccessDialog` while retaining `TNS Surveillance` branding (`TnsLogo`) and existing login/cookie/redirect behavior.
- `viseron/frontend/src/components/header/Drawer.tsx` - Guarded playback items (`Recordings`, `Events`, `Timeline`, `Timelapse`) for `read` users while keeping `TnsLogo` header, `/components` + `/settings` admin section, and `auth.enabled === false` unrestricted fallback intact.
- `viseron/frontend/src/App.tsx` - Wrapped `/recordings`, `/events`, and `/timelapse` in `<RequireRole userRole={["admin", "write"]} />` while preserving `/components`, `/settings/*`, `/cameras/:camera_identifier`, and `auth.enabled === false` behavior.
- `viseron/frontend/tests/pages/UsersRoles.test.tsx` - Added 5 Vitest integration tests covering `ROLE_LABELS`, `Users`, `AddUserDialog`, `UserDialog`, `ApproveRequestDialog`, `Login` + `RequestAccessDialog` under `AuthProvider`, `AppDrawer` role visibility, and `App.tsx` route guards.

## Deferred
- None. (`UserInfo.tsx` on `Profile.tsx` already reads `ROLE_LABELS[user.role]`, so it inherits the new 3-tier labels automatically.)

## Verification
- `npm run lint:types` (`tsc --pretty --noEmit`): ✅ Passed (exit code 0)
- `npx eslint src/lib/types.ts src/lib/api/auth.ts src/context/AuthContext.tsx src/components/dialog/RequestAccessDialog.tsx src/components/settings/user/ApproveRequestDialog.tsx src/pages/settings/Users.tsx src/components/settings/user/UserDialog.tsx src/components/settings/user/AddUserDialog.tsx src/pages/Login.tsx src/components/header/Drawer.tsx src/App.tsx tests/pages/UsersRoles.test.tsx`: ✅ Passed (exit code 0)
- `npx prettier --check ...` (all 12 Plan 5.4 files): ✅ Passed (exit code 0, all matched files use Prettier code style)
- `npx vitest run tests/pages/UsersRoles.test.tsx tests/context/AuthContext.test.tsx tests/components/header/Header.test.tsx tests/pages/Components.test.tsx`: ✅ Passed (4 test files, 19/19 tests passed; `UsersRoles.test.tsx` 5/5 passed)
