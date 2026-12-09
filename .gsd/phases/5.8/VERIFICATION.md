---
phase: 5.8
verified: 2026-12-09T07:30:14Z
status: passed
score: 14/14 must-haves verified
is_re_verification: false
---

# Phase 5.8 Verification

## Phase Goal
Fix live-verified ONVIF NVR/camera onboarding defects and polish UX:
1. **Backend ONVIF & NVR Probing (`5.8-1`):** Sort WS-Discovery devices numerically by IP and port (`discover_onvif_devices`), exclude bogus `video_source_token=None` profiles when real video-source profiles exist, group profiles by `VideoSourceConfiguration.SourceToken` before global resolution ranking, order channel groups naturally by numeric channel (`1..64`), rank explicit Main vs Substream hints ahead of `0x0` resolution (`_stream_role_score`), query `media.GetOSDs(ConfigurationToken=vsc.token)` once per unique `VideoSourceConfiguration.token` for `channel_name` with graceful fault tolerance, parse `rtsp_port` / `recommended_rtsp_port`, and support explicit `channel_paths` and optional `path_template` in `probe_nvr_channels()`, `POST /api/v1/nvr/probe`, and `POST /api/v1/nvr/bulk`.
2. **Frontend Exclusive ONVIF Mode & UX Sync (`5.8-2`):** Add an exclusive `ONVIF` vs `Manual RTSP` connection mode toggle (default `ONVIF`) in both `AddNvrDialog` and `AddCameraDialog`, hide manual RTSP fields in `ONVIF` mode without template fallback, replace device/profile chips and selects with searchable MUI `Autocomplete` selectors, synchronize all fields and clear stale state on device/profile switches, populate editable channel names from ONVIF OSD `channel_name`, add `Search Channels`, align action toolbars on a single line, and wire `Probe Online Channels` + bulk submit to explicit `channel_paths`.
3. **Verification, Build & Dual-OS Sync (`5.8-3`):** Expand backend unit/API and frontend Vitest regression suites, pass Ruff/Pytest/Prettier/ESLint/TypeScript/Vitest/Vite production build (`viseron/frontend/dist/`), and synchronize `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.

---

## Must-Haves

### Truths
| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | `discover_onvif_devices()` returns deduplicated ONVIF devices sorted numerically by IPv4 address (then IPv6, then hostname) and port rather than random UDP reply order. | ✓ VERIFIED | Inspected `viseron/tns/helpers/onvif_discovery.py` (`_discovery_sort_key` lines 392–409 using `ipaddress.ip_address()`, `(0, int(ip_obj), port)` for IPv4, `(1, int(ip_obj), port)` for IPv6, `(2, host.lower(), port)` for hostnames, plus `(host, port)` deduplication and `results.sort(key=_discovery_sort_key)` at line 485). Verified via `test_discover_onvif_devices_sorts_by_ip_and_port` in `pytest tests/helpers/test_onvif_discovery.py` (`PASSED`). |
| 2 | `probe_onvif_profiles()` groups profiles by `VideoSourceConfiguration.SourceToken` BEFORE global resolution ranking, excludes bogus `video_source_token=None` profiles (such as `DevProfile_ResChl1`) whenever real video-source profiles exist, and orders channel groups naturally by numeric channel number (`1..16`, never lexicographical `1, 10, 11, 2` or resolution-scrambled). | ✓ VERIFIED | Inspected `viseron/tns/helpers/onvif_discovery.py`: `_probe_single_port()` filters `real_profiles` when `has_real_sources` is true (lines 1097–1102) and invokes `_build_channel_groups(real_profiles, osd_names_by_vsc=osd_names)` at line 1121 BEFORE global sorting `ranked_profiles` at line 1122; `_build_channel_groups()` (lines 975–1062) also filters null-source profiles and sorts by `_extract_channel_number()` (lines 925–973: `VideoSourceConfiguration.Name`, RTSP path regexes, `SourceToken` / natural digit tuples) while preserving explicit `1..64` indices. Verified via `test_probe_onvif_profiles_cp_vnr_ordering_ranking_osd_and_rtsp_port` (`[1, 2, 8, 10, 11]`, no `video_source_token=None` entry). |
| 3 | `_profile_rank_key()` and `_select_main_and_substream()` recognize explicit Main vs Substream hints (`mainstream`/`main`/`s0`/`subtype=0` vs `substream`/`sub`/`s1`/`s2`/`subtype=1`) so a `0x0` `MainStream` outranks a `SubStream1` reporting `352x288`. | ✓ VERIFIED | Inspected `viseron/tns/helpers/onvif_discovery.py`: `_stream_role_score()` (lines 680–706) scores Sub (`0`), Neutral (`1`), and Main (`2`); `_profile_rank_key()` (lines 709–718) orders `(has_rtsp_path, _stream_role_score(profile), pixels, bitrate, fps)`; `_select_main_and_substream()` (lines 721–750) picks `SubStream1` (`352x288`) over `SubStream2` (`0x0`) when `main_pixels == 0`. Verified via `test_probe_onvif_profiles_cp_vnr_ordering_ranking_osd_and_rtsp_port`. |
| 4 | `probe_onvif_profiles()` safely queries `media.GetOSDs(ConfigurationToken=vsc.token)` once per unique `VideoSourceConfiguration.token`, skips SOAP faults/unsupported devices/`None`/date-time OSDs gracefully, attaches `channel_name` on each channel in `channels[]`, and exposes `rtsp_port` parsed from stream URIs. | ✓ VERIFIED | Inspected `viseron/tns/helpers/onvif_discovery.py`: `extract_rtsp_port()` (lines 489–516), `_extract_profile_record()` capturing `rtsp_port` and `_vsc_config_token` (lines 647–677), `_fetch_osd_names()` (lines 885–922) deduplicating `vsc_tokens`, handling list/tuple/`.OSDs`/`.OSD` while rejecting `MagicMock` scalars via `_optional_str()`, filtering `Image` / `Date`/`Time`/`DateAndTime` / `_is_timestamp_like_osd()`, stopping early on unsupported SOAP faults, and stripping private `_` keys before return (lines 1124–1126). Verified via `test_probe_onvif_profiles_cp_vnr_ordering_ranking_osd_and_rtsp_port` (`5` unique `GetOSDs` calls), `test_probe_onvif_profiles_get_osds_fault_resilience`, and `test_profiles_endpoint_success_and_error_mappings`. |
| 5 | `PROBE_NVR_SCHEMA` and `probe_nvr_channels()` accept optional `channel_paths` (making `path_template` optional when `channel_paths` covers every requested channel), and `BULK_NVR_SCHEMA` + `_add_nvr_channels_to_config()` allow omitting `path_template` when every channel in `channels[]` supplies an explicit `path`. | ✓ VERIFIED | Inspected `viseron/tns/helpers/nvr_presets.py` (`_probe_single_channel` accepting direct `path`, `probe_nvr_channels` accepting `path_template=""` and `channel_paths`, validating coverage prior to `ThreadPoolExecutor` at lines 362–370) and `viseron/tns/components/webserver/api/v1/nvr.py` (`PROBE_NVR_SCHEMA`, `BULK_NVR_CHANNEL_SCHEMA` with optional `port`, `BULK_NVR_SCHEMA`, `post_probe_endpoint` lines 420–481, `_add_nvr_channels_to_config` lines 179–188 & 266–323). Verified via `test_probe_nvr_channels_explicit_channel_paths_and_missing_error` and `test_nvr_probe_and_bulk_pure_onvif_without_path_template`. |
| 6 | Both `AddNvrDialog` and `AddCameraDialog` expose an exclusive Connection Mode toggle (`'ONVIF'` vs `'Manual RTSP'`) defaulting to `'ONVIF'`. | ✓ VERIFIED | Inspected `AddNvrDialog.tsx` (lines 105, 689, 870–887) and `AddCameraDialog.tsx` (lines 155, 367, 641–658) confirming `<ToggleButtonGroup exclusive>` with `ONVIF` and `Manual RTSP` defaulting to `"onvif"` and resetting on `resetForm()`. Verified in Vitest (`AddNvrDialog.test.tsx` & `AddCamera.test.tsx`). |
| 7 | In `ONVIF` mode, all manual RTSP fields (`NVR / DVR Brand Preset`, `Main/Substream Path Templates`, `Format` dropdown, manual `Stream`/`Substream Path` inputs, and NVR manual `From`/`To` range clutter) are hidden, and Probe/Submit never send or fall back to manual RTSP templates. | ✓ VERIFIED | Inspected `AddNvrDialog.tsx` (conditional rendering at lines 1044–1181 & 1243–1390; `previewUrl`, `handleProbe`, `handleSubmit` using `channelOnvifPaths` / `brand: "onvif"` / `path_template: ""`) and `AddCameraDialog.tsx` (conditional rendering at lines 831–1143; `effectivePath`, `effectiveSubPath`, `effectivePort` computed purely from ONVIF profiles). Verified by Vitest MSW assertions (`expect(probeRequest).not.toHaveProperty("path_template")`, `path_template: ""`, hidden manual controls). |
| 8 | Discovered ONVIF devices render in a searchable MUI `Autocomplete` dropdown (filterable by IP, name, model, or hardware) without confusing `:80` with the RTSP port (omitting `:80` or showing ONVIF port in a muted secondary caption). | ✓ VERIFIED | Inspected `AddNvrDialog.tsx` (`formatDiscoveredDeviceLabel` lines 63–71, `<Autocomplete>` lines 939–1003) and `AddCameraDialog.tsx` (`formatDiscoveredDeviceLabel` lines 88–96, `<Autocomplete>` lines 710–770) rendering `IP: ... · ONVIF port ...` caption via `createElement("li", optionProps, ...)`. Verified in Vitest (`combobox` filtering & option selection). |
| 9 | Switching discovered ONVIF devices updates host, ONVIF port, auto-filled name/prefix (tracked via `nameAutoFilled`), and resets stale profiles, channel mappings, channel names, probe results, errors, and search queries; switching ONVIF profiles in `AddCameraDialog` immediately updates `path`, `substreamPath`, `port` (when `rtsp_port` is present), and `Stream URL` preview. | ✓ VERIFIED | Inspected `AddNvrDialog.tsx` (`handleSelectDiscoveredDevice` lines 512–542, `handleHostChange` lines 544–561) and `AddCameraDialog.tsx` (`handleSelectDiscoveredDevice` lines 439–470, `handleHostChange` lines 472–485, `handleMainProfileSelect`/`handleSubProfileSelect` lines 572–585, `effectivePort`/`previewUrl` lines 253–357). Verified in Vitest (`Front Gate ONVIF` -> `Office NVR` switch and `Profile_Alt` port `8554` preview update). |
| 10 | `AddNvrDialog` auto-fills fetched ONVIF OSD `channel_name` values into editable channel name inputs, provides a search bar across fetched ONVIF channels, aligns the channel/probe toolbar side-by-side without wrapping `'To'` onto a second line, and sends explicit `channel_paths` from `channelOnvifPaths` in `ONVIF` mode. | ✓ VERIFIED | Inspected `AddNvrDialog.tsx` (`setChannelNames(nextNames)` at lines 623–647, `Search Channels` `<TextField>` at lines 1451–1479, `filteredChannels` at lines 249–281, single-line toolbars with `whiteSpace: "nowrap"`, `flexShrink: 0`, `sm: "nowrap"`, `width: 68` at lines 1244–1389, `handleProbe` lines 418–456). Verified in Vitest (`TRANING ENTRY` / `MAIN ENTRY` inputs, `Search Channels` + clear button, and `channel_paths` request payload). |
| 11 | Backend unit and API tests cover IP-sorted ONVIF discovery, exclusion of `video_source_token=None` bogus profiles, natural numeric channel ordering before ranking, `MainStream 0x0` outranking `SubStream1 352x288`, `GetOSDs` `channel_name` extraction and fault tolerance, `rtsp_port` parsing, and explicit `channel_paths` / optional `path_template` in NVR probe & bulk APIs. | ✓ VERIFIED | Inspected `test_onvif_discovery.py` (lines 615–863), `test_onvif_api.py` (lines 181–260), and `test_nvr_api.py` (lines 127–181 & 472–607). Executed `pytest` across all 6 backend ONVIF/NVR/camera/component suites (`41 passed` in `13.93s`) plus reload/credentials suites (`6 passed` in `2.47s`). |
| 12 | Frontend Vitest suites verify exclusive `ONVIF` vs `Manual RTSP` modes (default `ONVIF`), searchable `Autocomplete` device & profile dropdowns, full field sync on device/profile switching, OSD channel names & search filtering in `AddNvrDialog`, and ONVIF `channel_paths` probing. | ✓ VERIFIED | Inspected `AddNvrDialog.test.tsx` (4 tests, lines 25–691) and `AddCamera.test.tsx` (6 tests, lines 25–587) plus `handlers.ts` (lines 1342–1403). Executed full Vitest suite (`49` test files, `294` tests passed). |
| 13 | Backend Ruff + Pytest and Frontend Prettier/ESLint + `tsc` + full Vitest suite + production Vite build (`viseron/frontend/dist/`) all pass with exit code `0`. | ✓ VERIFIED | Executed every check directly after final commits on `win` (`047c1ad`): `ruff check tns tests` (`All checks passed!`), `pytest` (`41 passed` + `6 passed`), `prettier --check` (7 files passed), `npm run lint:eslint` (exit `0`), `npx tsc --noEmit` (exit `0`), `npm run test -- --run` (`49` files / `294` tests passed), `npm run build` (`9721` modules built in `27.43s`), and verified `viseron/frontend/dist/assets/Cameras-tJbAZUEq.js` contains Phase 5.8 bundles (`Manual RTSP`, `ONVIF Main Profile`, `Search Channels`, `channel_paths`). |
| 14 | `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md` are fully synchronized with Phase 5.8 changes and Phase 6 notes. | ✓ VERIFIED | Inspected `.gsd/POST_PHASE_5_CHANGES.md` (Item `34`, lines 271–291, `updated: 2026-12-09T07:15:00Z`), `.gsd/LINUX_GUIDE.md` (`synced_through: Phase 5.8`, Section 5 item 5, Section 7 `2026-12-09 (Phase 5.8)`), and `.gsd/WINDOWS_GUIDE.md` (`synced_through: Phase 5.8`, Section 5 item 5, Section 7 `2026-12-09 (Phase 5.8)`). Verified via Python doc sync check (exit `0`) and commit `204e91c` in `git log`. |

---

### Artifacts
| Path | Exists | Substantive | Wired |
|------|--------|-------------|-------|
| `viseron/tns/helpers/onvif_discovery.py` | ✓ | ✓ | ✓ |
| `viseron/tns/helpers/nvr_presets.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/nvr.py` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/onvif.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/nvr.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/mocks/handlers.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddNvrDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddCameraDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/tests/helpers/test_onvif_discovery.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/webserver/api/v1/test_onvif_api.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/webserver/api/v1/test_nvr_api.py` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/AddNvrDialog.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/AddCamera.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/dist/index.html` (+ `assets/`) | ✓ | ✓ | ✓ |
| `.gsd/POST_PHASE_5_CHANGES.md` | ✓ | ✓ | ✓ |
| `.gsd/LINUX_GUIDE.md` | ✓ | ✓ | ✓ |
| `.gsd/WINDOWS_GUIDE.md` | ✓ | ✓ | ✓ |

---

### Key Links
| From | To | Via | Status |
|------|----|-----|--------|
| `viseron/tns/helpers/onvif_discovery.py` | `viseron/tns/components/webserver/api/v1/onvif.py` | `discover_onvif_devices()` & `probe_onvif_profiles()` returning IP-sorted devices, ordered `channels[]` with `channel_name` + `rtsp_port`, and corrected main/sub paths | ✓ WIRED |
| `viseron/tns/components/webserver/api/v1/nvr.py` | `viseron/tns/helpers/nvr_presets.py` | `post_probe_endpoint()` validating and forwarding optional `path_template` and `channel_paths` dict to `probe_nvr_channels()` | ✓ WIRED |
| `viseron/frontend/src/components/camera/AddNvrDialog.tsx` | `/api/v1/nvr/probe` & `/api/v1/nvr/bulk` | ONVIF mode submitting `channel_paths` (without `path_template`) from `channelOnvifPaths` plus OSD-synced `channelNames` and per-channel `port` | ✓ WIRED |
| `viseron/frontend/src/components/camera/AddCameraDialog.tsx` | `/api/v1/onvif/profiles` & `/api/v1/cameras` | Searchable `Autocomplete` profile selection updating `path`, `substreamPath`, `port` (`rtsp_port`), and `Stream URL` preview immediately | ✓ WIRED |
| `viseron/frontend/tests/pages/AddNvrDialog.test.tsx` & `AddCamera.test.tsx` | `viseron/frontend/src/components/camera/AddNvrDialog.tsx` & `AddCameraDialog.tsx` | Vitest + MSW verifying `ONVIF` default mode, `Manual RTSP` opt-in, `Autocomplete` filtering/sync, OSD names, search, and `channel_paths` requests | ✓ WIRED |
| `viseron/frontend/dist/` | `viseron/tns/components/webserver/frontend_handler.py` | Production Vite bundle (`resolve_frontend_dir()`) served by Tornado `:8888` containing Phase 5.8 bundles | ✓ WIRED |

---

## Empirical Command Outputs

All checks ran cleanly on branch `win` at commit `047c1ad751b4ea65e27c0cd77dcfa7788027b764` (`git status -s` clean before and after verification):

1. **Backend Ruff:**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check tns tests`
   - Result: Exit `0` — `All checks passed!`
2. **Backend Pytest (Phase 5.8 ONVIF, NVR, Camera & Component Suites):**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests\helpers\test_onvif_discovery.py tests\components\onvif\test_init.py tests\components\webserver\api\v1\test_onvif_api.py tests\components\webserver\api\v1\test_nvr_api.py tests\components\webserver\api\v1\test_cameras_add.py tests\components\webserver\api\v1\test_components.py -v`
   - Result: Exit `0` — `41 passed, 64 warnings in 13.93s`
3. **Backend Pytest (Non-Disruptive Reload & Credentials Regression Suites):**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe tests\test_reload_nondisruptive.py tests\components\webserver\api\v1\test_cameras_credentials.py -v`
   - Result: Exit `0` — `6 passed in 2.47s`
4. **Frontend Prettier:**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npx prettier --check src/lib/api/onvif.ts src/lib/api/nvr.ts src/components/camera/AddNvrDialog.tsx src/components/camera/AddCameraDialog.tsx tests/mocks/handlers.ts tests/pages/AddNvrDialog.test.tsx tests/pages/AddCamera.test.tsx`
   - Result: Exit `0` — `All matched files use Prettier code style!`
5. **Frontend ESLint:**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npm run lint:eslint`
   - Result: Exit `0` (0 errors, 0 warnings across `src/**/**.{js,jsx,ts,tsx,json}`)
6. **Frontend TypeScript:**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npx tsc --noEmit`
   - Result: Exit `0`
7. **Frontend Full Vitest Suite:**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npm run test -- --run`
   - Result: Exit `0` — `Test Files 49 passed (49)`, `Tests 294 passed (294)` (`AddCamera.test.tsx` `6` tests + `AddNvrDialog.test.tsx` `4` tests all passed)
8. **Frontend Vite Production Build & Bundle Check:**
   - Command: `Set-Location c:\Users\ACER\Desktop\tns\viseron\frontend; npm run build`
   - Result: Exit `0` — `tsc && vite build`, `✓ 9721 modules transformed.`, `✓ built in 27.43s`, `dist/index.html` (`2.84 kB`), `dist/assets/Cameras-tJbAZUEq.js` (`51.29 kB`), `dist/assets/Autocomplete-D1ZF3A5h.js` (`24.12 kB`). Verified `Cameras-*.js` bundle contains `channel_paths`, `Manual RTSP`, `ONVIF Main Profile`, and `Search Channels`.
9. **Doc Sync & Anti-Pattern Scans:**
   - Python doc sync check across `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`: Exit `0` (`MISSING: []`).
   - `Select-String` scans on Phase 5.8 Python and TypeScript files for `TODO|FIXME|XXX|HACK|coming soon|Not implemented|viseron`, `pathlib`, and Voluptuous `lambda` validators: zero stub implementations, zero `pathlib`/Voluptuous `lambda` violations, and zero `Viseron` user-facing copy (only existing internal `viseronAPI` client identifier in `onvif.ts`/`nvr.ts` and `"not implemented"` SOAP error phrase in `_UNSUPPORTED_OSD_PHRASES`).

---

## Anti-Patterns Found
- None.

---

## Human Verification Recommended (Live Hardware / Visual Check)
All automated tests, contracts, builds, and documentation checks passed. When testing on the live LAN against physical NVR/camera hardware (e.g., CP Plus `CP-VNR-3216` at `192.168.11.75`), optionally confirm:
1. **Live ONVIF NVR Onboarding (`+ Add NVR / DVR`):** Click **Scan LAN (ONVIF)** -> select NVR from searchable `Autocomplete` -> **Fetch ONVIF Profiles** -> verify channels appear in exact numeric order (`1..16`, no bogus Ch 17), real OSD camera names populate, `Search Channels` filters rows, `Fetch ONVIF Profiles` + `Probe Online Channels` sit cleanly on one toolbar row, and **Probe Online Channels** marks active channels online without HTTP `401` template errors.
2. **Live ONVIF Camera Switching (`+ Add Camera`):** Switch between two discovered ONVIF devices and between ONVIF Main/Substream profiles in the searchable `Autocomplete` dropdowns and confirm Name, ID, Host, ONVIF Port, RTSP Port, and `Stream URL` preview update immediately.

---

## Verdict
**PASS (`14/14` must-haves verified).** Phase 5.8 is completely implemented, wired end-to-end across backend and frontend, rebuilt into `viseron/frontend/dist/`, empirically verified, and documented across `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.
