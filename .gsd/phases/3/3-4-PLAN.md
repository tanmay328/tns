---
phase: 3
plan: 4
wave: 1
depends_on: []
files_modified:
  - viseron/tns/components/onvif/__init__.py
  - viseron/tns/components/onvif/utils.py
  - viseron/tns/components/mqtt/__init__.py
  - viseron/tns/components/mqtt/helpers.py
  - viseron/tns/components/telegram/__init__.py
  - viseron/tns/components/telegram/utils.py
  - viseron/tns/components/webserver/const.py
  - viseron/tns/components/gotify/__init__.py
  - viseron/tests/components/test_protocols_notifications_native.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "Importing onvif, mqtt, and telegram succeeds and exposes CONFIG_SCHEMA even when onvif-python, zeep, paho-mqtt, or python-telegram-bot are not installed"
    - "telegram writes rescaled thumbnails into TEMP_DIR with unique filenames + cleanup rather than CWD, and closes thumbnail file handles properly on Windows"
    - "PUBLIC_IMAGES_PATH uses os.path.join and gotify ensures the directory exists before writing public images"
  artifacts:
    - "viseron/tns/components/onvif/__init__.py, mqtt/__init__.py, and telegram/__init__.py lazy-import optional protocol/bot libraries and raise ComponentNotReady when missing"
    - "viseron/tns/components/telegram/__init__.py rescale_image_cv2 writes inside TEMP_DIR and _send_notifications uses a context manager for open()"
    - "viseron/tests/components/test_protocols_notifications_native.py exists and passes"
  key_links:
    - "webserver/api/v1/tune.py imports tns.components.onvif.const and tns.components.telegram.const cleanly without optional deps"
    - "gotify/_send_gotify_message_with_public_url creates PUBLIC_IMAGES_PATH before cv2.imwrite"
---

# Plan 3.4: Protocols (`onvif`, `mqtt`) & Notifications (`telegram`, `gotify`) Native Parity

## Objective
Guard top-level optional package imports in `onvif`, `mqtt`, and `telegram` so their modules and `CONFIG_SCHEMA` import cleanly on any environment, fix Telegram's working-directory thumbnail write and Windows file descriptor leak, and normalize `PUBLIC_IMAGES_PATH` for Gotify/Webserver on Windows and Ubuntu.

Purpose: Ensure protocol and notification components behave reliably across native Windows services and Ubuntu daemons, and allow `/api/v1/components` and `/api/v1/tune` to inspect `onvif`, `mqtt`, and `telegram` without optional packages installed.
Output: Guarded `onvif`, `mqtt`, `telegram`, `gotify`, and `webserver/const.py`, plus `viseron/tests/components/test_protocols_notifications_native.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/phases/3/RESEARCH.md
- viseron/tns/components/onvif/__init__.py
- viseron/tns/components/onvif/utils.py
- viseron/tns/components/mqtt/__init__.py
- viseron/tns/components/mqtt/helpers.py
- viseron/tns/components/telegram/__init__.py
- viseron/tns/components/telegram/utils.py
- viseron/tns/components/webserver/const.py
- viseron/tns/components/gotify/__init__.py

## Tasks

<task type="auto">
  <name>Guard optional onvif, zeep, and paho.mqtt imports in onvif and mqtt</name>
  <files>
    viseron/tns/components/onvif/__init__.py
    viseron/tns/components/onvif/utils.py
    viseron/tns/components/mqtt/__init__.py
    viseron/tns/components/mqtt/helpers.py
  </files>
  <action>
    Make `onvif` and `mqtt` cleanly importable when `onvif-python`/`zeep` or `paho-mqtt` are absent:

    Steps:
    1. In `viseron/tns/components/onvif/__init__.py`:
       - Move `from onvif import ONVIFClient` (line 11) and `from .device import Device`, `from .imaging import Imaging`, `from .media import Media`, `from .ptz import PTZ`, `from .utils import extract_rtsp_from_go2rtc` (lines 187-191) into `if TYPE_CHECKING:` (keeping `from __future__ import annotations`).
       - Inside `setup()` / `ONVIF.__init__`: verify `from onvif import ONVIFClient` succeeds (raising `ComponentNotReady(f"Optional dependency 'onvif-python' missing: {err}") from err` if `ImportError`).
       - Inside `ONVIF._camera_registered()` and `_initialize_camera_services()`: lazy-import `ONVIFClient`, `extract_rtsp_from_go2rtc`, `Device`, `Media`, `Imaging`, `PTZ` cleanly.
    2. In `viseron/tns/components/onvif/utils.py`:
       - Guard `import zeep.helpers` and `from onvif import ONVIFOperationException` with `try ... except ImportError:` (`zeep = None`, `ONVIFOperationException = ()`), or lazy-import inside `to_dict()` and `operation()` wrapper so `tns.components.onvif.utils` imports without error even if called or imported directly without `zeep`/`onvif`.
    3. In `viseron/tns/components/mqtt/helpers.py`:
       - Add `from __future__ import annotations` and move `from paho.mqtt.client import MQTTMessage` into `if TYPE_CHECKING:`.
    4. In `viseron/tns/components/mqtt/__init__.py`:
       - Move `import paho.mqtt.client as mqtt` (line 10) and `from paho.mqtt.enums import MQTTErrorCode` (line 12) into `if TYPE_CHECKING:`.
       - Inside `MQTT.__init__()` / `setup()` (and `on_disconnect()`): lazy-import `paho.mqtt.client` and `paho.mqtt.enums.MQTTErrorCode`, raising `ComponentNotReady(f"Optional dependency 'paho-mqtt' missing: {err}") from err` in `setup()` / `MQTT.__init__()` if absent.

    AVOID: Deferring `CONFIG_SCHEMA` or breaking `from tns.components.onvif.utils import ...` imports used by `go2rtc` tests (`tests/components/go2rtc/test_init.py`).
    USE: `from __future__ import annotations` + `if TYPE_CHECKING:` + lazy runtime imports raising `ComponentNotReady`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); sys.modules['onvif'] = None; sys.modules['zeep'] = None; sys.modules['paho'] = None; import tns.components.onvif as onvif_comp; import tns.components.onvif.utils; import tns.components.mqtt as mqtt_comp; assert onvif_comp.CONFIG_SCHEMA and mqtt_comp.CONFIG_SCHEMA; print('OK')"
  </verify>
  <done>
    `onvif`, `onvif.utils`, and `mqtt` import cleanly and expose `CONFIG_SCHEMA` when `onvif`, `zeep`, and `paho` are absent, and `setup()` raises `ComponentNotReady` with a diagnostic message.
  </done>
</task>

<task type="auto">
  <name>Fix Telegram optional imports, CWD thumbnail leak & FD leak, and Gotify public_images path</name>
  <files>
    viseron/tns/components/telegram/__init__.py
    viseron/tns/components/telegram/utils.py
    viseron/tns/components/webserver/const.py
    viseron/tns/components/gotify/__init__.py
  </files>
  <action>
    Fix Telegram's optional imports, CWD file write, and Windows file-handle leak, plus normalize `PUBLIC_IMAGES_PATH`:

    Steps:
    1. In `viseron/tns/components/telegram/utils.py`:
       - Add `from __future__ import annotations` and `from typing import TYPE_CHECKING`.
       - Move `from telegram import Update` and `from telegram.ext import CallbackContext` (lines 8-9) inside `if TYPE_CHECKING:`.
    2. In `viseron/tns/components/telegram/__init__.py`:
       - Move all `from telegram ...` imports (lines 13-22) and `from tns.components.telegram.ptz_control import TelegramPTZ` (line 26) inside `if TYPE_CHECKING:`.
       - Keep `CONFIG_SCHEMA = TelegramRoot` importable at module level (`TelegramRoot` uses only Pydantic + `const.py`).
       - Inside `setup()` and `TelegramEventNotifier.__init__()`: lazy-import `telegram` (`Bot`, `Application`, `HTTPXRequest`, `CommandHandler`, `CallbackQueryHandler`, `InlineKeyboardButton`, `InlineKeyboardMarkup`, `ParseMode`, `TelegramError`, etc.) and `TelegramPTZ`, raising `ComponentNotReady(f"Optional dependency 'python-telegram-bot' missing: {err}") from err` on `ImportError`. Store imported runtime symbols or import locally inside helper methods (`_list_cams`, `_which_cam`, `_snapshot`, `_toggle_camera`, `_record`, `_listen`, `_help`).
       - Fix `rescale_image_cv2(image_path, max_size)` (lines 104-124): import `uuid` and `TEMP_DIR` (from `tns.const`), ensure `os.makedirs(TEMP_DIR, exist_ok=True)`, check `if img is None: return None`, and save to `os.path.join(TEMP_DIR, f"telegram_thumb_{uuid.uuid4().hex}.jpg")` instead of `"rescaled_thumbnail.jpg"` in CWD!
       - In `_send_notifications()` (lines 254-281):
         - Wrap the `send_video` thumbnail usage in `try ... finally:` so if `thumb` is not `None`, `os.remove(thumb)` cleans up the temp file (and if `send_video` opens `thumb`, pass an opened `with open(thumb, "rb")` or close before `os.remove`).
         - Fix line 279 `photo=open(event_data.data.recording.thumbnail_path, "rb")` -> use `with open(event_data.data.recording.thumbnail_path, "rb") as photo_file:` inside the loop so the file descriptor is always closed (prevents Windows `PermissionError` when storage tier moves/deletes the thumbnail!).
    3. In `viseron/tns/components/webserver/const.py` (line 26):
       - Change `PUBLIC_IMAGES_PATH = f"{CONFIG_DIR}/public_images"` to `os.path.join(CONFIG_DIR, "public_images")`.
    4. In `viseron/tns/components/gotify/__init__.py` (around line 301 in `_send_gotify_message_with_public_url`):
       - Call `os.makedirs(PUBLIC_IMAGES_PATH, exist_ok=True)` before `cv2.imwrite(image_file, ...)` so Gotify does not silently fail to write public images on fresh native installs.

    AVOID: Writing `"rescaled_thumbnail.jpg"` to current working directory because Windows services run from `System32` or `Program Files` where CWD is read-only.
    AVOID: Leaving `open(..., "rb")` unclosed inside `send_photo(...)` because Windows locks open files against deletion/move.
    USE: `os.path.join(TEMP_DIR, ...)` with `try/finally` removal and `with open(...)` context managers.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); sys.modules['telegram'] = None; sys.modules['telegram.constants'] = None; sys.modules['telegram.error'] = None; sys.modules['telegram.ext'] = None; sys.modules['telegram.request'] = None; import tns.components.telegram as tg; from tns.components.webserver.const import PUBLIC_IMAGES_PATH; assert tg.CONFIG_SCHEMA is not None; assert '/' not in PUBLIC_IMAGES_PATH or sys.platform != 'win32'; print('OK', PUBLIC_IMAGES_PATH)"
  </verify>
  <done>
    `telegram` imports cleanly without `python-telegram-bot`, `rescale_image_cv2` writes into `TEMP_DIR` with cleanup, `send_photo` closes its file descriptor with `with open(...)`, and `PUBLIC_IMAGES_PATH` uses `os.path.join` with directory creation in Gotify.
  </done>
</task>

<task type="auto">
  <name>Add unit tests for protocols and notifications native parity</name>
  <files>
    viseron/tests/components/test_protocols_notifications_native.py
  </files>
  <action>
    Create `viseron/tests/components/test_protocols_notifications_native.py` verifying:
    1. `onvif`, `onvif.utils`, `mqtt`, and `telegram` import cleanly and expose `CONFIG_SCHEMA` when `onvif`, `zeep`, `paho`, and `telegram` are blocked in `sys.modules`.
    2. `onvif.setup()`, `mqtt.setup()`, and `telegram.setup()` raise `ComponentNotReady` when their optional packages are absent.
    3. `telegram.rescale_image_cv2()` writes output inside `TEMP_DIR` (never in CWD), returns a path inside `TEMP_DIR`, and leaves CWD clean.
    4. `TelegramEventNotifier._send_notifications()` closes the thumbnail file handle passed to `send_photo` (allowing immediate `os.remove` on Windows) and deletes the temporary rescaled thumbnail after sending video.
    5. `webserver.const.PUBLIC_IMAGES_PATH` equals `os.path.join(CONFIG_DIR, "public_images")` and `GotifyEventNotifier._send_gotify_message_with_public_url()` creates `PUBLIC_IMAGES_PATH` before `cv2.imwrite`.

    AVOID: Making real network calls to ONVIF devices, MQTT brokers, Telegram servers, or Gotify servers.
    USE: `AsyncMock` / `MagicMock`, `tmp_path`, `monkeypatch`, and `cv2.imencode` / dummy NumPy image arrays.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/test_protocols_notifications_native.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/components/onvif/__init__.py viseron/tns/components/onvif/utils.py viseron/tns/components/mqtt/__init__.py viseron/tns/components/mqtt/helpers.py viseron/tns/components/telegram/__init__.py viseron/tns/components/telegram/utils.py viseron/tns/components/webserver/const.py viseron/tns/components/gotify/__init__.py viseron/tests/components/test_protocols_notifications_native.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/components/onvif/__init__.py viseron/tns/components/onvif/utils.py viseron/tns/components/mqtt/__init__.py viseron/tns/components/mqtt/helpers.py viseron/tns/components/telegram/__init__.py viseron/tns/components/telegram/utils.py viseron/tns/components/webserver/const.py viseron/tns/components/gotify/__init__.py viseron/tests/components/test_protocols_notifications_native.py
  </verify>
  <done>
    All tests in `test_protocols_notifications_native.py` pass on Windows and Ruff check + format check pass with zero errors.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `onvif`, `mqtt`, and `telegram` import cleanly and expose `CONFIG_SCHEMA` without optional packages installed
- [ ] `setup()` on `onvif`, `mqtt`, and `telegram` raises `ComponentNotReady` cleanly when optional deps are missing
- [ ] `telegram` temp thumbnail writes go to `TEMP_DIR` with cleanup and `send_photo` closes file handles
- [ ] `PUBLIC_IMAGES_PATH` uses `os.path.join` and Gotify creates the directory before saving images

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in webserver, go2rtc, or notification tests
