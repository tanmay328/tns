---
phase: 4
plan: 1
wave: 1
depends_on: []
files_modified:
  - assets/generate_brand_assets.py
  - viseron/frontend/src/svg/tns-logo.svg
  - viseron/frontend/public/static/tns-logo.svg
  - viseron/frontend/public/static/safari-pinned-tab.svg
  - viseron/frontend/public/static/favicon.ico
  - viseron/frontend/public/static/favicon-16x16.png
  - viseron/frontend/public/static/favicon-32x32.png
  - viseron/frontend/public/static/apple-touch-icon.png
  - viseron/frontend/public/static/android-chrome-192x192.png
  - viseron/frontend/public/static/android-chrome-512x512.png
  - viseron/frontend/public/static/viseron-logo.svg
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "TNS brand logo SVG (`tns-logo.svg`) preserves the ~3.02:1 landscape wordmark aspect ratio (`viewBox=\"0 0 933 309\"`) and renders crisp `#0A6FB7` letterforms with the bottom-right sparkle artifact removed"
    - "Square padded favicons and PWA icons (`favicon.ico` 16/32/48, `favicon-16x16.png`, `favicon-32x32.png`, `apple-touch-icon.png` 180x180, `android-chrome-192x192.png`, `android-chrome-512x512.png`) and monochrome vector `safari-pinned-tab.svg` are generated from `assets/tns-logo.png` without stretching or clipping"
    - "Legacy static `viseron/frontend/public/static/viseron-logo.svg` is removed"
  artifacts:
    - "assets/generate_brand_assets.py deterministically cleans `assets/tns-logo.png` and generates SVG, PNG, and ICO brand assets via `--group core|tiles|all`"
    - "viseron/frontend/src/svg/tns-logo.svg and viseron/frontend/public/static/tns-logo.svg exist with `viewBox=\"0 0 933 309\"`"
    - "viseron/frontend/public/static/safari-pinned-tab.svg exists as a square monochrome `<path fill=\"#000000\">` SVG"
    - "viseron/frontend/public/static/favicon.ico, favicon-16x16.png, favicon-32x32.png, apple-touch-icon.png, android-chrome-192x192.png, and android-chrome-512x512.png exist with exact target dimensions"
  key_links:
    - "assets/generate_brand_assets.py reads `assets/tns-logo.png` and outputs directly into `viseron/frontend/src/svg/` and `viseron/frontend/public/static/`"
---

# Plan 4.1: Generate TNS Brand SVGs, Favicons & PWA Icons

## Objective
Create a deterministic Python asset generator (`assets/generate_brand_assets.py`) driven by `assets/tns-logo.png` (`933x309`, `~3.02:1` `#0A6FB7` wordmark) that removes the bottom-right sparkle artifact and produces crisp vector `tns-logo.svg`, monochrome `safari-pinned-tab.svg`, transparent favicons (`favicon.ico`, `favicon-16x16.png`, `favicon-32x32.png`), and high-contrast padded PWA icons (`apple-touch-icon.png`, `android-chrome-192x192.png`, `android-chrome-512x512.png`).

Purpose: Replace all upstream Viseron circular-eyeball icon assets cleanly while respecting the landscape wordmark geometry and preventing stretching or cropping in browser tabs, PWA installs, and SVGR React imports.
Output: `assets/generate_brand_assets.py`, `viseron/frontend/src/svg/tns-logo.svg`, `viseron/frontend/public/static/tns-logo.svg`, `safari-pinned-tab.svg`, and generated PNG/ICO files (plus removal of `public/static/viseron-logo.svg`).

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/4/RESEARCH.md
- assets/tns-logo.png
- viseron/frontend/vite.config.ts

## Tasks

<task type="auto">
  <name>Create brand asset generator script and clean SVG wordmark + Safari pinned tab</name>
  <files>
    assets/generate_brand_assets.py
    viseron/frontend/src/svg/tns-logo.svg
    viseron/frontend/public/static/tns-logo.svg
    viseron/frontend/public/static/safari-pinned-tab.svg
    viseron/frontend/public/static/viseron-logo.svg
  </files>
  <action>
    Write `assets/generate_brand_assets.py` (using Pillow + stdlib, runnable via `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe`) supporting `--group core | tiles | all` (default `all`):
    1. Load `assets/tns-logo.png` (`933x309` RGBA) without modifying the source file on disk.
    2. Clean the bottom-right 4-point light-blue sparkle artifact on the `"S"` curve (`x >= 865, y >= 240`): replace lighter-blue interior pixels (`alpha >= 160` and `(r > 28 or g > 128)`) with `#0A6FB7` `(10, 111, 183, 255)` and remove any isolated `< 150px` disconnected noise islands via connected-component flood fill on the alpha mask (`alpha > 128`).
    3. Vectorize the cleaned silhouette into crisp SVG paths (marching-squares contour extraction on a 2x supersampled alpha mask + Douglas-Peucker/Chaikin smoothing or exact corner preservation for `"T"` and `"N"` and smooth curves for `"S"`, assembled with `fill-rule="evenodd"` so inner cutouts remain clean):
       - Emit `viseron/frontend/src/svg/tns-logo.svg` with `xmlns="http://www.w3.org/2000/svg"`, `viewBox="0 0 933 309"`, `preserveAspectRatio="xMidYMid meet"`, and `fill="#0A6FB7"`. Do NOT hardcode fixed `width="512" height="512"`; omit fixed pixel `width`/`height` attributes (or pair with `preserveAspectRatio="xMidYMid meet"`) so React SVGR callers control proportional sizing cleanly.
       - Copy exact SVG to `viseron/frontend/public/static/tns-logo.svg`.
       - Emit `viseron/frontend/public/static/safari-pinned-tab.svg` as a `1:1` square monochrome SVG (`viewBox="0 0 933 933"`, `width="933pt"`, `height="933pt"`) centering the `"TNS"` `<path>` vertically (`translate(0, 312)`) with `fill="#000000"` and no `<image>` tags.
    4. Remove `viseron/frontend/public/static/viseron-logo.svg` when `--group core` or `all` runs.

    AVOID: Embedding a raw uncleaned PNG with the sparkle watermark or forcing a `512x512` `1:1` viewBox onto the `933x309` landscape logo because that causes stretching or horizontal clipping.
    AVOID: Deleting `viseron/frontend/src/svg/viseron-logo.svg` in this plan because `src/` components still import it until Wave 2 finishes migrating them.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe assets\generate_brand_assets.py --group core
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import os; svg = open('viseron/frontend/src/svg/tns-logo.svg', encoding='utf-8').read(); pinned = open('viseron/frontend/public/static/safari-pinned-tab.svg', encoding='utf-8').read(); assert 'viewBox=\"0 0 933 309\"' in svg and '<path' in svg and '#0A6FB7' in svg and '<image' not in svg; assert 'viewBox=\"0 0 933 933\"' in pinned and '#000000' in pinned and '<image' not in pinned; assert os.path.isfile('viseron/frontend/public/static/tns-logo.svg'); assert not os.path.exists('viseron/frontend/public/static/viseron-logo.svg')"
  </verify>
  <done>
    Pure-vector `tns-logo.svg` (`src/svg/` and `public/static/`) and monochrome `safari-pinned-tab.svg` are generated cleanly from `assets/tns-logo.png`, and `public/static/viseron-logo.svg` is removed.
  </done>
</task>

<task type="auto">
  <name>Generate padded square favicons and PWA icon derivatives</name>
  <files>
    assets/generate_brand_assets.py
    viseron/frontend/public/static/favicon.ico
    viseron/frontend/public/static/favicon-16x16.png
    viseron/frontend/public/static/favicon-32x32.png
    viseron/frontend/public/static/apple-touch-icon.png
    viseron/frontend/public/static/android-chrome-192x192.png
    viseron/frontend/public/static/android-chrome-512x512.png
  </files>
  <action>
    Implement the `--group core` raster icon generation in `assets/generate_brand_assets.py` (and implement `--group tiles` cleanly so Plan 4.4 can invoke `--group tiles` without modifying this script) using Pillow `Image.Resampling.LANCZOS`:
    1. Render the cleaned `assets/tns-logo.png` (`933x309`) proportionally centered onto square canvases (never stretching `3.02:1` to `1:1`):
       - `favicon-16x16.png` (`16x16` RGBA, transparent background, logo width `14px` centered).
       - `favicon-32x32.png` (`32x32` RGBA, transparent background, logo width `28px` centered).
       - `favicon.ico` (multi-resolution ICO embedding `16x16`, `32x32`, and `48x48` transparent padded icons).
       - `apple-touch-icon.png` (`180x180` RGBA, solid `#FFFFFF` background so iOS does not render black transparency, logo scaled to `78%` width = `140px` centered).
       - `android-chrome-192x192.png` (`192x192` RGBA, solid `#FFFFFF` background, logo scaled to `72%` width = `138px` centered inside the PWA maskable safe zone).
       - `android-chrome-512x512.png` (`512x512` RGBA, solid `#FFFFFF` background, logo scaled to `72%` width = `368px` centered inside the PWA maskable safe zone).
    2. Also include the `--group tiles` subcommand logic in `assets/generate_brand_assets.py` for `mstile-70x70.png`, `mstile-144x144.png`, `mstile-150x150.png`, `mstile-310x150.png` (`310x150` landscape canvas), and `mstile-310x310.png` (`#FFFFFF` background, centered padded `#0A6FB7` wordmark) so Plan 4.4 can generate them directly without editing this script.
    3. Re-run `--group core` and verify all generated image sizes and non-empty pixel data using Pillow.

    AVOID: Stretching the `933x309` image vertically to fill `1:1` squares or using a dark `#0A1929` opaque background behind `#0A6FB7` text where contrast drops below readable levels.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe assets\generate_brand_assets.py --group core
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "from PIL import Image; expected = {'favicon-16x16.png': (16,16), 'favicon-32x32.png': (32,32), 'apple-touch-icon.png': (180,180), 'android-chrome-192x192.png': (192,192), 'android-chrome-512x512.png': (512,512)}; [assert_val for name, sz in expected.items() for assert_val in [Image.open(f'viseron/frontend/public/static/{name}').size == sz] if not assert_val]; assert all(Image.open(f'viseron/frontend/public/static/{n}').size == s for n, s in expected.items()); ico = Image.open('viseron/frontend/public/static/favicon.ico'); assert {(16,16), (32,32), (48,48)}.issubset(ico.info.get('sizes', set()))"
  </verify>
  <done>
    All 6 core favicon and PWA icons exist in `viseron/frontend/public/static/` with exact dimensions, proper aspect-ratio centering, and multi-size `favicon.ico` verified by Pillow.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `viseron/frontend/src/svg/tns-logo.svg` and `viseron/frontend/public/static/tns-logo.svg` have `viewBox="0 0 933 309"`, pure `#0A6FB7` vector `<path>` geometry, and no sparkle artifact
- [ ] `viseron/frontend/public/static/safari-pinned-tab.svg` is a `1:1` monochrome `#000000` vector SVG
- [ ] `favicon.ico` (16/32/48), `favicon-16x16.png`, `favicon-32x32.png`, `apple-touch-icon.png`, `android-chrome-192x192.png`, and `android-chrome-512x512.png` match exact pixel specs without stretching
- [ ] `viseron/frontend/public/static/viseron-logo.svg` is removed

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in frontend assets
