# Phase 4 Research — Frontend Rebrand ("TNS Surveillance"), Brand Assets & Components UI

> **Phase:** 4
> **Date:** 2026-12-03
> **Discovery Level:** 2
> **Scope:** `assets/tns-logo.png`, `viseron/frontend/`, `viseron/tns/components/webserver/api/v1/components.py`, `viseron/tns/components/registry.py`, `viseron/tns/helpers/schema_serializer.py`

---

## 1. Brand Logo Inspection & Frontend Rebrand Inventory

### 1.1 `assets/tns-logo.png` Properties
- **Dimensions & Aspect Ratio:** `933 x 309` pixels (`~3.019:1` horizontal landscape wordmark).
- **Color & Transparency:** `RGBA` (`Format32bppArgb`), transparent background (`alpha min/max = (0, 255)`, corners `(0, 0, 0, 0)`).
- **Visual Content:** Bold uppercase `"TNS"` wordmark in brand blue `#0A6FB7` (`rgb(10, 111, 183)`), with three distinct letter columns (`vertical gap columns` starting around `x=284`). Note: a tiny light-blue 4-point sparkle artifact sits on the bottom-right curve of the `"S"` and should be considered when generating clean vector/icon derivatives.
- **Critical Layout Implication:** Upstream `viseron-logo.svg` (`viseron/frontend/src/svg/viseron-logo.svg:2`) is a `512x512` (`1:1`) circular badge, and every UI usage passes square props (`width={40} height={40}`, `width={120} height={120}`, `width={150} height={150}`). Replacing it naively with a `3:1` wide `"TNS"` image inside fixed square dimensions will distort or crop unless handled explicitly:
  - **Horizontal wordmark (`tns-logo.svg` / `tns-logo.png`)** should preserve `aspectRatio` (~`3:1`, e.g., `height={32..40}`, `width="auto"` in `Header`/`Drawer`, `width={180..220}`, `height="auto"` in `Loading`/`Login`/`Onboarding`/`ErrorMessage`/`NoCamerasConfigured`/`Timelapse`).
  - **Square icon/favicon/PWA derivatives (`favicon.ico`, `favicon-16x16.png`, `favicon-32x32.png`, `apple-touch-icon.png` 180x180, `android-chrome-192x192.png`, `android-chrome-512x512.png`, `mstile-*.png`, `safari-pinned-tab.svg`)** must center `assets/tns-logo.png` horizontally with padding on a `1:1` (or `310x150` for `mstile-310x150.png`) canvas — never stretch `933x309` to `1:1`.
  - **Spin Animations:** `Loading.tsx:43-50`, `Login.tsx:245-252`, and `Onboarding.tsx:209-216` apply a 360° CSS rotation (`@keyframes viseron-spin` / `viseron-slow-spin`) to `<ViseronLogo />`. Rotating a wide `"TNS"` wordmark upside-down looks awkward; replace with a subtle pulse/glow or gentle scale animation (or keep spin only if a circular emblem is used).
  - **`Drawer.tsx` Version Badge Overlap Risk:** `Drawer.tsx:176-198` renders `"Viseron"` with `paddingRight: "50px"` and positions `{version}` absolutely at `left: "87px"`. Changing `"Viseron"` to `"TNS Surveillance"` is much wider and will collide with `left: "87px"` — switch `AppDrawerHeader` to flex layout (`display: "flex", alignItems: "baseline", gap: 1`) instead of `position: "absolute", left: "87px"`.

### 1.2 Static Assets & HTML/Manifest Files (`viseron/frontend/`)
| File | Current Value | Required Phase 4 Change |
|---|---|---|
| `index.html:4,8,17,18` | `<title>Viseron</title>`, `content="Viseron - self-hosted, local only NVR."`, `apple-mobile-web-app-title="Viseron"`, `application-name="Viseron"` | Replace with `TNS Surveillance` and TNS Surveillance description (`index.html:4,8,17,18`) |
| `404.html:4,8,17,18` | Same `Viseron` title/meta tags | Replace with `TNS Surveillance` (`404.html:4,8,17,18`) |
| `public/static/manifest.json:2,3,4,7` | `"short_name": "Viseron"`, `"name": "Viseron NVR"`, `"src": "viseron-logo.svg"`, `"theme_color": "#0A1929"` | Update `"short_name": "TNS"`, `"name": "TNS Surveillance"`, `"description"`, `"src": "tns-logo.svg"` (or PNGs) (`manifest.json:2-22`) |
| `public/static/browserconfig.xml:5,6` | `mstile-150x150.png`, `<TileColor>#da532c</TileColor>` | Regenerate `mstile-150x150.png` (and sibling `mstile-*` PNGs) from `assets/tns-logo.png`, optionally align `<TileColor>` to `#0A1929` / `#0A6FB7` (`browserconfig.xml:5-6`) |
| `public/static/viseron-logo.svg` & `src/svg/viseron-logo.svg` | Upstream 512x512 Viseron SVG (`168082` bytes) | Replace with `tns-logo.svg` (embedding/vectorizing `assets/tns-logo.png`) and remove/replace `viseron-logo.svg` |
| `public/static/favicon*.png`, `favicon.ico`, `apple-touch-icon.png`, `android-chrome-*.png`, `mstile-*.png`, `safari-pinned-tab.svg` | Viseron icons | Regenerate all PNGs, multi-size `favicon.ico`, and monochrome `safari-pinned-tab.svg` from `assets/tns-logo.png` |

### 1.3 User-Facing `"Viseron"` Copy & Logo Imports in `src/`
All `viseron` references in `viseron/frontend/src/` fall into two distinct groups:

**Group A — User-Facing Text, Titles, Links & Logos (MUST rebrand in Plans 4.1 & 4.2):**
- `src/hooks/UseTitle.tsx:6`: `` `${title} | Viseron` `` → `` `${title} | TNS Surveillance` ``
- `src/components/header/Header.tsx:19,160,258`: `ViseronLogo` import/render (`Header.tsx:19,160`) and safe mode banner `"Viseron is running in safe mode..."` → `"TNS Surveillance is running in safe mode..."` (`Header.tsx:258`)
- `src/components/header/Drawer.tsx:27,115,122,153,171,183`: `ViseronLogo` (`Drawer.tsx:27,171`), `"Viseron"` header title (`Drawer.tsx:183` → `"TNS Surveillance"`), and check/update upstream external Links (`Drawer.tsx:115,122,128,136`)
- `src/components/footer/Footer.tsx:57,71,100,175`: `"Viseron / {version} / {gitCommit}"` → `"TNS Surveillance / {version} / {gitCommit}"` (`Footer.tsx:57`), plus `Components` link (`Footer.tsx:100` can route internally to `/components` via `RouterLink` or stay updated) and GitHub/MIT links (`Footer.tsx:71,175`)
- `src/components/loading/Loading.tsx:5,43,47,54,58`: `ViseronLogo`, `aria-label="Viseron Logo"` → `"TNS Surveillance Logo"`, animation keyframes (`Loading.tsx:43-59`)
- `src/components/error/ErrorMessage.tsx:11,38,117,191,300`: `ViseronLogo` in `ErrorMessage`, `ErrorNotFound`, `ErrorBoundaryInner`, `ErrorBoundaryOuter`
- `src/components/camera/NoCamerasConfigured.tsx:7,34,38,63`: `ViseronLogo`, `aria-label="Viseron Logo"` → `"TNS Surveillance Logo"`, docs link (`NoCamerasConfigured.tsx:63`)
- `src/pages/Login.tsx:11,245,249,255,263`: `ViseronLogo`, `"Viseron Login"` → `"TNS Surveillance Login"` (`Login.tsx:263`)
- `src/pages/Onboarding.tsx:10,209,213,219,222`: `ViseronLogo`, `"Welcome to Viseron!"` → `"Welcome to TNS Surveillance!"` (`Onboarding.tsx:222`)
- `src/pages/timelapse/Timelapse.tsx:8,18,28`: `ViseronLogo`, `aria-label="Viseron"` → `"TNS Surveillance"` (`Timelapse.tsx:28`), `TIMELAPSE_DOCS_URL` (`Timelapse.tsx:18`)
- `src/components/editor/Editor.tsx:366,193,197`: `"Restart Viseron."` (`Editor.tsx:366`), `"Are you sure you want to restart Viseron?"` (`Editor.tsx:193`), `"Do you want to restart Viseron anyway?"` (`Editor.tsx:197`) → `"TNS Surveillance"`
- `src/pages/settings/SystemEvents.tsx:123`: `"...last restart of Viseron."` → `"...last restart of TNS Surveillance."`
- `src/components/tuning/config/LabelsSection.tsx:47`: `"...tell Viseron what objects..."` → `"...tell TNS Surveillance what objects..."`
- `src/components/tuning/config/MiscellaneousSection.tsx:158`: `"The Viseron configuration..."` → `"The TNS Surveillance configuration..."`
- `src/components/tuning/onvif/device/DeviceSystemDateAndTime.tsx:58`: `"...in your Viseron profile."` → `"...in your TNS Surveillance profile."`

**Group B — Internal Code Symbols (`ViseronContext`, `viseronAPI`, `restartViseron`) & Test/Mock Safety:**
- `src/context/ViseronContext.tsx` (`ViseronContext`, `ViseronProvider`, `ViseronContextState`) is imported by **19+ source files** and **`tests/utils/renderWithContext.tsx:18,30,31,57,63,70,72,84,86,105,114,131,140`** (`viseronOverrides`). Keeping the internal TypeScript symbol `ViseronContext` (or exporting an alias while preserving `ViseronContext` & `viseronOverrides`) avoids breaking `renderWithContext.tsx` and existing Vitest suites unnecessarily.
- Similarly, `viseronAPI` (`src/lib/api/client.ts:25`) is imported across all 15+ files in `src/lib/api/` and `src/context/AuthContext.tsx:21,64,67`. Either keep `viseronAPI` exported (optionally alongside `tnsAPI = viseronAPI`) to avoid churn.
- **CRITICAL PROTOCOL FIX FOUND:** Backend `viseron/tns/components/webserver/websocket_api/commands.py:418` expects `@websocket_command({vol.Required("type"): "restart_tns"})`, whereas frontend `src/lib/messages.ts:135` still sends `{ type: "restart_viseron" }` and `tests/mocks/wsHandlers.ts:133` still matches `case "restart_viseron":`! Plan 4.2 MUST update `src/lib/messages.ts:135` and `tests/mocks/wsHandlers.ts:133` to `"restart_tns"` so Editor restart actually works against the rebranded backend.
- **Test Assertions Check:**
  - `tests/components/loading/Loading.test.tsx:11,18` only has `"Viseron"` in `test(...)` description strings and queries `getByRole("img")` / `queryByRole("img")` (not `"Viseron Logo"` text). Ensuring the replacement TNS logo keeps `role="img"` keeps `Loading.test.tsx` passing.
  - `tests/components/header/Header.test.tsx:10-24` queries `button` with `name: "Logout"`; keeping `<Box component={RouterLink} to="/" aria-label="Home">` in `Header.tsx:154-157` preserves it.
  - `tests/pages/timelapse/Timelapse.test.tsx:60` queries `screen.getByRole("img")` when cameras are rendered, and `Timelapse.tsx:28` renders `<ViseronLogo role="img" ... />` when empty.
  - `tests/mocks/helpers/logs.ts:12-80` and `tests/mocks/handlers.ts:733` use `viseron.components.*` logger names in mock data; optional to update to `tns.*` (no test asserts on `"viseron"` there, per search).

---

## 2. Components API Contract & Frontend Design for Plan 4.3 (`Components.tsx`)

### 2.1 Backend API Contract (`viseron/tns/components/webserver/api/v1/components.py` & `registry.py`)
API router (`viseron/tns/components/webserver/api/__init__.py:34-41`) mounts `ComponentsAPIHandler` under `/api/v1`:

1. **`GET /api/v1/components`** (`components.py:178-219`) — Requires `Role.ADMIN` (`401` unauthenticated, `403` non-admin).
   - Query arg: `include_internal` (`bool`, default `false` via `request_argument_bool`).
   - Returns HTTP `200`: `{ "components": ComponentListItem[] }` (`24` components when `include_internal=false`; `25` including `data_stream` when `true`).
   - Each item (`registry.py:590-606`):
     - `name: string` (e.g. `"ffmpeg"`, `"yolo"`, `"discord"`)
     - `title: string` (e.g. `"FFmpeg"`, `"Ultralytics YOLO"`)
     - `description: string`
     - `tags: string[]` (`"camera"`, `"motion_detector"`, `"object_detector"`, `"face_recognition"`, `"image_classification"`, `"license_plate_recognition"`, `"nvr"`, `"notification"`, `"protocol"`, `"system"`)
     - `category: string | null` (`"required"`, `"choose_one"`, `"featured"`, `"new"`, or `null`)
     - `domains: string[]` (subset of the 8 domains)
     - `internal: boolean`
     - `configured: boolean`
     - `state: "loaded" | "failed" | "missing_dependency" | "disabled"` (`registry.py:575-588`)
     - `raw_state: string | null` (`"loaded"`, `"loading"`, `"retrying"`, `"failed"`, or `null`)
     - `errors: Array<{ source: string; message: string; timestamp?: number; component_name?: string; domain?: string; identifier?: string }>`
     - `validation_error: string | null`
     - `domain_entries: DomainStatus[]`
     - `dependencies: { satisfied: boolean; missing_packages: string[]; missing_binaries: string[]; platform_supported: boolean; notes: string[] }`
     - `yaml_template: string`

2. **`GET /api/v1/components/{component_name}`** (`components.py:191-263`) — Requires `Role.ADMIN`. Returns `404` for unknown component.
   - Returns HTTP `200` with all fields above PLUS:
     - `schema: SchemaOption[] | null` (`schema_serializer.py:567-581`, `null` for `data_stream`; otherwise list of Voluptuous/Pydantic serialized option objects containing `name`, `type`, `description`, `default`, `required`, `value` for nested maps/lists, etc.)
     - `config: Record<string, any>` (sanitized from `config.yaml` or `vis.config`; `!secret <key>` preserved as literal string `"!secret <key>"` so secrets are never leaked — `components.py:54-61,238-254`, `test_components.py:310-314`)
     - `yaml_snippet: string` (current YAML section from `config.yaml` with comments & `!secret` intact, or `yaml_template` if unconfigured — `components.py:233,245`)

3. **`PUT /api/v1/components/{component_name}`** & **`POST /api/v1/components/{component_name}/config`** (`components.py:197-210,318-438`) — Requires `Role.ADMIN`.
   - Note: `DELETE` is **NOT** implemented; disabling/removing a component from `config.yaml` uses `PUT /api/v1/components/{component_name}` (or `POST .../config`) with `{ "enabled": false, "reload": true }` (`components.py:310-311`, `test_components.py:422-426`).
   - Request JSON body (`UPDATE_COMPONENT_SCHEMA`, `components.py:37-44`):
     ```json
     {
       "config": { ... },     // optional dict (or null); mutually exclusive with "yaml" when non-null
       "yaml": "...",         // optional YAML string (with or without leading "<name>:")
       "enabled": true,       // default true; false removes component from config.yaml
       "reload": false        // default false; true runs reload_config(vis)
     }
     ```
   - Guards: `404` unknown component, `400` if `internal === true` (`data_stream`), `400` on invalid YAML/Voluptuous validation (`reason` header + JSON error), `400` on failed reload (`{ status: 400, success: false, restart_required: boolean, errors: SetupError[], error: string }`).
   - Success HTTP `200`:
     ```json
     {
       "success": true,
       "component": "logger",
       "enabled": true,
       "restart_required": false,
       "errors": []
     }
     ```

### 2.2 Frontend Integration Points for Plan 4.3
- **Routing (`src/App.tsx:96-129`):** Add `/components` route. Because `/api/v1/components` requires `Role.ADMIN`, wrap `<Components />` inside `<RequireRole userRole={["admin"]} />` (or place at `/components` alongside `/settings` under admin guard, matching `Drawer.tsx:97-108`).
- **Navigation (`src/components/header/Drawer.tsx:97-108` & `src/pages/settings/index.tsx`):**
  - Add a **Components** link (`icon: Cube` from `@carbon/icons-react`, already used in `Footer.tsx:1`) in `Drawer.tsx` under Administration (or Pages when admin-authorized) pointing to `/components`.
  - Optionally add a **Components** card in `src/pages/settings/index.tsx:31-88` and point `Footer.tsx:100` Components link to `/components`.
  - `src/components/header/Breadcrumbs.tsx:53-55` automatically capitalizes `/components` to `"Components"`.
- **Types (`src/lib/types.ts`):** Define `ComponentStateValue` (`"loaded" | "failed" | "missing_dependency" | "disabled"`), `ComponentDependencies`, `ComponentInfo`, `ComponentDetail`, `ComponentSchemaNode`, `UpdateComponentPayload`, `UpdateComponentResponse`.
- **API Hooks (`src/lib/api/components.ts`):** Follow `src/lib/api/tune.ts` & `src/lib/api/logger.ts` conventions using `viseronAPI` (`lib/api/client.ts:25`):
  - `useComponents(includeInternal = false)` → `GET components?include_internal=...`, `queryKey: ["components", includeInternal]`
  - `useComponentDetail(componentName)` → `GET components/${componentName}`, `queryKey: ["components", "detail", componentName]`
  - `useUpdateComponent(componentName)` → `PUT components/${componentName}`, invalidating `["components"]` and `["components", "detail", componentName]` on success, surfacing `APIErrorResponse` / reload `errors` via `useToast()` (`hooks/UseToast.tsx`).
- **UI Design (`src/pages/Components.tsx` + subcomponents):**
  - Summary bar & filters: search box (`SearchField.tsx`), tag/domain filter chips (`camera`, `object_detector`, `motion_detector`, `face_recognition`, `license_plate_recognition`, `image_classification`, `nvr`, `notification`, `protocol`, `system`), status filter (`all`, `loaded`, `failed`, `missing_dependency`, `disabled`), and optional `"Show internal (data_stream)"` toggle.
  - Component cards/grid: title, description, category badge (`Required`, `Featured`, `New`, `Choose One`), domain/tag chips, live status chip (`loaded`, `failed`, `missing_dependency`, `disabled`), inline error/missing-dependency alert (`dependencies.notes`, `validation_error`, `errors`), and `"Configure"` / `"Inspect"` action opening a drawer/dialog.
  - Detail / Config Modal or Drawer:
    - Diagnostics tab/section (dependencies satisfied, missing packages/binaries, platform support, active `domain_entries`, errors).
    - Schema reference list rendered recursively from `detail.schema` (option names, types, defaults, required flags, descriptions).
    - Guided YAML/Form editor pre-populated with `detail.yaml_snippet` (with `!secret` preserved) + `"Save & Reload"` (`enabled: true, reload: true`) and `"Disable"` (`enabled: false, reload: true`) actions, notifying user when `restart_required === true`.
- **MSW Mocks (`tests/mocks/handlers.ts`):** Add handlers for `GET ${API_BASE_URL}/components`, `GET ${API_BASE_URL}/components/:component_name`, `PUT ${API_BASE_URL}/components/:component_name`, and `POST ${API_BASE_URL}/components/:component_name/config` returning realistic 24/25-component fixtures across all 4 states (`loaded`, `failed`, `missing_dependency`, `disabled`).

---

## 3. Windows Frontend Toolchain (`lint`, `test`, `build`)

- **Dependencies & Runtime:** `viseron/frontend/node_modules` **exists** (`True`). Host runs **Node `v24.21.0`** and **npm `12.2.1`**.
- **`npm run lint:eslint`:** Exits **`0`** cleanly.
  - Custom ESLint rules (`eslint.config.cjs:51`, `.prettierrc.json`):
    - `viseron-custom/no-direct-dayjs-import` (must import date helpers from `lib/helpers/dates`, NOT `dayjs` directly).
    - `no-restricted-imports` forbids deep 3-level `@mui/*/*/*` imports (use `@mui/material/Box`, etc.).
    - `@trivago/prettier-plugin-sort-imports` enforces 3 import groups separated by blank lines: `<THIRD_PARTY_MODULES>`, `components/|context/|lib/|pages/|hooks/`, and relative `./`.
- **`npm run lint:types` (`tsc --pretty --noEmit`):** Exits **`0`** cleanly.
- **`npm run lint:prettier` (`prettier "src/**/**.{js,jsx,ts,tsx,json}" --check`) — WINDOWS CRLF GOTCHA:**
  - `git -C viseron config core.autocrlf` is `true` and `viseron/.gitattributes` does not exist.
  - Consequently, all 278 existing files in `src/` were checked out with Windows CRLF (`\r\n`), causing `npm run lint` (which runs `npm run lint:prettier` first) to fail with `[warn] Code style issues found in 278 files` even on an unmodified repo!
  - **Mitigation for Phase 4:** New/modified files written with LF (or formatted with `prettier --write` / `--end-of-line auto` when checking, or adding `.gitattributes` / `.prettierrc.json` `endOfLine` policy if desired) should be checked explicitly, and verification in Plan 4.4 should check `lint:eslint`, `lint:types`, and `prettier --check` on touched files (or normalize LF if fixing Prettier globally).
- **`npm run test` (`vitest`):**
  - `npm run test` invokes `vitest` in **watch mode** (`package.json:125`). For non-interactive verification use `npx vitest run` or `npm run test -- --run`.
  - Baseline check (`npx vitest run tests/components/loading/Loading.test.tsx tests/components/header/Header.test.tsx`) passed: **2 test files, 6 tests passed** in 29.9s on Windows.
- **`npm run build` (`tsc && vite build`):**
  - `viseron/frontend/dist` does **not** exist yet (`False`), and `viseron/tns/frontend` does not exist yet (`False`).
  - `viseron/tns/components/webserver/frontend_handler.py:97-98` resolves `frontend/dist` automatically (`os.path.abspath(os.path.join(package_dir, "..", "frontend", "dist"))`), so running `npm run build` in `viseron/frontend/` makes Tornado on `:8888` immediately serve the built UI!
