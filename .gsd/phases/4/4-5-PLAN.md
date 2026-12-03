---
phase: 4
plan: 5
wave: 3
depends_on:
  - 4.1
  - 4.2
  - 4.3
  - 4.4
files_modified:
  - viseron/frontend/src/pages/Components.tsx
  - viseron/frontend/src/App.tsx
  - viseron/frontend/src/components/header/Drawer.tsx
  - viseron/frontend/src/components/footer/Footer.tsx
  - viseron/frontend/src/pages/settings/index.tsx
  - viseron/frontend/src/svg/viseron-logo.svg
  - viseron/frontend/public/static/mstile-70x70.png
  - viseron/frontend/public/static/mstile-144x144.png
  - viseron/frontend/public/static/mstile-150x150.png
  - viseron/frontend/public/static/mstile-310x150.png
  - viseron/frontend/public/static/mstile-310x310.png
  - viseron/frontend/tests/pages/Components.test.tsx
  - viseron/frontend/tests/components/loading/Loading.test.tsx
  - viseron/frontend/dist/index.html
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "`src/pages/Components.tsx` displays all 24 user-facing components (and 25 including `data_stream` when `"Show internal"` is enabled), supports search, state, and domain/tag filters, and opens `ComponentDetailDialog` for diagnostics and YAML/form configuration"
    - "`/components` route is admin-guarded via `<RequireRole userRole={[\"admin\"]} />` in `App.tsx`, and admin-aware `Components` navigation links are wired into `Drawer.tsx`, `Footer.tsx`, and `pages/settings/index.tsx`"
    - "Legacy `src/svg/viseron-logo.svg` is removed with zero remaining imports, Windows `mstile-*.png` tiles are regenerated from `assets/tns-logo.png`, and `Components.test.tsx` + `Loading.test.tsx` + the full Vitest suite pass"
    - "`npm run lint:eslint`, `npm run lint:types`, Prettier checks on all touched Phase 4 files, `npm run build` (`viseron/frontend/dist`), `TestFrontendHandler`, and native Tornado serving of the built `dist/` all pass"
  artifacts:
    - "viseron/frontend/src/pages/Components.tsx implements the 24/25-component discovery, filtering, live status, and configuration view"
    - "viseron/frontend/src/App.tsx, Drawer.tsx, Footer.tsx, and pages/settings/index.tsx wire `/components`"
    - "viseron/frontend/tests/pages/Components.test.tsx tests 24/25 component listing, filtering, `!secret`-safe config editing, and admin RBAC"
    - "viseron/frontend/dist/ contains the compiled Vite production bundle served natively by Tornado"
  key_links:
    - "Components.tsx connects `useComponents(includeInternal)` -> `ComponentCard` -> `ComponentDetailDialog` from Plan 4.3"
    - "App.tsx protects `/components` with `<RequireRole userRole={[\"admin\"]} />`, matching `ComponentsAPIHandler`'s `Role.ADMIN` enforcement"
    - "Tornado `resolve_frontend_dir()` auto-discovers `viseron/frontend/dist` and `FrontendSPAHandler` serves `TNS Surveillance` HTML, `/components` SPA fallback, and `/static/tns-logo.svg`"
---

# Plan 4.5: Components Page Assembly, Navigation Wiring, UI Tests & Production Build

## Objective
Assemble the dedicated **Components** page (`src/pages/Components.tsx`) using Plan 4.3's API hooks and card/dialog components, wire `/components` into `App.tsx`, `Drawer.tsx`, `Footer.tsx`, and `settings/index.tsx`, add comprehensive Vitest integration tests (`Components.test.tsx`) + update affected UI tests, finalize legacy asset cleanup (`src/svg/viseron-logo.svg` deletion + `--group tiles` Windows tile PNGs), run all lint/type/test checks, build `viseron/frontend/dist`, and verify native Tornado serving.

Purpose: Complete Phase 4 by exposing all 24/25 native TNS components in the Web UI and producing the verified production `dist/` bundle that Tornado serves directly on port `8888`.
Output: `Components.tsx`, router/navigation wiring, `Components.test.tsx`, updated `Loading.test.tsx`, regenerated `mstile-*.png` tiles, compiled `viseron/frontend/dist/`, and passing frontend + Tornado verification.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/DECISIONS.md (`DECISION-005`)
- .gsd/phases/4/RESEARCH.md
- viseron/frontend/src/App.tsx
- viseron/frontend/src/layouts/PrivateLayout.tsx
- viseron/frontend/src/lib/types.ts
- viseron/frontend/src/lib/api/components.ts
- viseron/frontend/src/components/components/ComponentCard.tsx
- viseron/frontend/src/components/components/ComponentDetailDialog.tsx
- viseron/frontend/src/components/SearchField.tsx
- viseron/frontend/src/components/header/Drawer.tsx
- viseron/frontend/src/components/footer/Footer.tsx
- viseron/frontend/src/pages/settings/index.tsx
- viseron/frontend/tests/mocks/helpers/components.ts
- viseron/frontend/tests/components/loading/Loading.test.tsx
- viseron/frontend/tests/utils/renderWithContext.tsx
- viseron/frontend/eslint.config.cjs
- viseron/frontend/.prettierrc.json
- viseron/tns/components/webserver/frontend_handler.py

## Tasks

<task type="auto">
  <name>Build Components.tsx page and wire admin-guarded /components route into App, Drawer, Footer, and Settings</name>
  <files>
    viseron/frontend/src/pages/Components.tsx
    viseron/frontend/src/App.tsx
    viseron/frontend/src/components/header/Drawer.tsx
    viseron/frontend/src/components/footer/Footer.tsx
    viseron/frontend/src/pages/settings/index.tsx
  </files>
  <action>
    First inspect the exact exported props of `ComponentCard.tsx`, `ComponentDetailDialog.tsx`, and `src/lib/api/components.ts` created in Plan 4.3, then implement and wire the page:
    1. Create `viseron/frontend/src/pages/Components.tsx` obeying `eslint.config.cjs` (3-group sorted imports, no deep `@mui/*/*/*` imports, no JSX prop spreading except `<TextField>`, no direct `dayjs` import, stable keys):
       - Call `useTitle("Components")`.
       - Manage `includeInternal` (default `false`), `searchQuery` (`""`), `selectedState` (`"all"`), `selectedTag` (`"all"`), and `selectedComponent` (`string | null`).
       - Fetch `useComponents(includeInternal)`; render `<Loading text="Loading Components" />` while pending and `<ErrorMessage text="Error loading components" subtext={error.message} />` on error.
       - Render header bar with page heading `"Components"`, live summary chips (`Total`, `Loaded`, `Failed`, `Missing Dependency`, `Disabled`), `"Show internal (data_stream)"` `<FormControlLabel control={<Switch ... />} />`, and `"Refresh"` button (`refetch()`).
       - Render `<SearchField text="Search components" onChange={...} />` plus filter chips for state (`all`, `loaded`, `failed`, `missing_dependency`, `disabled`) and tags/domains (`all`, `camera`, `motion_detector`, `object_detector`, `face_recognition`, `license_plate_recognition`, `image_classification`, `nvr`, `notification`, `protocol`, `system`).
       - Filter client-side by `name`/`title`/`description`/`domains`/`tags`, state, and tag; render responsive `<Grid container spacing={2}>` of `<ComponentCard ... />` cards (showing empty-state helper text if filters match 0 components).
       - Render `<ComponentDetailDialog ... />` wired to `selectedComponent` so clicking a card opens live diagnostics, recursive schema reference, and guided/YAML configuration.
    2. In `viseron/frontend/src/App.tsx`:
       - Add `const Components = lazy(() => import("pages/Components"));`.
       - Inside the admin-guarded `<RequireRole userRole={["admin"]} />` block (lines 96-129), add `{ path: "/components", element: <Components /> }` matching `ComponentsAPIHandler`'s `Role.ADMIN` guard (`PrivateLayout.tsx` renders `"Access Denied"` for non-admin users).
    3. In `viseron/frontend/src/components/header/Drawer.tsx`:
       - Import `Cube` from `@carbon/icons-react`.
       - Inside the existing `!auth.enabled || (auth.enabled && user?.role === "admin")` Administration section (lines 97-108), add `{ type: "link", title: "Components", icon: Cube, path: "/components" } as DrawerItemTypes` before `"Settings"`.
    4. In `viseron/frontend/src/components/footer/Footer.tsx`:
       - Import `Link as RouterLink` from `"react-router-dom"` and `useAuthContext` from `"context/AuthContext"`.
       - Show the `Components` link when `!auth.enabled || (auth.enabled && user?.role === "admin")` and route it internally via `<Link component={RouterLink} to="/components" ...>` instead of `https://viseron.netlify.app/components-explorer`.
    5. In `viseron/frontend/src/pages/settings/index.tsx`:
       - Import `Cube` from `@carbon/icons-react` and add a `"Components"` entry (`name: "Components"`, `description: "Inspect and configure all 24 TNS components and runtime dependencies"`, `path: "/components"`, `icon: <Cube size={23} />`, `color: "#0A6FB7"`) to `settingsMenuItems`.
    6. Format all 5 files with `npx prettier --write`.

    AVOID: Placing `/components` outside `<RequireRole userRole={["admin"]} />` (exposes 403 API errors to read/write users) or assuming prop names without reading Plan 4.3's `ComponentCard.tsx` and `ComponentDetailDialog.tsx`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/pages/Components.tsx src/App.tsx src/components/header/Drawer.tsx src/components/footer/Footer.tsx src/pages/settings/index.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/pages/Components.tsx src/App.tsx src/components/header/Drawer.tsx src/components/footer/Footer.tsx src/pages/settings/index.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    `Components.tsx` is wired to `/components` under `RequireRole(["admin"])` with Drawer, Footer, and Settings navigation, and all 5 files pass Prettier, ESLint, and `tsc`.
  </done>
</task>

<task type="auto">
  <name>Add Components.test.tsx, update affected UI tests, delete legacy viseron-logo.svg, and generate mstile PNGs</name>
  <files>
    viseron/frontend/tests/pages/Components.test.tsx
    viseron/frontend/tests/components/loading/Loading.test.tsx
    viseron/frontend/src/svg/viseron-logo.svg
    viseron/frontend/public/static/mstile-70x70.png
    viseron/frontend/public/static/mstile-144x144.png
    viseron/frontend/public/static/mstile-150x150.png
    viseron/frontend/public/static/mstile-310x150.png
    viseron/frontend/public/static/mstile-310x310.png
  </files>
  <action>
    1. Create `viseron/frontend/tests/pages/Components.test.tsx` using `renderWithContext` and Plan 4.3's MSW mock helpers (`resetMockComponents()` in `beforeEach` / `afterEach`):
       - Verify initial render displays all 24 user-facing components (including `FFmpeg`, `Ultralytics YOLO`, `Discord`, `NVR`, `go2rtc`) and hides internal `Data Stream` by default.
       - Verify toggling `"Show internal"` fetches `?include_internal=true`, shows `Data Stream` (`25` total), and opening `Data Stream`'s dialog renders read-only diagnostics without Save/Disable action buttons.
       - Verify search (`"discord"`), state filter (`"Missing Dependency"` showing `Hailo-8` / `dlib` missing package/binary/platform notes), and tag/domain filter (`"notification"`).
       - Verify opening a configurable component (`Discord` or `Logger`), verifying `!secret` preservation in YAML (`!secret discord_webhook_url`), switching to Schema Reference, submitting a valid `"Save & Reload"` (`PUT /api/v1/components/:name`) and an invalid YAML payload (showing error feedback).
       - Verify admin-aware navigation & route guard:
         - `<AppDrawer drawerOpen setDrawerOpen={() => {}} />` shows `"Components"` link for `admin` (and when `auth.enabled: false`) and omits it for `role: "read"`.
         - Rendering `<Routes><Route element={<RequireRole userRole={["admin"]} />}><Route path="/components" element={<Components />} /></Route></Routes>` inside `renderWithContext(..., { initialEntries: ["/components"], user: { ...readUser, role: "read" } })` renders `"Access Denied"` (testing `RequireRole` directly avoids `<ViseronProvider>` opening live WebSockets when MSW `server.ts` only mounts HTTP handlers).
    2. Update `viseron/frontend/tests/components/loading/Loading.test.tsx`:
       - Replace `"Viseron logo"` in test names (lines 11, 18) with `"TNS Surveillance logo"` and assert `expect(getByRole("img")).toHaveAttribute("aria-label", "TNS Surveillance Logo")`.
    3. Verify zero imports or references to `viseron-logo` remain anywhere under `viseron/frontend/src/`, then delete `viseron/frontend/src/svg/viseron-logo.svg`.
    4. Run `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe assets\generate_brand_assets.py --group tiles` to regenerate `mstile-70x70.png`, `mstile-144x144.png`, `mstile-150x150.png`, `mstile-310x150.png`, and `mstile-310x310.png` cleanly from `assets/tns-logo.png`.
    5. Format `Components.test.tsx` and `Loading.test.tsx` with `npx prettier --write`.

    AVOID: Rendering `<App />` directly inside `Components.test.tsx` without mocking `ViseronProvider` WebSockets, or leaving `src/svg/viseron-logo.svg` behind on disk.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe assets\generate_brand_assets.py --group tiles
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import os, pathlib; from PIL import Image; assert not os.path.exists('viseron/frontend/src/svg/viseron-logo.svg'); bad=[str(p) for p in pathlib.Path('viseron/frontend/src').rglob('*') if p.is_file() and 'viseron-logo' in p.read_text(encoding='utf-8', errors='ignore')]; assert not bad, bad; tiles={'mstile-70x70.png':(70,70),'mstile-144x144.png':(144,144),'mstile-150x150.png':(150,150),'mstile-310x150.png':(310,150),'mstile-310x310.png':(310,310)}; assert all(Image.open(f'viseron/frontend/public/static/{k}').size==v for k,v in tiles.items()); print('OK')"
    Push-Location viseron/frontend; try { npx prettier --check tests/pages/Components.test.tsx tests/components/loading/Loading.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint tests/pages/Components.test.tsx tests/components/loading/Loading.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx vitest run tests/pages/Components.test.tsx tests/components/loading/Loading.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    `Components.test.tsx` and `Loading.test.tsx` pass under Vitest/ESLint/Prettier, `src/svg/viseron-logo.svg` is deleted with zero stale imports, and all 5 `mstile-*.png` tiles match exact pixel specs.
  </done>
</task>

<task type="auto">
  <name>Run full frontend lint, Vitest suite, Vite production build, and Tornado native serving verification</name>
  <files>
    viseron/frontend/dist/index.html
  </files>
  <action>
    Execute end-to-end Phase 4 validation and build `viseron/frontend/dist/` (gitignored build output served natively by Tornado):
    1. Inside `viseron/frontend/`:
       - Run `npm run lint:eslint` and `npm run lint:types`.
       - Run `npx prettier --check` on ALL Phase 4 created/modified source, test, and JSON files (`src/hooks/UseTitle.tsx`, `src/components/editor/Editor.tsx`, `src/pages/settings/SystemEvents.tsx`, `src/components/tuning/config/LabelsSection.tsx`, `src/components/tuning/config/MiscellaneousSection.tsx`, `src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx`, `src/lib/messages.ts`, `src/lib/types.ts`, `src/lib/api/components.ts`, `src/components/components/ComponentCard.tsx`, `src/components/components/ComponentDetailDialog.tsx`, `src/components/header/Header.tsx`, `src/components/header/Drawer.tsx`, `src/components/footer/Footer.tsx`, `src/components/loading/Loading.tsx`, `src/components/error/ErrorMessage.tsx`, `src/components/camera/NoCamerasConfigured.tsx`, `src/pages/Login.tsx`, `src/pages/Onboarding.tsx`, `src/pages/timelapse/Timelapse.tsx`, `src/pages/Components.tsx`, `src/pages/settings/index.tsx`, `src/App.tsx`, `public/static/manifest.json`, `tests/mocks/wsHandlers.ts`, `tests/mocks/helpers/components.ts`, `tests/mocks/handlers.ts`, `tests/pages/Components.test.tsx`, `tests/components/loading/Loading.test.tsx`).
       - Run the complete non-interactive test suite `npx vitest run`.
       - Run the production build `npm run build` (`tsc && vite build`), generating `viseron/frontend/dist/` (`index.html`, `404.html`, `assets/*`, `static/*`).
    2. Run backend Tornado and Components API tests with `.venv\Scripts\pytest.exe` inside `viseron/`:
       - `Push-Location viseron; try { c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/webserver/test_frontend_handler.py tests/components/webserver/api/v1/test_components.py -v; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }`
    3. Verify native Tornado discovery and serving against the REAL newly built `viseron/frontend/dist` (with `TNS_FRONTEND_DIR` unset):
       - Run `.venv\Scripts\python.exe` importing `tns.components.webserver.frontend_handler` (`resolve_frontend_dir`, `_load_frontend_asset`, `inject_base_url`): assert `resolve_frontend_dir() == os.path.abspath("viseron/frontend/dist")`, `/` returns `200` with `<title>TNS Surveillance</title>`, `/components` SPA fallback returns `200` with `index.html`, `/static/tns-logo.svg` and `/static/manifest.json` return `200` (`"TNS Surveillance"`), and `/static/viseron-logo.svg` returns `404`.

    AVOID: Running `npm run test` (watch mode hangs!) or running global `npm run lint:prettier` over the 278 untouched CRLF files in `src/`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npm run lint:eslint; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx prettier --check src/hooks/UseTitle.tsx src/components/editor/Editor.tsx src/pages/settings/SystemEvents.tsx src/components/tuning/config/LabelsSection.tsx src/components/tuning/config/MiscellaneousSection.tsx src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx src/lib/messages.ts src/lib/types.ts src/lib/api/components.ts src/components/components/ComponentCard.tsx src/components/components/ComponentDetailDialog.tsx src/components/header/Header.tsx src/components/header/Drawer.tsx src/components/footer/Footer.tsx src/components/loading/Loading.tsx src/components/error/ErrorMessage.tsx src/components/camera/NoCamerasConfigured.tsx src/pages/Login.tsx src/pages/Onboarding.tsx src/pages/timelapse/Timelapse.tsx src/pages/Components.tsx src/pages/settings/index.tsx src/App.tsx public/static/manifest.json tests/mocks/wsHandlers.ts tests/mocks/helpers/components.ts tests/mocks/handlers.ts tests/pages/Components.test.tsx tests/components/loading/Loading.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx vitest run; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run build; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
    Push-Location viseron; try { c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests/components/webserver/test_frontend_handler.py tests/components/webserver/api/v1/test_components.py -v; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import os, sys; os.environ.pop('TNS_FRONTEND_DIR', None); sys.path.insert(0, 'viseron'); from tns.components.webserver.frontend_handler import resolve_frontend_dir, _load_frontend_asset; d = resolve_frontend_dir(); assert d == os.path.abspath('viseron/frontend/dist'), d; r_root = _load_frontend_asset(None, '/'); assert r_root.status == 200 and b'<title>TNS Surveillance</title>' in r_root.content; r_spa = _load_frontend_asset(None, '/components'); assert r_spa.status == 200 and r_spa.content == r_root.content; r_svg = _load_frontend_asset(None, '/static/tns-logo.svg'); assert r_svg.status == 200 and b'#0A6FB7' in r_svg.content; r_man = _load_frontend_asset(None, '/static/manifest.json'); assert r_man.status == 200 and b'TNS Surveillance' in r_man.content; r_old = _load_frontend_asset(None, '/static/viseron-logo.svg'); assert r_old.status == 404; print('OK Tornado native dist verified:', d)"
  </verify>
  <done>
    ESLint, TypeScript, Prettier (on all Phase 4 files), full `npx vitest run`, `npm run build` (`viseron/frontend/dist`), `test_frontend_handler.py`, `test_components.py`, and real `dist/` Tornado serving all pass cleanly.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `src/pages/Components.tsx` displays all 24 user-facing + `data_stream` (`25` total) components with live status, dependency diagnostics, schema reference, and guided/YAML configuration
- [ ] `/components` route is admin-guarded in `App.tsx`, and `Drawer.tsx`, `Footer.tsx`, and `pages/settings/index.tsx` provide admin-aware navigation
- [ ] `Components.test.tsx` and the full `npx vitest run` suite pass, `src/svg/viseron-logo.svg` is removed, and all 5 `mstile-*.png` tiles are regenerated
- [ ] `npm run lint:eslint`, `npm run lint:types`, Prettier checks on touched files, `npm run build` (`viseron/frontend/dist`), `TestFrontendHandler`, and native Tornado `dist/` serving pass

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Phase 4 ready for verification and Phase 5 installers
