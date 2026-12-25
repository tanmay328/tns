---
phase: 5.7
verified: 2026-12-08T12:05:00Z
status: passed
score: 12/12 must-haves verified
is_re_verification: false
---

# Phase 5.7 Verification

## Phase Goal
Enable ONVIF across all cameras and NVRs/DVRs with zero manual RTSP path guessing:
1. Harden the `onvif` component runtime lifecycle for hot-reloads, optional port/credential defaults, clean unload, and per-camera error isolation (`onvif/__init__.py`), and provide a shared `onvif_discovery` helper (`WS-Discovery`, auto-port probing `[80, 8000, 8080, 8899]`, `CacheMode.MEM` Media `GetProfiles`/`GetStreamUri` probing with HTTP Digest and Media2 fallbacks, NVR `VideoSourceConfiguration.SourceToken` grouping, and `!secret`-safe `ruamel.yaml` config upserts).
2. Expose admin-only REST endpoints (`POST /api/v1/onvif/discover`, `POST /api/v1/onvif/profiles`, `POST /api/v1/onvif/enable-all`) and default `enable_onvif: true` & `onvif_port: "auto"` (plus per-channel NVR RTSP overrides) in `POST /api/v1/cameras` and `POST /api/v1/nvr/bulk`.
3. Provide typed frontend ONVIF API hooks/MSW mocks and upgrade `AddCameraDialog.tsx`, `AddNvrDialog.tsx`, and `Cameras.tsx` (1-click `"Enable ONVIF"`) with **TNS Surveillance** UX consistency, Vitest/Pytest/Ruff/ESLint/TypeScript/Vite build verification, and synced `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.

---

## Must-Haves

### Truths
| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | ONVIF component attaches safely to both already-registered cameras (on hot-reload) and newly registered cameras without crashing if an individual camera is unreachable or rejects ONVIF credentials. | ✓ VERIFIED | Inspected `viseron/tns/components/onvif/__init__.py`: `CAMERA_SCHEMA` defaults `port=80` and `username=""`/`password=""` via `Maybe(str)` (zero lambdas); `ONVIF.initialize()` subscribes to `EVENT_DOMAIN_REGISTERED` and iterates `self._vis.domain_registry.get_all_instances(CAMERA_DOMAIN)` catching `DomainNotRegisteredError`; `_setup_camera()` deduplicates via `_camera_lock`/`_pending_cameras` and isolates `ONVIFClient`/`_initialize_camera_services()` failures; `ONVIF.unload()` unsubscribes `_event_listeners` and clears all service/client maps. Verified with `pytest tests/components/onvif/test_init.py` (`3/3` passed) and `tests/components/webserver/api/v1/test_components.py` (`7/7` passed). |
| 2 | WS-Discovery (`ONVIFDiscovery`), ONVIF auto-port probing across `[80, 8000, 8080, 8899]`, and Media `GetProfiles` + `GetStreamUri` RTSP extraction (single-camera Main/Substream plus multi-channel NVR grouping by `VideoSourceConfiguration.SourceToken`) work cleanly and classify auth vs connection failures. | ✓ VERIFIED | Inspected `viseron/tns/helpers/onvif_discovery.py` (`DEFAULT_ONVIF_PORTS = (80, 8000, 8080, 8899)`, `parse_onvif_port`, concurrent `resolve_onvif_port` using `CacheMode.MEM` with offline `80` fallback, `discover_onvif_devices` URL-decoding scopes and deduplicating `(host, port)`, `probe_onvif_profiles` with Media v1 + verified Media2 fallback, automatic `http_digest=True` retry, `OnvifAuthError` vs `OnvifConnectionError`, `redact_rtsp_credentials`, `_build_channel_groups`). Confirmed `onvif-python` signatures in `.venv` (`CacheMode.MEM`, `ONVIFDiscovery`, `media2.py`). Verified with `pytest tests/helpers/test_onvif_discovery.py` (`10/10` passed). |
| 3 | `config.yaml` ONVIF camera upsert and existing-camera auto-enablement preserve YAML comments and `!secret` tags using `ruamel.yaml` round-trip mode. | ✓ VERIFIED | Inspected `viseron/tns/helpers/onvif_discovery.py` (`YAML(typ="rt")`, `preserve_quotes = True`, `_clone_yaml_value` cloning `TaggedScalar` without YAML `&id`/`*id` anchors, `_atomic_write_yaml` via `os.replace`, `enable_onvif_for_existing_cameras` across all camera components, probing with `""` when credentials are `!secret` tags, credential-free return summary). Verified with `test_enable_onvif_for_existing_cameras_preserves_secrets_and_comments`, `test_enable_onvif_backfills_missing_port_on_existing_dict`, and `test_enable_all_preserves_secrets_and_reloads_only_when_added`. |
| 4 | Admin API provides `POST /api/v1/onvif/discover`, `POST /api/v1/onvif/profiles`, and `POST /api/v1/onvif/enable-all` with strict RBAC (`401` unauthenticated, `403` non-admin). | ✓ VERIFIED | Inspected `viseron/tns/components/webserver/api/v1/onvif.py` (`OnvifAPIHandler.routes` requiring `[Role.ADMIN]`, `run_in_executor`, `OnvifAuthError -> 401`, `OnvifConnectionError/OnvifDiscoveryError -> 502`, bad port/payload -> `400`, selective `reload_config`), `v1/__init__.py` (`"onvif"` in `API_V1_ENDPOINTS`), and `api/__init__.py` (`APIRouter`). Verified with `pytest tests/components/webserver/api/v1/test_onvif_api.py` (`4/4` test methods passed against real Tornado `TestAppBaseAuth`). |
| 5 | `POST /api/v1/cameras` enables ONVIF by default (`enable_onvif: true`, `onvif_port: 'auto'`) and writes resolved `onvif.cameras.<id>` config cleanly alongside `ffmpeg`/`go2rtc`/detectors. | ✓ VERIFIED | Inspected `viseron/tns/components/webserver/api/v1/cameras.py` (`ADD_CAMERA_SCHEMA` defaults, `_add_camera_to_config` executed in `run_in_executor`, `parse_onvif_port`, `resolve_onvif_port`, `apply_onvif_camera_entries`, `onvif_enabled`/`onvif_port` response fields). Verified with `pytest tests/components/webserver/api/v1/test_cameras_add.py` (`4/4` passed) and sibling camera tests (`test_cameras.py`, `test_cameras_credentials.py`, `test_cameras_retry.py`, `test_remove_cameras.py`, `test_camera_sources.py`, `test_recording_api.py`). |
| 6 | `POST /api/v1/nvr/bulk` enables ONVIF by default (`enable_onvif: true`, `onvif_port: 'auto'`), supports optional per-channel RTSP `path`/`substream_path` overrides from ONVIF profiles, and persists resolved `onvif.cameras.<id>` for every NVR channel. | ✓ VERIFIED | Inspected `viseron/tns/components/webserver/api/v1/nvr.py` (`BULK_NVR_CHANNEL_SCHEMA` `path`/`substream_path`, `BULK_NVR_SCHEMA` defaults, `_add_nvr_channels_to_config` in `run_in_executor`, single `resolve_onvif_port` per host, `apply_onvif_camera_entries` for added channels, `use_substream=False` preservation). Verified with `pytest tests/components/webserver/api/v1/test_nvr_api.py` (`5/5` passed). |
| 7 | Frontend API client provides typed TanStack Query mutations for `POST /api/v1/onvif/discover`, `POST /api/v1/onvif/profiles`, and `POST /api/v1/onvif/enable-all`, and `cameras.ts` / `nvr.ts` payloads accept `enable_onvif`, `onvif_port`, and per-channel `path`/`substream_path` fields. | ✓ VERIFIED | Inspected `viseron/frontend/src/lib/api/onvif.ts` (`useDiscoverOnvif`, `useFetchOnvifProfiles`, `useEnableOnvifAll`, error helpers, cache invalidation), `viseron/frontend/src/lib/api/cameras.ts`, and `viseron/frontend/src/lib/api/nvr.ts`. Verified via `npx tsc --noEmit` (exit `0`) and `npm run lint:eslint` (exit `0`). |
| 8 | MSW test handlers mock `/api/v1/onvif/discover`, `/api/v1/onvif/profiles`, and `/api/v1/onvif/enable-all` consistently with backend schemas. | ✓ VERIFIED | Inspected `viseron/frontend/tests/mocks/handlers.ts` (lines 1277–1414) matching `OnvifDiscoverResponse`, `OnvifProfilesResponse`, and `OnvifEnableAllResponse` contracts. Verified in full Vitest execution (`49/49` files, `294/294` tests passed). |
| 9 | `AddCameraDialog` includes `'Scan LAN (ONVIF)'` WS-Discovery device picker, ONVIF Port selector (`'Auto'` `[80, 8000, 8080, 8899]` vs `'Manual'`), `'Fetch ONVIF Profiles'` (`'Stream through ONVIF'`) button populating main + substream RTSP paths & resolving port, and an `'Enable ONVIF (PTZ / Imaging / Device)'` switch defaulted to ON. | ✓ VERIFIED | Inspected `viseron/frontend/src/components/camera/AddCameraDialog.tsx` (`enableOnvif = true`, `onvifPortMode = "auto"`, `handleScanLan`, clickable chips, `handleFetchOnvifProfiles` auto-fill + profile selectors, 401 vs connection error alerts, `resetForm` cleanup, payload submission). Verified via `tests/pages/AddCamera.test.tsx` in Vitest (`294/294` passed). |
| 10 | `AddNvrDialog` provides `'Scan LAN (ONVIF)'`, ONVIF Port (`'Auto'` `[80, 8000, 8080, 8899]` vs `'Manual'`), `'Fetch ONVIF Profiles'` (`'Stream through ONVIF'`) populating per-channel main/substream RTSP paths when supported, and an `'Enable ONVIF'` switch defaulted to ON. | ✓ VERIFIED | Inspected `viseron/frontend/src/components/camera/AddNvrDialog.tsx` (`enableOnvif = true`, `onvifPortMode = "auto"`, `handleScanLan`, `handleFetchOnvifProfiles` populating `channelOnvifPaths` + badges + range + `useSubstream`, bulk submission attaching per-channel `path`/`substream_path`, `resetForm`). Verified via `tests/pages/AddNvrDialog.test.tsx` in Vitest (`294/294` passed). |
| 11 | `Cameras` page Admin toolbar includes a 1-click `'Enable ONVIF'` action invoking `POST /api/v1/onvif/enable-all` and reporting how many existing `config.yaml` cameras were enabled. | ✓ VERIFIED | Inspected `viseron/frontend/src/pages/Cameras.tsx` (`enable-onvif-all-button`, `useEnableOnvifAll`, `enable-onvif-feedback` MUI `Alert` summarizing added/skipped/failed cameras, gated by `canManageCameras`). Verified via `tests/pages/AddCamera.test.tsx` (`POST /api/v1/onvif/enable-all` and non-admin hiding tests passed). |
| 12 | Full backend (Ruff + Pytest) and frontend (ESLint + `tsc` + Vitest + production build) verification passes, and `POST_PHASE_5_CHANGES.md`, `LINUX_GUIDE.md`, and `WINDOWS_GUIDE.md` are synced per repository rules. | ✓ VERIFIED | Executed all checks independently (commands & outputs below): `ruff check tns tests` (`All checks passed!`), `146` targeted backend tests passed across Phase 5.7 + component + camera/NVR + reload suites, `npm run lint:eslint` (exit `0`), `npx tsc --noEmit` (exit `0`), `npm run test -- --run` (`49` files / `294` tests passed), `npm run build` (`9721` modules built in `6.54s`, single `react-vendor` chunk), and verified `.gsd/POST_PHASE_5_CHANGES.md` Item 32 (all commit SHAs confirmed in `git log`), `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md` contain synced Phase 5.7 and UDP `3702` / `/api/v1/onvif/*` documentation. |

---

### Artifacts
| Path | Exists | Substantive | Wired |
|------|--------|-------------|-------|
| `viseron/tns/components/onvif/__init__.py` | ✓ | ✓ | ✓ |
| `viseron/tns/helpers/onvif_discovery.py` | ✓ | ✓ | ✓ |
| `viseron/tests/helpers/test_onvif_discovery.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/onvif/test_init.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/onvif.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/__init__.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/cameras.py` | ✓ | ✓ | ✓ |
| `viseron/tns/components/webserver/api/v1/nvr.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/webserver/api/v1/test_onvif_api.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/webserver/api/v1/test_cameras_add.py` | ✓ | ✓ | ✓ |
| `viseron/tests/components/webserver/api/v1/test_nvr_api.py` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/onvif.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/cameras.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/lib/api/nvr.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/mocks/handlers.ts` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddCameraDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/AddNvrDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/pages/Cameras.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/src/components/camera/EditCredentialsDialog.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/AddCamera.test.tsx` | ✓ | ✓ | ✓ |
| `viseron/frontend/tests/pages/AddNvrDialog.test.tsx` | ✓ | ✓ | ✓ |
| `.gsd/POST_PHASE_5_CHANGES.md` | ✓ | ✓ | ✓ |
| `.gsd/LINUX_GUIDE.md` | ✓ | ✓ | ✓ |
| `.gsd/WINDOWS_GUIDE.md` | ✓ | ✓ | ✓ |

---

### Key Links
| From | To | Via | Status |
|------|----|-----|--------|
| `viseron/tns/components/onvif/__init__.py` | `viseron/tns/domain_registry.py` | `get_all_instances(CAMERA_DOMAIN)` during `ONVIF.initialize()` | ✓ WIRED |
| `viseron/tns/helpers/onvif_discovery.py` | `onvif.ONVIFDiscovery / onvif.ONVIFClient` | WS-Discovery + `CacheMode.MEM` Media `GetProfiles`/`GetStreamUri` | ✓ WIRED |
| `viseron/tns/components/webserver/api/v1/onvif.py` | `viseron/tns/helpers/onvif_discovery.py` | `discover_onvif_devices`, `probe_onvif_profiles`, `enable_onvif_for_existing_cameras` via `run_in_executor` | ✓ WIRED |
| `viseron/tns/components/webserver/api/v1/cameras.py` | `viseron/tns/helpers/onvif_discovery.py` | `parse_onvif_port`, `resolve_onvif_port`, `apply_onvif_camera_entries` inside `_add_camera_to_config` | ✓ WIRED |
| `viseron/tns/components/webserver/api/v1/nvr.py` | `viseron/tns/helpers/onvif_discovery.py` | `parse_onvif_port`, `resolve_onvif_port`, `apply_onvif_camera_entries` inside `_add_nvr_channels_to_config` | ✓ WIRED |
| `viseron/frontend/src/components/camera/AddCameraDialog.tsx` | `viseron/frontend/src/lib/api/onvif.ts` & `cameras.ts` | `useDiscoverOnvif`, `useFetchOnvifProfiles`, `useAddCamera` submitting `enable_onvif` & `onvif_port` | ✓ WIRED |
| `viseron/frontend/src/components/camera/AddNvrDialog.tsx` & `Cameras.tsx` | `viseron/frontend/src/lib/api/onvif.ts` & `nvr.ts` | `useDiscoverOnvif`, `useFetchOnvifProfiles`, `useAddNvrBulk` (`enable_onvif`, `onvif_port`, per-channel paths), `useEnableOnvifAll` | ✓ WIRED |

---

## Empirical Command Outputs

Note: Git worktree HEAD and `C:/Users/ACER/Desktop/tns` HEAD are both clean on commit `cee8d325bad050f184b136680d77d45dfd1f4c13`. Python commands ran inside the worktree using `C:/Users/ACER/Desktop/tns/.venv/Scripts/` (`tns.__file__` verified inside worktree); frontend npm commands ran in `C:/Users/ACER/Desktop/tns/viseron/frontend` (which holds gitignored `node_modules/` and `dist/`) at the identical clean commit.

1. **Backend Ruff:**
   - Command: `Push-Location viseron; C:/Users/ACER/Desktop/tns/.venv/Scripts/ruff.exe check tns tests; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0` — `All checks passed!`
2. **Backend Pytest (Phase 5.7 + Component Schema + Recording + Protocols):**
   - Command: `Push-Location viseron; C:/Users/ACER/Desktop/tns/.venv/Scripts/pytest.exe tests/helpers/test_onvif_discovery.py tests/components/onvif/test_init.py tests/components/webserver/api/v1/test_onvif_api.py tests/components/webserver/api/v1/test_cameras_add.py tests/components/webserver/api/v1/test_nvr_api.py tests/components/webserver/api/v1/test_components.py tests/components/webserver/api/v1/test_recording_api.py tests/components/test_protocols_notifications_native.py -v; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0` — `51 passed, 93 warnings in 20.59s`
3. **Backend Pytest (Camera/NVR Sibling, Reload & Supervisor Suites):**
   - Command: `Push-Location viseron; C:/Users/ACER/Desktop/tns/.venv/Scripts/pytest.exe tests/components/webserver/api/v1/test_cameras.py tests/components/webserver/api/v1/test_cameras_credentials.py tests/components/webserver/api/v1/test_cameras_retry.py tests/components/webserver/api/v1/test_remove_cameras.py tests/helpers/test_camera_sources.py tests/test_reload.py tests/test_reload_nondisruptive.py tests/test_main_supervisor.py -v; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0` — `95 passed, 40 warnings in 21.02s`
4. **Frontend ESLint:**
   - Command: `Push-Location "C:/Users/ACER/Desktop/tns/viseron/frontend"; npm run lint:eslint; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0` (0 errors, 0 warnings across `src/**/**.{js,jsx,ts,tsx,json}`)
5. **Frontend TypeScript:**
   - Command: `Push-Location "C:/Users/ACER/Desktop/tns/viseron/frontend"; npx tsc --noEmit; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0`
6. **Frontend Full Vitest Suite:**
   - Command: `Push-Location "C:/Users/ACER/Desktop/tns/viseron/frontend"; npm run test -- --run; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0` — `Test Files 49 passed (49)`, `Tests 294 passed (294)` in `73.30s`
7. **Frontend Vite Production Build (`dist/`):**
   - Command: `Push-Location "C:/Users/ACER/Desktop/tns/viseron/frontend"; npm run build; $rc = $LASTEXITCODE; Pop-Location; exit $rc`
   - Result: Exit `0` — `tsc && vite build`, `✓ 9721 modules transformed.`, `✓ built in 6.54s`, single `dist/assets/react-vendor-z_fWWKdk.js` (`218.75 kB`)
8. **Doc Sync Verification:**
   - Command: Python check across `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md` for `5.7`, `/api/v1/onvif`, `3702`, and `8899`.
   - Result: Exit `0` — All 3 files return `(True, True, True, True)`.

---

## Anti-Patterns Found
- None. Scanned all modified Phase 5.7 backend and frontend files for `TODO|FIXME|XXX|HACK`, stubs, `pathlib` usage in modified Python modules, Voluptuous `lambda` validators, and `Viseron` user-facing copy — zero violations found.

---

## Human Verification Recommended (Hardware / Live LAN)
All automated tests, contracts, builds, and documentation checks passed. When testing on a physical LAN with live camera/NVR hardware, optionally verify:
1. **LAN WS-Discovery (UDP `3702`):** Open `http://localhost:8888`, click **+ Add Camera** or **+ Add NVR / DVR** -> **Scan LAN (ONVIF)** on a Private Windows network (allowing Windows Defender Firewall UDP `3702` prompt) and confirm physical ONVIF devices appear as selectable chips.
2. **Stream-through-ONVIF & Auto-Port (`[80, 8000, 8080, 8899]`):** Click **Fetch ONVIF Profiles** on a camera or NVR using port `80` or `8899` (including Digest-auth devices) and confirm RTSP paths, `Resolved ONVIF port`, and PTZ/Device/Imaging entities attach cleanly after saving.
3. **1-Click Enable ONVIF:** Click **Enable ONVIF** on the Cameras toolbar with pre-existing `config.yaml` cameras lacking `onvif:` and verify the Alert summary + `config.yaml` preservation.

---

## Verdict
**PASS (`12/12` must-haves verified).** Phase 5.7 goals are completely implemented, wired end-to-end, empirically verified across backend and frontend checks, and documented in `.gsd/POST_PHASE_5_CHANGES.md`, `.gsd/LINUX_GUIDE.md`, and `.gsd/WINDOWS_GUIDE.md`.
