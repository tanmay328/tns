# Debug Session: SAFE-MODE-UNRESOLVED-SECRET

## Symptom
TNS Surveillance boots into Safe Mode (`"TNS Surveillance is running in safe mode. Cameras are not loaded and no recordings are made. Please check the logs for more information."`) and displays `"No cameras configured"` on `http://localhost:8888/#/`.

**When:** Immediately after enabling the `onvif` component via the Components UI (`/components`) and reloading/restarting TNS (including after adding NVR channels via `+ Add NVR / DVR`).
**Expected:** TNS loads `config.yaml` cleanly, exits safe mode, and loads all configured cameras (`camera_1`, `tns_2`, `tns_3`, `building_ch1`–`building_ch16`).
**Actual:** `load_config()` raises `ValueError: !secret found in config.yaml, but no secrets.yaml exists. Make sure it exists under C:\Users\ACER\AppData\Local\TNS\config\secrets.yaml` and activates safe mode.

## Evidence
1. `C:\Users\ACER\AppData\Local\TNS\config\tns.log` and `tns.log.1`:
   - `2026-12-08 17:52:54.895 [ERROR] [tns.core] - Failed to load config.yaml, activating safe mode: !secret found in config.yaml, but no secrets.yaml exists.`
   - Secondary startup race during safe mode in `tns.log`: `KeyError: 'storage'` in `TNSRequestHandler.initialize()` (`request_handler.py:47`) because `activate_safe_mode()` iterated `DEFAULT_COMPONENTS` (an unordered `set`), starting `webserver` (`17:52:54.932`) before `storage` (`17:52:54.969`).
2. `C:\Users\ACER\AppData\Local\TNS\config\config.yaml` lines 424–429:
   ```yaml
   onvif:
     cameras:
       camera_1:
         port: 80
         username: !secret onvif_user
         password: !secret onvif_pass
   ```
   while `ffmpeg.camera.camera_1` uses plain string `username`/`password` and no `secrets.yaml` exists.
3. `viseron/tns/components/registry.py` lines 98, 169, 272, 358–359, 387–388, 415:
   - Six starter `yaml_template` snippets (`compreface`, `discord`, `gotify`, `mqtt`, `onvif`, `telegram`) embedded `!secret ...` tags.
4. `viseron/tns/components/webserver/api/v1/components.py` lines 108–122 & 375–386:
   - `_resolve_for_validation()` fell back to returning literal `"!secret <key>"` strings when `secrets.yaml` was missing or the key was undefined, allowing Voluptuous schema validation to pass and `_persist_component_config()` to write unresolved `!secret` tags to `config.yaml`, which unconditionally crashed `load_config()` on reload/restart.

## Hypotheses

| # | Hypothesis | Likelihood | Status |
|---|------------|------------|--------|
| 1 | Enabling `onvif` from Components UI persisted `registry.py`'s `!secret onvif_user`/`!secret onvif_pass` template because `ComponentsAPIHandler.update_component()` did not reject unresolved `!secret` references when `secrets.yaml` is absent, causing `load_config()` to activate Safe Mode. | 95% | CONFIRMED |
| 2 | `activate_safe_mode()` iterated unordered `DEFAULT_COMPONENTS` set, sometimes starting `webserver` before `storage` and triggering `KeyError: 'storage'` on incoming WebSocket reconnects. | 5% | CONFIRMED |

## Attempts

### Attempt 1
**Testing:** H1 & H2 — Reject unresolved `!secret` references in `ComponentsAPIHandler.update_component()`, remove `!secret` placeholders from starter templates in `registry.py`, initialize `storage` before `webserver` in `activate_safe_mode()`, and repair local `config.yaml`.
**Action:**
- Added `_find_unresolved_secrets()` and `None`-returning `_load_secrets_near_config()` in `viseron/tns/components/webserver/api/v1/components.py` so unresolved `!secret` tags return HTTP `400` before touching `config.yaml`.
- Replaced `!secret ...` placeholders in `viseron/tns/components/registry.py` starter `yaml_template` snippets (`compreface`, `discord`, `gotify`, `mqtt`, `onvif`, `telegram`) with safe literal placeholders.
- Ordered `storage` before `webserver` in `activate_safe_mode()` (`viseron/tns/components/__init__.py`).
- Repaired `onvif.cameras.camera_1` in `C:\Users\ACER\AppData\Local\TNS\config\config.yaml` with `camera_1`'s credentials from `ffmpeg.camera.camera_1`.
- Added regression test `test_update_component_rejects_unresolved_secrets` in `viseron/tests/components/webserver/api/v1/test_components.py`.
**Result:** `load_config()` succeeds (`6` components, `19` ffmpeg cameras, `17` onvif cameras), `ruff check tns tests` passes (`All checks passed!`), and `105/105` targeted backend tests pass (`test_components.py` + ONVIF + Camera + NVR + Reload suites).
**Conclusion:** CONFIRMED

## Resolution

**Root Cause:** Enabling `onvif` (or any of the 6 components with `!secret` starter templates) via the Components UI wrote unresolved `!secret` tags to `config.yaml` because `ComponentsAPIHandler.update_component()` validated unresolved `!secret` tags as plain strings instead of rejecting them when `secrets.yaml` (or the secret key) was absent. On the next reload/restart, `load_config()` raised `ValueError` and booted TNS into Safe Mode. Additionally, `activate_safe_mode()` iterated `DEFAULT_COMPONENTS` as an unordered `set`, occasionally starting `webserver` before `storage` (`KeyError: 'storage'`).
**Fix:**
1. `viseron/tns/components/webserver/api/v1/components.py`: Reject unresolved `!secret` tags with HTTP `400` and actionable error text before persisting to `config.yaml`.
2. `viseron/tns/components/registry.py`: Remove `!secret` tags from all 6 component starter `yaml_template` defaults (`compreface`, `discord`, `gotify`, `mqtt`, `onvif`, `telegram`).
3. `viseron/tns/components/__init__.py`: Initialize `storage` before `webserver` deterministically in `activate_safe_mode()`.
4. `C:\Users\ACER\AppData\Local\TNS\config\config.yaml`: Replaced `!secret onvif_user`/`!secret onvif_pass` on `onvif.cameras.camera_1` with `ffmpeg.camera.camera_1` credentials.
**Verified:** `tns.config.load_config()` loads the local `config.yaml` cleanly (`19` cameras); `ruff check tns tests` passes; `105/105` pytest tests (including new `test_update_component_rejects_unresolved_secrets`) pass.
**Regression Check:** `test_components.py` (`10/10`), `test_onvif_api.py`, `test_onvif_discovery.py`, `test_init.py`, `test_cameras_add.py`, `test_nvr_api.py`, `test_reload.py`, `test_reload_nondisruptive.py` all pass.
