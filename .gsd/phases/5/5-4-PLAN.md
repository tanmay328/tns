---
phase: 5
plan: 4
wave: 2
depends_on:
  - 5.2
files_modified:
  - viseron/frontend/src/lib/types.ts
  - viseron/frontend/src/lib/api/auth.ts
  - viseron/frontend/src/components/dialog/RequestAccessDialog.tsx
  - viseron/frontend/src/components/settings/user/ApproveRequestDialog.tsx
  - viseron/frontend/src/pages/settings/Users.tsx
  - viseron/frontend/src/components/settings/user/UserDialog.tsx
  - viseron/frontend/src/components/settings/user/AddUserDialog.tsx
  - viseron/frontend/src/pages/Login.tsx
  - viseron/frontend/src/components/header/Drawer.tsx
  - viseron/frontend/src/App.tsx
  - viseron/frontend/tests/pages/UsersRoles.test.tsx
autonomous: true
gap_closure: false
must_haves:
  truths:
    - "UI consistently labels the 3 roles as Super Admin (admin), Live View + Playback (write), and Live View Only (read)"
    - "Login page provides Request Access modal and Super Admin Users page displays pending Access Requests tab with Approve/Reject controls and camera assignment"
    - "Live View Only (read) users cannot navigate to /recordings, /events, or /timelapse in App.tsx and playback items are hidden in Drawer.tsx"
  artifacts:
    - "viseron/frontend/src/components/dialog/RequestAccessDialog.tsx and ApproveRequestDialog.tsx exist"
    - "viseron/frontend/src/App.tsx wraps /recordings, /events, /timelapse in <RequireRole userRole={['admin', 'write']} />"
    - "viseron/frontend/tests/pages/UsersRoles.test.tsx passes under Vitest"
  key_links:
    - "RequestAccessDialog and ApproveRequestDialog call /auth/access_request* hooks in src/lib/api/auth.ts backed by Plan 5.2"
    - "Drawer.tsx and App.tsx read user.role with existing auth.enabled bypass intact"
---

# Plan 5.4: Frontend 3-Tier Role Labels, Access Requests UI & Route Guards

## Objective
Port the friendly 3-tier role UX (**Super Admin**, **Live View + Playback**, **Live View Only**), Login **Request Access** dialog, and Super Admin **Access Requests** approval workflow from `viseron_old`, and enforce frontend route/navigation visibility across `App.tsx` and `Drawer.tsx`.

## Context
Load these files for context:
- `.gsd/phases/5/RESEARCH.md`
- `viseron_old/viseron/client/src/pages/settings/Users.tsx`
- `viseron_old/viseron/client/src/components/dialog/RequestAccessDialog.tsx`
- `viseron_old/viseron/client/src/components/settings/user/ApproveRequestDialog.tsx`
- `viseron/frontend/src/lib/types.ts`
- `viseron/frontend/src/lib/api/auth.ts`
- `viseron/frontend/src/pages/settings/Users.tsx`
- `viseron/frontend/src/components/settings/user/UserDialog.tsx`
- `viseron/frontend/src/components/settings/user/AddUserDialog.tsx`
- `viseron/frontend/src/pages/Login.tsx`
- `viseron/frontend/src/components/header/Drawer.tsx`
- `viseron/frontend/src/App.tsx`

## Tasks

<task type="auto">
  <name>Add role labels, access-request API hooks, and request/approval dialogs</name>
  <files>
    viseron/frontend/src/lib/types.ts
    viseron/frontend/src/lib/api/auth.ts
    viseron/frontend/src/components/dialog/RequestAccessDialog.tsx
    viseron/frontend/src/components/settings/user/ApproveRequestDialog.tsx
  </files>
  <action>
    1. Export `ROLE_LABELS` (`admin` -> `"Super Admin"`, `write` -> `"Live View + Playback"`, `read` -> `"Live View Only"`) and React Query hooks (`useAccessRequests`, `useRequestAccess`, `useApproveAccessRequest`, `useRejectAccessRequest`) in `src/lib/api/auth.ts` plus DTO types in `src/lib/types.ts`.
    2. Port `RequestAccessDialog.tsx` (allowing prospective users to request `Live View Only` or `Live View + Playback`) and `ApproveRequestDialog.tsx` (allowing Super Admin to assign role + `assigned_cameras` before approval).
    AVOID: Exposing `"admin"` as a self-service option in `RequestAccessDialog.tsx`.
  </action>
  <verify>Push-Location viseron\frontend; npm run lint:types; Pop-Location</verify>
  <done>Auth role labels, types, hooks, and dialogs typecheck cleanly.</done>
</task>

<task type="auto">
  <name>Wire 3-tier roles and access requests into Users, User dialogs, and Login</name>
  <files>
    viseron/frontend/src/pages/settings/Users.tsx
    viseron/frontend/src/components/settings/user/UserDialog.tsx
    viseron/frontend/src/components/settings/user/AddUserDialog.tsx
    viseron/frontend/src/pages/Login.tsx
  </files>
  <action>
    1. Update `AddUserDialog.tsx`, `UserDialog.tsx`, and `Users.tsx` to display `ROLE_LABELS` (`Super Admin`, `Live View + Playback`, `Live View Only`) with camera assignment controls and add the **Access Requests** tab backed by `ApproveRequestDialog.tsx` and reject action.
    2. Add the **Request Access** button + `RequestAccessDialog` trigger on `viseron/frontend/src/pages/Login.tsx`.
  </action>
  <verify>Push-Location viseron\frontend; npx eslint src/pages/settings/Users.tsx src/pages/Login.tsx src/components/settings/user/UserDialog.tsx src/components/settings/user/AddUserDialog.tsx; Pop-Location</verify>
  <done>Users management and Login access-request flows pass ESLint and `tsc`.</done>
</task>

<task type="auto">
  <name>Enforce Drawer/App playback guards for read users and add Vitest coverage</name>
  <files>
    viseron/frontend/src/components/header/Drawer.tsx
    viseron/frontend/src/App.tsx
    viseron/frontend/tests/pages/UsersRoles.test.tsx
  </files>
  <action>
    1. In `viseron/frontend/src/App.tsx`, wrap `/recordings`, `/events`, and `/timelapse` routes in `<RequireRole userRole={["admin", "write"]} />`.
    2. In `viseron/frontend/src/components/header/Drawer.tsx`, hide Playback (`Recordings`, `Events`, `Timelapse`) items for `read` (**Live View Only**) users and admin-only links (`Settings`, `Components`, `Tuning`) for non-`admin` users, preserving unrestricted navigation when `auth.enabled === false`.
    3. Create `viseron/frontend/tests/pages/UsersRoles.test.tsx` verifying 3-tier role labels render and `Drawer` hides playback links for `role: "read"` while showing them for `role: "write"`.
  </action>
  <verify>Push-Location viseron\frontend; npx vitest run tests/pages/UsersRoles.test.tsx; Pop-Location</verify>
  <done>Frontend RBAC UI guards and `UsersRoles.test.tsx` pass Vitest and `tsc`.</done>
</task>

## Must-Haves
- [ ] `Super Admin`, `Live View + Playback`, and `Live View Only` labels and dialogs operational
- [ ] Playback navigation & routes guarded for `read` users without breaking `auth.enabled === false`
- [ ] ESLint, `tsc`, and `UsersRoles.test.tsx` pass

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
