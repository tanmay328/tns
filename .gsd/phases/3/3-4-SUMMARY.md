---
phase: 3
plan: 4
completed_at: 2026-12-03T17:10:53+05:30
---

# Summary: Protocols (`onvif`, `mqtt`) & Notifications (`telegram`, `gotify`) Native Parity

## Results
- 3/3 tasks completed across `viseron/` (`cbcd35c8`, `834050b6`, `2a6e5e31`)
- All Task 1–3 verification commands, Ruff lint/format checks (9/9 files, plus full `onvif`/`mqtt`/`telegram`/`gotify` package check), and `test_protocols_notifications_native.py` (`7 passed`) passed on Windows (`Python 3.12.1`)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Guard optional `onvif`, `zeep`, and `paho.mqtt` imports in `onvif` and `mqtt` | `cbcd35c8` | ✅ |
| 2 | Fix Telegram optional imports, CWD thumbnail leak & FD leak, and Gotify `public_images` path | `834050b6` | ✅ |
| 3 | Add unit tests for protocols and notifications native parity | `2a6e5e31` | ✅ |

## Deviations Applied
- **[Rule 1 - Bug]** Defined a fallback `class ONVIFOperationException(Exception)` (instead of `()`) when `onvif` is unavailable in `viseron/tns/components/onvif/utils.py`, because an empty tuple inside `except (ONVIFOperationException, TypeError, ValueError, RuntimeError)` triggers `TypeError: catching classes that do not inherit from BaseException is not allowed` whenever an exception enters the `except` clause.
- **[Rule 1 - Bug]** Exposed `Bot = None` and `Application = None` in the `else:` branch of `if TYPE_CHECKING:` in `viseron/tns/components/telegram/__init__.py` and checked them in `_import_telegram()`, keeping `python-telegram-bot` lazy-imported while preserving compatibility with existing `unittest.mock.patch("tns.components.telegram.Bot")` / `Application` tests in `tests/components/telegram/test_notifier.py`.
- **[Rule 3 - Blocking]** Added `# ruff: noqa: S101` to `viseron/tests/components/test_protocols_notifications_native.py` so `ruff check --config viseron/pyproject.toml viseron/tests/...` invoked from the workspace root matches `test_ai_optional_imports.py` without failing on `assert` statements.

## Files Changed
- `viseron/tns/components/onvif/__init__.py` — Moved `ONVIFClient`, `.device`, `.imaging`, `.media`, `.ptz`, and `.utils` imports into `if TYPE_CHECKING:`, added runtime `ComponentNotReady` guard for `onvif-python` in `ONVIF.__init__()`, and lazy-imported runtime helpers in `_camera_registered()` and `_initialize_camera_services()` (Task 1, `cbcd35c8`).
- `viseron/tns/components/onvif/utils.py` — Guarded top-level `zeep.helpers` and `ONVIFOperationException` imports with `ImportError` fallbacks and lazy-imported `zeep.helpers` inside `to_dict()` if needed (Task 1, `cbcd35c8`).
- `viseron/tns/components/mqtt/helpers.py` — Added `from __future__ import annotations` and moved `paho.mqtt.client.MQTTMessage` into `if TYPE_CHECKING:` (Task 1, `cbcd35c8`).
- `viseron/tns/components/mqtt/__init__.py` — Moved `paho.mqtt.client` and `paho.mqtt.enums.MQTTErrorCode` into `if TYPE_CHECKING:`, added `ComponentNotReady` guard in `MQTT.__init__()`, and lazy-imported `MQTTErrorCode` in `on_disconnect()` (Task 1, `cbcd35c8`).
- `viseron/tns/components/telegram/utils.py` — Added `from __future__ import annotations` and moved `telegram.Update` and `telegram.ext.CallbackContext` into `if TYPE_CHECKING:` (Task 2, `834050b6`).
- `viseron/tns/components/telegram/__init__.py` — Lazy-imported `telegram.*` and `TelegramPTZ` via `_import_telegram()` / `setup()` raising `ComponentNotReady`; updated `rescale_image_cv2()` to check `img is None`, ensure `TEMP_DIR`, and write unique `telegram_thumb_<uuid>.jpg` files; wrapped `send_video` thumbnail usage in `ExitStack` + `try/finally` `os.remove(thumb)`; and switched `send_photo` to `with open(..., "rb") as photo_file:` (Task 2, `834050b6`).
- `viseron/tns/components/webserver/const.py` — Changed `PUBLIC_IMAGES_PATH` from `f"{CONFIG_DIR}/public_images"` to `os.path.join(CONFIG_DIR, "public_images")` (Task 2, `834050b6`).
- `viseron/tns/components/gotify/__init__.py` — Added `os.makedirs(PUBLIC_IMAGES_PATH, exist_ok=True)` before `cv2.imwrite` in `_send_gotify_message_with_public_url()` (Task 2, `834050b6`).
- `viseron/tests/components/test_protocols_notifications_native.py` — Added 7 unit tests covering blocked optional imports, `ComponentNotReady` on missing deps, `TEMP_DIR` thumbnail output and cleanup, closed `send_photo` handles on Windows, and `PUBLIC_IMAGES_PATH` normalization + Gotify directory creation (Task 3, `2a6e5e31`).

## Verification
- Task 1 import check (`onvif`, `zeep`, `paho` blocked in `sys.modules` -> import `tns.components.onvif`, `tns.components.onvif.utils`, `tns.components.mqtt`): ✅ `OK`
- Task 2 import & path check (`telegram.*` blocked in `sys.modules` -> import `tns.components.telegram` + `PUBLIC_IMAGES_PATH` check): ✅ `OK C:\Users\ACER\AppData\Local\TNS\config\public_images`
- Combined blocked-import check across `onvif`, `onvif.utils`, `mqtt`, `mqtt.helpers`, `telegram`, `telegram.utils`, `gotify`, `webserver.const`, `webserver.api.v1.tune`: ✅ `ALL_IMPORT_OK`
- `pytest viseron/tests/components/test_protocols_notifications_native.py -v`: ✅ `7 passed in 2.55s`
- `pytest viseron/tests/components/mqtt viseron/tests/components/go2rtc -v` (post-Task 1): ✅ `48 passed in 3.52s`
- `pytest viseron/tests/components/telegram viseron/tests/components/gotify -v` (post-Task 2): ✅ `87 passed in 23.89s`
- Regression suite (`test_protocols_notifications_native.py`, `telegram`, `gotify`, `discord`, `webhook`, `mqtt`, `go2rtc`, `webserver/test_config.py`, `webserver/test_init.py`, `webserver/test_frontend_handler.py`, `webserver/test_live_proxy.py`): ✅ `290 passed`, ❌ `2 failed` (pre-existing `storage.recorder: The /segments folder does not exist` in `webserver/test_init.py`; see Deferred)
- `ruff check --config viseron/pyproject.toml` on all 9 modified/added files (and full `onvif`, `mqtt`, `telegram`, `gotify` packages): ✅ `All checks passed!`
- `ruff format --check --config viseron/pyproject.toml` on all 9 modified/added files: ✅ `9 files already formatted`

## Deferred
- Pre-existing Windows storage tier validation failure observed in `viseron/tests/components/webserver/test_init.py` (`TestRateLimitDefaults::test_rate_limiters`, `TestRateLimitConfig::test_rate_limiters`) and baseline `viseron/tests/components/webserver/api/v1/test_tune.py` (`24 failed` in `setup_tns` -> `storage.recorder: The /segments folder does not exist. Please mount it to the container.`). Out of scope for Plan 3.4 (addressed by storage tier path adaptation in Plan 3.5).
- Direct imports of `tns.components.onvif.{device,imaging,media,ptz}` or `tns.components.telegram.ptz_control` still import `onvif` / `telegram` at top level when loaded standalone; these submodules are lazy-imported by `onvif/__init__.py` and `telegram/__init__.py` and were outside Plan 3.4's `files_modified`.
