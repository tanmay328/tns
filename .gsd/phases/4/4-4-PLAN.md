---
phase: 4
plan: 4
wave: 2
depends_on:
  - 4.1
  - 4.2
files_modified:
  - viseron/frontend/index.html
  - viseron/frontend/404.html
  - viseron/frontend/public/static/manifest.json
  - viseron/frontend/public/static/browserconfig.xml
  - viseron/frontend/src/components/header/Header.tsx
  - viseron/frontend/src/components/header/Drawer.tsx
  - viseron/frontend/src/components/footer/Footer.tsx
  - viseron/frontend/src/components/loading/Loading.tsx
  - viseron/frontend/src/components/error/ErrorMessage.tsx
  - viseron/frontend/src/components/camera/NoCamerasConfigured.tsx
  - viseron/frontend/src/pages/Login.tsx
  - viseron/frontend/src/pages/Onboarding.tsx
  - viseron/frontend/src/pages/timelapse/Timelapse.tsx
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "`index.html`, `404.html`, `public/static/manifest.json`, and `public/static/browserconfig.xml` present \"TNS Surveillance\" metadata, `#0A6FB7`/`#0A1929` brand colors, and `tns-logo.svg` with zero `Viseron` or `%PUBLIC_URL%` strings"
    - "Header, Drawer, and Footer render `<TnsLogo />` proportionally (`~3.02:1` landscape wordmark without distortion) and display \"TNS Surveillance\" branding, with `AppDrawerHeader` using flex layout so the version badge never overlaps \"TNS Surveillance\""
    - "Loading, ErrorMessage (`ErrorMessage`, `ErrorNotFound`, `ErrorBoundaryInner`, `ErrorBoundaryOuter`), NoCamerasConfigured, Login, Onboarding, and Timelapse render `<TnsLogo />` with proportional landscape dimensions, no 360-degree spin on the landscape wordmark, and \"TNS Surveillance\" copy"
  artifacts:
    - "viseron/frontend/index.html and 404.html updated with TNS Surveillance title/meta tags"
    - "viseron/frontend/public/static/manifest.json and browserconfig.xml updated for TNS Surveillance PWA and Windows tiles"
    - "viseron/frontend/src/components/header/Header.tsx, Drawer.tsx, and components/footer/Footer.tsx rebranded"
    - "viseron/frontend/src/components/loading/Loading.tsx, components/error/ErrorMessage.tsx, components/camera/NoCamerasConfigured.tsx, pages/Login.tsx, pages/Onboarding.tsx, and pages/timelapse/Timelapse.tsx migrated to `svg/tns-logo.svg?react`"
  key_links:
    - "All 8 UI components that previously imported `svg/viseron-logo.svg?react` now import `svg/tns-logo.svg?react` generated in Plan 4.1"
    - "Header (`aria-label=\"Home\"`, Logout button), Loading (`role=\"img\"`), and Timelapse (`\"Open Documentation\"` link) preserve existing accessible roles queried by Vitest suites"
---

# Plan 4.4: Branded UI Surfaces, Logo Geometry Adaptation & Shell Rebrand

## Objective
Rebrand the HTML entrypoints (`index.html`, `404.html`), PWA/Windows tile manifests (`manifest.json`, `browserconfig.xml`), application shell (`Header.tsx`, `Drawer.tsx`, `Footer.tsx`), and all remaining branded full-screen/state views (`Loading.tsx`, `ErrorMessage.tsx`, `NoCamerasConfigured.tsx`, `Login.tsx`, `Onboarding.tsx`, `Timelapse.tsx`) to **"TNS Surveillance"** using the `~3.02:1` landscape `tns-logo.svg` from Plan 4.1.

Purpose: Eliminate all remaining visible `"Viseron"` text and circular eyeball SVG imports across the React UI while fixing the three layout regressions identified in Phase 4 Research: square-forcing the `933x309` landscape logo, rotating a wide `"TNS"` wordmark 360 degrees upside-down, and colliding the `Drawer.tsx` version badge with `"TNS Surveillance"`.
Output: 13 rebranded frontend HTML, manifest, and React TSX files passing Prettier, ESLint, `tsc`, and existing component Vitest suites.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/4/RESEARCH.md
- viseron/frontend/index.html
- viseron/frontend/404.html
- viseron/frontend/public/static/manifest.json
- viseron/frontend/public/static/browserconfig.xml
- viseron/frontend/src/components/header/Header.tsx
- viseron/frontend/src/components/header/Drawer.tsx
- viseron/frontend/src/components/footer/Footer.tsx
- viseron/frontend/src/components/loading/Loading.tsx
- viseron/frontend/src/components/error/ErrorMessage.tsx
- viseron/frontend/src/components/camera/NoCamerasConfigured.tsx
- viseron/frontend/src/pages/Login.tsx
- viseron/frontend/src/pages/Onboarding.tsx
- viseron/frontend/src/pages/timelapse/Timelapse.tsx
- viseron/frontend/tests/components/loading/Loading.test.tsx
- viseron/frontend/tests/components/header/Header.test.tsx
- viseron/frontend/tests/pages/timelapse/Timelapse.test.tsx

## Tasks

<task type="auto">
  <name>Rebrand HTML entrypoints, PWA manifest, and Windows tile metadata to TNS Surveillance</name>
  <files>
    viseron/frontend/index.html
    viseron/frontend/404.html
    viseron/frontend/public/static/manifest.json
    viseron/frontend/public/static/browserconfig.xml
  </files>
  <action>
    Update static HTML and PWA/tile metadata to "TNS Surveillance":
    1. In BOTH `viseron/frontend/index.html` and `viseron/frontend/404.html`:
       - Replace `<title>Viseron</title>` (line 4) with `<title>TNS Surveillance</title>`.
       - Replace `<meta name="description" content="Viseron - self-hosted, local only NVR." />` (lines 6-9) with `<meta name="description" content="TNS Surveillance - self-hosted, local only NVR and AI surveillance." />`.
       - Update `<link rel="mask-icon" href="./static/safari-pinned-tab.svg" color="#5bbad5">` (line 15) to `color="#0A6FB7"`.
       - Replace `<meta name="apple-mobile-web-app-title" content="Viseron">` and `<meta name="application-name" content="Viseron">` (lines 17-18) with `content="TNS Surveillance"`.
       - Update `<meta name="msapplication-TileColor" content="#da532c">` (line 19) to `content="#0A1929"`.
       - Keep `<script type="module" src="/src/index.tsx"></script>` in `index.html` and `<script type="module" src="/src/404.tsx"></script>` in `404.html`, plus `<meta name="theme-color">` and `./static/...` links intact.
    2. In `viseron/frontend/public/static/manifest.json`:
       - Set `"short_name": "TNS"`, `"name": "TNS Surveillance"`, `"description": "Self-hosted, local only NVR and AI Computer Vision surveillance suite."`.
       - Replace `icons[0].src` `"viseron-logo.svg"` with `"tns-logo.svg"`, keeping `type: "image/svg+xml"`, `sizes: "any"`, and preserving the `192x192` / `512x512` `android-chrome-*.png` entries and `screenshots`.
    3. In `viseron/frontend/public/static/browserconfig.xml`:
       - Replace `%PUBLIC_URL%/static/mstile-150x150.png` with `./mstile-150x150.png` (relative to `/static/browserconfig.xml` so it works under root `/` and Ingress subpaths, since Vite does not expand `%PUBLIC_URL%`).
       - Update `<TileColor>#da532c</TileColor>` to `<TileColor>#0A1929</TileColor>`.
    4. Format `public/static/manifest.json` with Prettier so JSON formatting stays clean.

    AVOID: Leaving `%PUBLIC_URL%` in `browserconfig.xml` or replacing `404.html`'s `/src/404.tsx` script tag with `/src/index.tsx`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import json, xml.etree.ElementTree as ET; idx=open('viseron/frontend/index.html',encoding='utf-8').read(); nf=open('viseron/frontend/404.html',encoding='utf-8').read(); assert '<title>TNS Surveillance</title>' in idx and '<title>TNS Surveillance</title>' in nf; assert '#0A6FB7' in idx and '#0A1929' in idx and '#0A6FB7' in nf and '#0A1929' in nf; assert 'viseron' not in idx.lower() and 'viseron' not in nf.lower(); assert '/src/index.tsx' in idx and '/src/404.tsx' in nf; m=json.load(open('viseron/frontend/public/static/manifest.json',encoding='utf-8')); assert m['name']=='TNS Surveillance' and m['short_name']=='TNS' and m['icons'][0]['src']=='tns-logo.svg'; bc=ET.parse('viseron/frontend/public/static/browserconfig.xml').getroot(); assert bc.findtext('.//TileColor')=='#0A1929' and bc.find('.//square150x150logo').attrib['src']=='./mstile-150x150.png'; print('OK')"
    Push-Location viseron/frontend; try { npx prettier --check public/static/manifest.json; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    `index.html`, `404.html`, `manifest.json`, and `browserconfig.xml` all use "TNS Surveillance" metadata, `#0A6FB7`/`#0A1929` brand colors, and `tns-logo.svg` with zero `"Viseron"` or `%PUBLIC_URL%` leftovers.
  </done>
</task>

<task type="auto">
  <name>Rebrand Header, Drawer (non-colliding version badge), and Footer to TNS Surveillance</name>
  <files>
    viseron/frontend/src/components/header/Header.tsx
    viseron/frontend/src/components/header/Drawer.tsx
    viseron/frontend/src/components/footer/Footer.tsx
  </files>
  <action>
    Update the persistent app shell components for the landscape `TnsLogo` and `"TNS Surveillance"` brand:
    1. `viseron/frontend/src/components/header/Header.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` (line 19) with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Replace `<ViseronLogo width={40} height={40} style={{ marginTop: "4px" }} />` (lines 160-164) with `<TnsLogo height={28} style={{ width: "auto", marginTop: "4px", display: "block" }} role="img" aria-label="TNS Surveillance Logo" />` so the `~3.02:1` landscape wordmark renders proportionally (`~85x28px`) inside the `56px` header without stretching.
       - Preserve `<Box component={RouterLink} to="/" aria-label="Home" ...>` and the `Logout` `<IconButton>` required by `tests/components/header/Header.test.tsx`.
       - Update line 258 safe-mode warning text from `"Viseron is running in safe mode..."` to `"TNS Surveillance is running in safe mode. Cameras are not loaded and no recordings are made. Please check the logs for more information."`.
    2. `viseron/frontend/src/components/header/Drawer.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` (line 27) with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Refactor `AppDrawerHeader()` (lines 152-203) to eliminate the absolute `left: "87px"` version-badge overlap:
         - Replace `<ViseronLogo width={40} height={40} />` with `<TnsLogo height={22} style={{ width: "auto", display: "block", flexShrink: 0 }} role="img" aria-label="TNS Surveillance Logo" />`.
         - Update the title + version wrapper to flex baseline alignment (`sx={{ display: "flex", alignItems: "baseline", gap: 0.75, minWidth: 0 }}`), remove `paddingRight: "50px"` and `position: "absolute", top: 0, left: "87px"`, render `<Typography variant="subtitle1" noWrap sx={{ fontWeight: 600 }}>TNS Surveillance</Typography>`, and render `{version && <Typography variant="caption" color="text.secondary" sx={{ fontSize: "0.65rem", flexShrink: 0 }}>{version}</Typography>}`. Adjust `Container` padding (`paddingX: 1.5`) so the header fits comfortably.
       - Keep `getDrawerItems` structure and `Timelapse` dynamic link intact (`tests/pages/timelapse/Timelapse.test.tsx` tests `AppDrawer`); `/components` route wiring in `Drawer.tsx` will be added in Plan 4.5 once `Components.tsx` is built.
    3. `viseron/frontend/src/components/footer/Footer.tsx`:
       - Update line 57 from `Viseron / {version} / {gitCommit}` to `TNS Surveillance / {version} / {gitCommit}`.
       - Leave `Components` route linking for Plan 4.5 so all `/components` wiring lands together after `Components.tsx` exists.
    4. Format all 3 files with `npx prettier --write`.

    AVOID: Keeping `width={40} height={40}` on `<TnsLogo />` (squishes `933x309` horizontally) or keeping `position: "absolute", left: "87px"` in `Drawer.tsx` (collides with `"TNS Surveillance"`).
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/components/header/Header.tsx src/components/header/Drawer.tsx src/components/footer/Footer.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/components/header/Header.tsx src/components/header/Drawer.tsx src/components/footer/Footer.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx vitest run tests/components/header/Header.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    `Header.tsx`, `Drawer.tsx`, and `Footer.tsx` display proportional `<TnsLogo />` and `"TNS Surveillance"` branding with non-overlapping flex version badge, and pass Prettier, ESLint, `tsc`, and `Header.test.tsx`.
  </done>
</task>

<task type="auto">
  <name>Migrate Loading, ErrorMessage, NoCamerasConfigured, Login, Onboarding, and Timelapse to landscape TnsLogo without spin</name>
  <files>
    viseron/frontend/src/components/loading/Loading.tsx
    viseron/frontend/src/components/error/ErrorMessage.tsx
    viseron/frontend/src/components/camera/NoCamerasConfigured.tsx
    viseron/frontend/src/pages/Login.tsx
    viseron/frontend/src/pages/Onboarding.tsx
    viseron/frontend/src/pages/timelapse/Timelapse.tsx
  </files>
  <action>
    Update all 6 state and onboarding/auth views to render `<TnsLogo />` with proportional `~3.02:1` dimensions, replace awkward 360-degree wordmark spins with subtle pulse/glow transitions, and update `"Viseron"` strings:
    1. `viseron/frontend/src/components/loading/Loading.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Replace square `width: 150, height: 150` and `@keyframes viseron-spin` (`rotate(0deg)` -> `rotate(360deg)`) on lines 39-52 with proportional container `sx={{ width: 220, maxWidth: "70vw", display: "flex", justifyContent: "center", alignItems: "center", "& > *": { animation: "tns-pulse 2.4s ease-in-out infinite", display: "block" }, "@keyframes tns-pulse": { "0%, 100%": { opacity: 1, transform: "scale(1)" }, "50%": { opacity: 0.78, transform: "scale(0.97)" } } }}`.
       - Render `<TnsLogo width="100%" style={{ height: "auto" }} role="img" aria-label="TNS Surveillance Logo" />` (preserving `role="img"` asserted by `Loading.test.tsx`).
    2. `viseron/frontend/src/components/error/ErrorMessage.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Replace `<ViseronLogo width={120} height={120} />` in `ErrorMessage` (line 38), `ErrorBoundaryInner` (line 191), and `ErrorBoundaryOuter` (line 300) with `<TnsLogo width={180} style={{ height: "auto", maxWidth: "100%", display: "block" }} role="img" aria-label="TNS Surveillance Logo" />`.
       - In `ErrorNotFound` (line 117, centered between the two `"4"` glyphs), wrap `<TnsLogo width={140} style={{ height: "auto", maxWidth: "100%", display: "block" }} role="img" aria-label="TNS Surveillance Logo" />` in `<Box sx={{ mx: { xs: 1, sm: 2 }, display: "flex", alignItems: "center" }}>`.
    3. `viseron/frontend/src/components/camera/NoCamerasConfigured.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Replace lines 28-40 with `<Box display="flex" justifyContent="center" alignItems="center" sx={{ width: 210, maxWidth: "70vw" }}><TnsLogo width="100%" style={{ height: "auto", display: "block" }} role="img" aria-label="TNS Surveillance Logo" /></Box>`.
    4. `viseron/frontend/src/pages/Login.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Remove square `width: 150, height: 150` and `viseron-slow-spin` 360-degree rotation (lines 236-256); use `sx={{ display: "flex", justifyContent: "center", alignItems: "center", width: 220, maxWidth: "70vw", margin: "0 auto", mb: 1.5, "& > *": { animation: "tns-glow 6s ease-in-out infinite", display: "block" }, "@keyframes tns-glow": { "0%, 100%": { opacity: 1 }, "50%": { opacity: 0.85 } } }}` with `<TnsLogo width="100%" style={{ height: "auto" }} role="img" aria-label="TNS Surveillance Logo" />`.
       - Update line 263: `"Viseron Login"` -> `"TNS Surveillance Login"`.
    5. `viseron/frontend/src/pages/Onboarding.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Remove square `width: 150, height: 150` and `viseron-slow-spin` 360-degree rotation (lines 200-220); use proportional landscape container (`width: 220, maxWidth: "70vw", margin: "0 auto", mb: 1.5`) with gentle `tns-glow` opacity transition and `<TnsLogo width="100%" style={{ height: "auto", display: "block" }} role="img" aria-label="TNS Surveillance Logo" />`.
       - Update line 222: `"Welcome to Viseron!"` -> `"Welcome to TNS Surveillance!"`.
    6. `viseron/frontend/src/pages/timelapse/Timelapse.tsx`:
       - Replace `import ViseronLogo from "svg/viseron-logo.svg?react";` with `import TnsLogo from "svg/tns-logo.svg?react";`.
       - Update line 28 to `<TnsLogo width={210} style={{ height: "auto", maxWidth: "70vw", display: "block" }} role="img" aria-label="TNS Surveillance" />`. Keep `"Open Documentation"` link label untouched (`Timelapse.test.tsx`).
    7. Format all 6 files with `npx prettier --write`.

    AVOID: Keeping 360-degree `rotate(...)` keyframes on the wide `"TNS"` wordmark or omitting `role="img"` on `<TnsLogo />` in `Loading.tsx`.
  </action>
  <verify>
    Push-Location viseron/frontend; try { npx prettier --check src/components/loading/Loading.tsx src/components/error/ErrorMessage.tsx src/components/camera/NoCamerasConfigured.tsx src/pages/Login.tsx src/pages/Onboarding.tsx src/pages/timelapse/Timelapse.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx eslint src/components/loading/Loading.tsx src/components/error/ErrorMessage.tsx src/components/camera/NoCamerasConfigured.tsx src/pages/Login.tsx src/pages/Onboarding.tsx src/pages/timelapse/Timelapse.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npm run lint:types; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }; npx vitest run tests/components/loading/Loading.test.tsx tests/pages/timelapse/Timelapse.test.tsx tests/context/AuthContext.test.tsx; if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE } } finally { Pop-Location }
  </verify>
  <done>
    All 6 view components render `<TnsLogo />` proportionally without 360-degree wordmark rotation, display `"TNS Surveillance"` copy, and pass Prettier, ESLint, `tsc`, and Vitest.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `index.html`, `404.html`, `manifest.json`, and `browserconfig.xml` have `"TNS Surveillance"` copy and zero `"Viseron"` or `%PUBLIC_URL%` strings
- [ ] `Header.tsx`, `Drawer.tsx`, `Footer.tsx`, `Loading.tsx`, `ErrorMessage.tsx`, `NoCamerasConfigured.tsx`, `Login.tsx`, `Onboarding.tsx`, and `Timelapse.tsx` render `tns-logo.svg` with `~3.02:1` landscape geometry, no wordmark 360-deg spin, and non-overlapping `Drawer.tsx` version badge
- [ ] Modified files pass Prettier, ESLint, `tsc`, and affected component Vitest suites

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in existing UI tests
