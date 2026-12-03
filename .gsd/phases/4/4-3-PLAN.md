---
phase: 4
plan: 3
wave: 1
depends_on: []
files_modified:
  - viseron/frontend/src/lib/types.ts
  - viseron/frontend/src/lib/api/components.ts
  - viseron/frontend/src/components/components/ComponentCard.tsx
  - viseron/frontend/src/components/components/ComponentDetailDialog.tsx
  - viseron/frontend/tests/mocks/helpers/components.ts
  - viseron/frontend/tests/mocks/handlers.ts
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "Frontend TypeScript DTOs and React Query hooks (`useComponents`, `useComponentDetail`, `useUpdateComponent`) accurately model `/api/v1/components` and `/api/v1/components/{component_name}`"
    - "`ComponentCard` renders component title, description, category badge, domain/tag chips, live status badge (`Loaded`, `Loading`, `Retrying`, `Failed`, `Missing Dependency`, `Disabled`), dependency/error highlights, and Configure/Inspect trigger"
    - "`ComponentDetailDialog` displays live dependency probes (`missing_packages`, `missing_binaries`, `platform_supported`, `notes`), active `domain_entries`, errors, recursive schema reference tree, guided scalar field inputs + YAML editor preserving `!secret` placeholders, and Save / Save & Reload / Disable mutations (respecting `internal: true` read-only guard)"
    - "MSW mock handlers cover `GET /api/v1/components`, `GET /api/v1/components/:component_name`, `PUT /api/v1/components/:component_name`, and `POST /api/v1/components/:component_name/config` with all 24 user-facing + 1 internal (`data_stream`) components"
  artifacts:
    - "viseron/frontend/src/lib/types.ts exports `ComponentStateValue`, `ComponentDependencies`, `ComponentInfo`, `ComponentDetail`, `ComponentSchemaNode`, `UpdateComponentPayload`, `UpdateComponentResponse`"
    - "viseron/frontend/src/lib/api/components.ts exports `useComponents`, `useComponentDetail`, `useUpdateComponent`"
    - "viseron/frontend/src/components/components/ComponentCard.tsx and ComponentDetailDialog.tsx exist and compile cleanly"
    - "viseron/frontend/tests/mocks/helpers/components.ts and tests/mocks/handlers.ts provide full stateful 25-component MSW mocks"
  key_links:
    - "useComponents / useComponentDetail / useUpdateComponent call `viseronAPI` against `components` and `components/${name}` matching `ComponentsAPIHandler`"
    - "ComponentDetailDialog surfaces reload validation errors and `restart_required` warnings returned by `PUT /api/v1/components/{name}`"
---

# Plan 4.3: Components API Client, Subcomponents & 25-Component MSW Mocks

## Objective
Build the typed data layer, reusable UI components (`ComponentCard`, `ComponentDetailDialog`), and stateful 25-component MSW mock catalog for the **Components** page, strictly aligned with the Phase 3 backend contract in `viseron/tns/components/webserver/api/v1/components.py` and `registry.py`.

Purpose: Separate the Components API hooks, recursive schema/YAML configuration dialog, and MSW fixture catalog cleanly into Wave 1 so `Components.tsx` and navigation wiring can assemble them immediately in Wave 2 without file conflicts.
Output: `src/lib/types.ts` extensions, `src/lib/api/components.ts`, `src/components/components/ComponentCard.tsx`, `src/components/components/ComponentDetailDialog.tsx`, `tests/mocks/helpers/components.ts`, and `tests/mocks/handlers.ts` additions.

## Context
Load these files for context:
- .gsd/DECISIONS.md (`DECISION-005`)
- .gsd/phases/4/RESEARCH.md
- viseron/tns/components/registry.py
- viseron/tns/components/webserver/api/v1/components.py
- viseron/tns/helpers/schema_serializer.py
- viseron/frontend/src/lib/types.ts
- viseron/frontend/src/lib/api/tune.ts
- viseron/frontend/src/lib/api/client.ts
- viseron/frontend/tests/mocks/handlers.ts
- viseron/frontend/eslint.config.cjs
- viseron/frontend/.prettierrc.json

## Tasks

<task type="auto">
  <name>Add Component API TypeScript types and React Query hooks</name>
  <files>
    viseron/frontend/src/lib/types.ts
    viseron/frontend/src/lib/api/components.ts
  </files>
  <action>
    1. Append component registry types to `viseron/frontend/src/lib/types.ts` matching `registry.py` and `components.py`:
       - `ComponentStateValue = "loaded" | "failed" | "missing_dependency" | "disabled"`
       - `ComponentDependencies = { satisfied: boolean; missing_packages: string[]; missing_binaries: string[]; platform_supported: boolean; notes: string[] }`
       - `ComponentInfo = { name: string; title: string; description: string; tags: string[]; category: string | null; domains: string[]; internal: boolean; configured: boolean; state: ComponentStateValue; raw_state: string | null; errors: SetupError[]; validation_error: string | null; domain_entries: DomainStatus[]; dependencies: ComponentDependencies; yaml_template: string }`
       - `ComponentsListResponse = { components: ComponentInfo[] }`
       - `ComponentSchemaNode = { name?: string | ComponentSchemaNode; type?: string; description?: string | null; default?: unknown; required?: boolean; optional?: boolean; deprecated?: boolean; format?: string; valueMin?: number; valueMax?: number; lengthMin?: number; lengthMax?: number; value?: ComponentSchemaNode[]; values?: ComponentSchemaNode[]; options?: ComponentSchemaNode[] }`
       - `ComponentDetail = ComponentInfo & { schema: ComponentSchemaNode[] | null; config: Record<string, any>; yaml_snippet: string }`
       - `UpdateComponentPayload = { config?: Record<string, any> | null; yaml?: string; enabled?: boolean; reload?: boolean }`
       - `UpdateComponentResponse = { success: boolean; component?: string; enabled?: boolean; restart_required: boolean; errors: SetupError[]; error?: string; status?: number }`
    2. Create `viseron/frontend/src/lib/api/components.ts` following `src/lib/api/tune.ts` conventions (importing `viseronAPI` from `lib/api/client` and `* as types` from `lib/types`):
       - `getComponents(includeInternal = false)` -> `GET components?include_internal=${includeInternal}`
       - `useComponents(includeInternal = false, configOptions?)` -> `queryKey: ["components", includeInternal]`
       - `getComponentDetail(componentName)` -> `GET components/${componentName}`
       - `useComponentDetail(componentName, configOptions?)` -> `queryKey: ["components", "detail", componentName]`, `enabled: !!componentName`
       - `updateComponent(componentName, payload)` -> `PUT components/${componentName}`
       - `useUpdateComponent(componentName, mutationOptions?)` -> invalidates `["components"]` and `["components", "detail", componentName]` on success.

    AVOID: Using `DELETE` requests for disabling components because `ComponentsAPIHandler` disables components via `PUT /api/v1/components/{component_name}` with `{ enabled: false, reload: true }`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/lib/types.ts src/lib/api/components.ts; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/lib/types.ts src/lib/api/components.ts; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    Component types and React Query hooks exist, match backend contracts, and pass Prettier, ESLint, and `tsc`.
  </done>
</task>

<task type="auto">
  <name>Build ComponentCard and ComponentDetailDialog UI components</name>
  <files>
    viseron/frontend/src/components/components/ComponentCard.tsx
    viseron/frontend/src/components/components/ComponentDetailDialog.tsx
  </files>
  <action>
    Create two clean, modular UI components obeying `eslint.config.cjs` (no `@mui/*/*/*` 3-level deep imports, no JSX prop spreading except `<TextField>`, no direct `dayjs` import, stable keys, 3-group sorted imports):
    1. `viseron/frontend/src/components/components/ComponentCard.tsx`:
       - Derive badge label and MUI `Chip` color from `raw_state` + `state`:
         `raw_state === "loading"` -> `"Loading"` (`info`), `raw_state === "retrying"` -> `"Retrying"` (`warning`), `"loaded"` -> `"Loaded"` (`success`), `"failed"` -> `"Failed"` (`error`), `"missing_dependency"` -> `"Missing Dependency"` (`warning`), `"disabled"` -> `"Disabled"` (`default`).
       - Display `component.title`, monospace `component.name` subtitle, optional `category` badge (`Required`, `Featured`, `New`, `Choose One`), `internal` chip when `component.internal`, `description`, `domains` / `tags` chips, inline warning/error alert summarizing `validation_error`, first `errors[0].message`, or `dependencies.notes[0]` when present, and action button (`"Inspect"` if `component.internal`, `"Configure"` if configured, `"Enable / Configure"` if disabled).
    2. `viseron/frontend/src/components/components/ComponentDetailDialog.tsx`:
       - Fetch `useComponentDetail(componentName)` when open; render loading/error states cleanly.
       - Show dependency diagnostics panel (`platform_supported`, `missing_packages`, `missing_binaries`, `notes`), `domain_entries` status list, and setup/validation errors.
       - Provide tabs:
         - **Configuration**: Guided scalar inputs generated from top-level scalar options in `detail.schema` (boolean `Switch`, integer/float numeric `TextField`, select `MenuItem`, string `TextField` — safely preserving `"!secret ..."` values read-only or as literal `!secret ...` string) PLUS a monospace multiline YAML `<TextField label="Component YAML" multiline minRows={10} />` pre-populated with `detail.yaml_snippet` (with `"Reset to Template"` button populating `detail.yaml_template` and `"Apply Guided Fields to YAML"` helper using `js-yaml` `dump` while keeping `!secret <key>` intact).
         - **Schema Reference**: Recursive read-only option tree rendered from `detail.schema` handling string or object `node.name`, `type`, `required`/`optional`/`deprecated` badges, `default`, bounds, and `description`.
       - Mutation controls using `useUpdateComponent(componentName)`:
         - If `detail.internal`: show info alert (`"Internal system component — read-only diagnostics."`) and omit Save/Disable buttons.
         - Otherwise render `"Save"` (`{ yaml, enabled: true, reload: false }`), `"Save & Reload"` (`{ yaml, enabled: true, reload: true }`), and `"Disable"` (`{ enabled: false, reload: true }`, disabled when `!detail.configured`).
         - Handle both Axios `APIErrorResponse` (`error.response?.data?.error`) and `400` reload payloads (`error.response?.data?.errors`), showing `toast.error(...)`, `toast.warning(...)` if `restart_required`, or `toast.success(...)` on completion.

    AVOID: Spreading props (`{...props}`) in JSX, importing `@mui/material/styles/xyz`, or using Monaco Editor inside the modal (plain multiline `<TextField>` ensures lightweight rendering and deterministic Vitest testing).
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/components/components/ComponentCard.tsx src/components/components/ComponentDetailDialog.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/components/components/ComponentCard.tsx src/components/components/ComponentDetailDialog.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    `ComponentCard.tsx` and `ComponentDetailDialog.tsx` pass Prettier, ESLint, and TypeScript checks with zero errors.
  </done>
</task>

<task type="auto">
  <name>Add 25-component stateful MSW mock helpers and API handlers</name>
  <files>
    viseron/frontend/tests/mocks/helpers/components.ts
    viseron/frontend/tests/mocks/handlers.ts
  </files>
  <action>
    1. Create `viseron/frontend/tests/mocks/helpers/components.ts` defining all 25 backend components from `viseron/tns/components/registry.py` (24 user-facing: `background_subtractor`, `codeprojectai`, `compreface`, `darknet`, `deepstack`, `discord`, `dlib`, `edgetpu`, `fastalpr`, `ffmpeg`, `go2rtc`, `gotify`, `gstreamer`, `hailo`, `logger`, `mog2`, `mqtt`, `nvr`, `onvif`, `storage`, `telegram`, `webhook`, `webserver`, `yolo` + 1 internal: `data_stream`):
       - Cover all status varieties across the fixture set (`ffmpeg`, `nvr`, `storage`, `webserver`, `logger`, `go2rtc`, `mog2`, `data_stream` as `loaded`; `darknet` or `yolo` with `raw_state: "loading"` or `failed`; `hailo`/`dlib`/`edgetpu` as `missing_dependency` with `missing_packages`/`missing_binaries`/`platform_supported` diagnostics; notification/protocol components like `discord`, `telegram`, `gotify`, `mqtt`, `webhook`, `onvif`, `fastalpr` as `disabled` with `!secret` yaml templates).
       - Provide realistic `schema` option trees for detail inspection (e.g. `logger`, `ffmpeg`, `discord`, `mqtt`) and stateful `getMockComponents(includeInternal)`, `getMockComponentDetail(name)`, `updateMockComponent(name, payload)`, and `resetMockComponents()` helpers (using `js-yaml` to validate YAML syntax and reject invalid YAML or `internal` updates with HTTP 400 matching `ComponentsAPIHandler`).
    2. Register MSW routes in `viseron/frontend/tests/mocks/handlers.ts`:
       - `GET ${API_BASE_URL}/components` (honoring `include_internal` query param)
       - `GET ${API_BASE_URL}/components/:component_name` (`404` on unknown)
       - `PUT ${API_BASE_URL}/components/:component_name`
       - `POST ${API_BASE_URL}/components/:component_name/config`
    3. Format both files with Prettier and verify ESLint + `tsc`.

    AVOID: Breaking existing handlers in `tests/mocks/handlers.ts` or putting `tests/` imports inside `src/`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check tests/mocks/helpers/components.ts tests/mocks/handlers.ts; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint tests/mocks/helpers/components.ts tests/mocks/handlers.ts; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    MSW exposes all 25 components across all status states and handles GET/PUT/POST component configuration requests cleanly under `tsc`, ESLint, and Prettier.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `src/lib/types.ts` and `src/lib/api/components.ts` define typed DTOs and React Query hooks matching `/api/v1/components`
- [ ] `ComponentCard.tsx` and `ComponentDetailDialog.tsx` render live status badges, diagnostics, recursive schema reference, guided fields, and YAML editor with `!secret` safety
- [ ] `tests/mocks/helpers/components.ts` and `tests/mocks/handlers.ts` mock all 25 components and mutations

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in existing MSW handlers or types
