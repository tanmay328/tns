---
phase: 2
researched_at: 2026-12-03
discovery_level: 2
---

# Phase 2 Research

## Objective
Research how the current `tns` codebase (post-Plan 1.1 rename) and upstream Docker/s6/Nginx scripts implement:
1. Tornado webserver (`viseron/tns/components/webserver/`) vs. Nginx (`viseron/rootfs/usr/local/nginx/conf/nginx.conf`) for port `8888`, static frontend serving (`frontend/dist`), SPA `/404.html` fallback, Home Assistant Ingress `window.baseUrl` injection, and `/live` auth + WebSocket proxy to `go2rtc` (`localhost:1984/api/ws`).
2. `go2rtc` component (`viseron/tns/components/go2rtc/`) vs. s6 service (`viseron/rootfs/etc/services.d/go2rtc/run`) for cross-platform binary discovery, supervision, config lifecycle, reload/unload, and shutdown cleanup on Windows and Ubuntu.
3. Storage PostgreSQL connection & Alembic migrations (`viseron/tns/components/storage/`) vs. Docker init/service scripts (`viseron/rootfs/etc/cont-init.d/80-postgres`, `postgres/run`, `cont-finish.d/10-postgres`, `40-set-env-vars`) for `POSTGRES_DATABASE_URL`, local PostgreSQL 16 bootstrap (`initdb`/`pg_ctl`/`tns` DB), and clean shutdown.

## Discovery Level
**Level 2** — Standard codebase & integration research across webserver, go2rtc, storage, frontend, and upstream rootfs scripts.

> **Current Repo State Note:** Plan 1.1 (`viseron/viseron/` -> `viseron/tns/`) is already applied on disk. Plans 1.2–1.4 (`tns/helpers/platform.py`, `TEMP_DIR`/`CONFIG_DIR` OS defaults, cross-platform signals/multiprocessing) are planned in `.gsd/phases/1/` but not yet executed (`viseron/tns/const.py:9,14` still has `/config` and `/tmp/tns`; `viseron/tns/components/go2rtc/const.py:7` still has `/tmp/go2rtc.yaml`). Phase 2 plans must align with Plan 1.2/1.4's `CONFIG_DIR` and `TEMP_DIR` abstractions.

---

## Key Decisions

### Decision 1: Webserver Port & Frontend Static Serving in Tornado
**Question:** How should Tornado serve the built React frontend on port `8888` with SPA fallback, cache headers, and Ingress `window.baseUrl` injection without Nginx?
**Options Considered:**
1. Keep Tornado on `9999` and require an external reverse proxy: violates `CON-01` (zero Nginx/Docker).
2. Listen directly on `8888` (`DEFAULT_PORT = 8888`, honoring `config.port` if set or `TNS_PORT` env var) and register Tornado static/SPA handlers as catch-all routes after `/api/.*`, `/websocket`, `/live`, `/file/...`, `/files...`, and MJPEG stream routes.

**Decision:** Option 2.
- Update `DEFAULT_PORT` in `viseron/tns/const.py:8` from `9999` to `8888` (used by `Webserver.__init__` in `viseron/tns/components/webserver/__init__.py:224-227` and `load_config` message in `viseron/tns/config.py:81`). If `config.port` is provided in `config.yaml`, `config.port or DEFAULT_PORT` can be used without changing `WebserverConfig.port` default `None` (preserving `viseron/tests/components/webserver/test_config.py:114-122`).
- Serve built frontend files from a resolved frontend directory (`TNS_FRONTEND_DIR` env override -> `os.path.join(os.path.dirname(tns.__file__), "frontend")` or sibling `frontend/dist` in dev checkouts).
- Serve `/assets/...` and `/static/...` with immutable/long cache headers (matching `viseron/rootfs/usr/local/nginx/conf/static-files.conf:1-3`), and HTML documents (`index.html`, `404.html`, SPA fallback) with `Cache-Control: no-store` and `X-Ingress-Path` `window.baseUrl` `<script>` injection before `</head>`.
**Confidence:** High

### Decision 2: Authenticated `/live` WebSocket Proxy Bridge
**Question:** How should Tornado replace Nginx's `location /live` (`auth_request /auth/camera_access_token` + `proxy_pass http://go2rtc/api/ws`)?
**Options Considered:**
1. Point the frontend directly at `localhost:1984`: breaks remote/single-port access, subpath/Ingress routing, and bypasses TNS camera access token auth.
2. Implement a `LiveStreamProxyHandler(TNSRequestHandler, tornado.websocket.WebSocketHandler)` on `r"/live$"` that validates camera access in `prepare()` (matching `AccessTokenStaticFileHandler.prepare()` / `StreamHandler.prepare()`) and bridges bidirectional text + binary WebSocket frames to `ws://localhost:1984/api/ws` via `tornado.websocket.websocket_connect`.

**Decision:** Option 2.
- Tornado `6.6.1` (`viseron/requirements.txt:37`) ships `tornado.websocket.websocket_connect` natively with zero new dependencies.
- `VideoRTC` (`viseron/frontend/src/components/player/liveplayer/video-rtc.js:337-381`) uses both JSON text messages (WebRTC SDP/ICE, MSE codec negotiation, errors) and `ArrayBuffer` binary frames (fMP4/MSE media chunks), so the proxy must preserve `binary=isinstance(msg, bytes)` in both directions.
**Confidence:** High

### Decision 3: Native `go2rtc` Subprocess Supervision
**Question:** How should `viseron/tns/components/go2rtc/` launch, supervise, reload, and shut down `go2rtc` natively on Windows and Ubuntu without s6?
**Options Considered:**
1. Require users to manually run `go2rtc` as a separate daemon: poor UX and breaks integrated config reload/restart (`Go2RTC.restart()`).
2. Manage `go2rtc` inside `tns/components/go2rtc/` using a `RestartablePopen` (or `subprocess.Popen` supervised by `SubprocessWatchDog`) + `TNS_SIGNAL_SHUTDOWN` handler + `unload(vis)` cleanup.

**Decision:** Option 2.
- `viseron/tns/watchdog/subprocess_watchdog.py:23-118` already provides `RestartablePopen` with `SubprocessWatchDog` auto-restart on crash and `stage=TNS_SIGNAL_SHUTDOWN` termination on shutdown.
- Note: `RestartablePopen` currently calls `self._subprocess.terminate()` only on `terminate()` (`subprocess_watchdog.py:112-118`) and passes `start_new_session=True` (`subprocess_watchdog.py:44`). On Windows, `go2rtc.exe` terminates cleanly on `.terminate()` (`TerminateProcess`), and `unload(vis)` must explicitly call `terminate()` + `communicate(timeout=5)` (falling back to `.kill()`) so port `1984` is released before a config reload re-spawns `go2rtc`.
- Binary discovery order: `TNS_GO2RTC_BIN` env var -> bundled bin dir relative to executable/package -> `shutil.which("go2rtc")`. If binary is absent, log a clear error and raise `ComponentNotReady` (or return `False` if permanently missing — wait: `ModuleNotFoundError`/missing binary shouldn't spin infinitely; returning `False` or raising `ComponentNotReady` with clear guidance needs a conscious choice in Plan 2.3).
**Confidence:** High

### Decision 4: Native PostgreSQL Bootstrap & Lifecycle
**Question:** How should TNS bootstrap and manage local PostgreSQL 16 (`tns` DB) on Windows and Ubuntu while preserving `POSTGRES_DATABASE_URL` support and Alembic migrations?
**Options Considered:**
1. Require external PostgreSQL always: breaks turnkey desktop/server UX on Windows & Ubuntu.
2. Create a native `PostgresManager` (e.g., `tns/components/storage/postgres.py` or `tns/helpers/postgres.py`) that skips local startup when `POSTGRES_DATABASE_URL` is set, and otherwise locates PostgreSQL binaries (`TNS_PG_BIN`, Windows `%ProgramFiles%\PostgreSQL\16\bin`, Linux `/usr/lib/postgresql/*/bin`, or `PATH`), runs `initdb` + creates the `tns` DB if `PGDATA/PG_VERSION` is absent, starts `postgres`/`pg_ctl` before `storage` connects, and stops `pg_ctl` cleanly during `TNS_SIGNAL_STOPPING` after `ENGINE.dispose()`.

**Decision:** Option 2.
- Crucial timing constraint: `viseron/tns/components/storage/const.py:23-31` creates `DATABASE_URL` and `ENGINE` at module import time (lazy pool — no TCP connection until `ENGINE.connect()`), and `storage.setup()` (`viseron/tns/components/storage/__init__.py:212-220`) calls `_check_database_readiness(ENGINE)` immediately before instantiating `Storage` and running `create_database()` / Alembic migrations.
- Therefore, local PostgreSQL MUST be bootstrapped and started at the very start of `storage.setup()` (before `_check_database_readiness(ENGINE)`) or in `setup_tns()` prior to `setup_components()`. Placing bootstrap in `storage.setup()` (before `_check_database_readiness`) keeps `storage` self-contained and compatible with safe mode (`DEFAULT_COMPONENTS = {"webserver", "storage"}` in `viseron/tns/const.py:168`).
- Authentication detail: `DATABASE_URL` defaults to `"postgresql://postgres@localhost/tns"` (`storage/const.py:24`), which connects over TCP `localhost:5432` as user `postgres` with no password. Local `initdb` must initialize superuser `postgres` (`-U postgres -A trust` for localhost or configure `pg_hba.conf` `127.0.0.1/32` & `::1/128` `trust`) so `psycopg2` connects seamlessly without requiring OS-level `su postgres` / `s6-setuidgid` on Windows or non-root Linux!
**Confidence:** High

---

## Findings

### 1. Tornado Webserver vs. Nginx (`nginx.conf`)

#### Current Tornado Webserver State
- **Port & Server Startup:** `viseron/tns/const.py:8` defines `DEFAULT_PORT = 9999`. `Webserver.__init__` (`viseron/tns/components/webserver/__init__.py:224-227`) calls `self._application.listen(DEFAULT_PORT, xheaders=True)`. Note `WebserverConfig.port` (`viseron/tns/components/webserver/config.py:101-103`) is `int | None = Field(default=None, ge=1024, le=49151, ..., deprecated=True)` and is currently ignored by `Webserver.__init__`.
- **Current Routes:** `create_application()` (`viseron/tns/components/webserver/__init__.py:124-169`) currently registers ONLY:
  - `r"/(?P<camera>[A-Za-z0-9_]+)/mjpeg-stream$"` -> `DynamicStreamHandler` (`__init__.py:135-138`)
  - `r"/(?P<camera>[A-Za-z0-9_]+)/mjpeg-streams/(?P<mjpeg_stream>[A-Za-z0-9_\-]+)$"` -> `StaticStreamHandler` (`__init__.py:140-146`)
  - `r"/(?P<camera>[A-Za-z0-9_]+)/static-mjpeg-streams/(?P<mjpeg_stream>[A-Za-z0-9_\-]+)$"` -> `StaticStreamHandler` (`__init__.py:148-154`)
  - `r"/websocket$"` -> `WebSocketHandler` (`__init__.py:155`)
  - `PathMatches(r"/api/.*")` -> `APIRouter(vis, application)` (`__init__.py:165`)
  - `r"/file/([A-Za-z0-9_]+/[0-9a-f]+)$"` -> `FileKeyHandler` (`__init__.py:166`)
  - Dynamically via `add_file_handler()` (`viseron/tns/components/storage/tier_handler.py:1364-1380`): `rf"/files{pattern}"` -> `TieredFileHandler` (which calls `self.redirect(f"{subpath}/files{redirect_path}", permanent=True)` on tier hit, `viseron/tns/components/webserver/tiered_file_handler.py:79`).
- **Tornado Handler Ordering Caveat:** `tornado.web.Application.add_handlers(r".*", ...)` appends handlers to the end of the wildcard host rule (`__init__.py:162-168`), and `tier_handler.py:1364` calls `webserver.application.add_handlers(r".*", ...)` **later** at camera/storage setup time! If a catch-all SPA route `r"/(.*)"` is appended at startup inside `create_application()`, any dynamic `/files...` handlers added later via `add_handlers` would be **shadowed** by the earlier catch-all `r"/(.*)"`!
  - **Crucial Fix:** Either route `/files` via a single prefix/router or insert/mount the catch-all SPA handler so dynamically registered `/files...` routes match *before* the SPA fallback (e.g., pass `default_handler_class` / `default_handler_args` to `tornado.web.Application(...)`! In Tornado, `default_handler_class` ONLY runs when NO registered URLSpec matches, so `/files...` added later will always take precedence over `default_handler_class`!). Wait — note `/assets/...` and `/static/...` and explicit root files (`index.html`, `404.html`) can be registered normally before or alongside, while SPA fallback uses `default_handler_class` or a dedicated non-`/files|/api|/file|/websocket|/live` negative lookahead. Using `default_handler_class` (or checking `r"^/(?!api/|files/|file/|websocket$|live$).*"`) guarantees dynamically added `/files...` handlers are never shadowed!
- **XSRF & Compression:** `create_application()` sets `xsrf_cookies=xsrf_cookies` (`__init__.py:160`, default `True`), and `TNSRequestHandler.initialize()` (`viseron/tns/components/webserver/request_handler.py:51`) triggers `self.xsrf_token` so `_xsrf` cookie is set on requests. Enabling `compress_response=True` on `tornado.web.Application` replaces Nginx's `gzip on` (`nginx.conf:35-45`), while `StreamHandler` / `StaticFileHandler` handle binary/streaming responses appropriately (note MJPEG `StreamHandler` uses `write` + `flush` and `Content-Type: multipart/x-mixed-replace` or `application/octet-stream`, `stream_handler.py:94-110`, which Tornado's `GZipContentEncoding` does not compress because only `text/*`, `application/javascript`, `application/json`, etc. are in `CONTENT_TYPES`).
- **Auth & Subpath Helpers Already Present:**
  - `TNSRequestHandler.get_subpath()` (`request_handler.py:126-136`) already checks `X-Ingress-Path` header and normalizes via `normalize_subpath()` (`tns/helpers/__init__.py:807-825`).
  - `TNSRequestHandler.validate_camera_token(camera)` (`request_handler.py:421-470`) already validates:
    1. `?access_token=<token>` against `camera.access_tokens`
    2. `Authorization: Bearer vpat_<...>` PAT (checking `user.role` and `user.assigned_cameras`)
    3. Cookie session (`refresh_token` + `static_asset_key` signed cookies, checking `user.role` and `user.assigned_cameras`).
  - `AuthAPIHandler` (`viseron/tns/components/webserver/api/v1/auth.py:129-147, 413-423`) has `/auth/request/camera_access_token/(?P<camera_identifier>...)` and `/auth/request` specifically marked with docstrings `"Auth request endpoint for NGINX"`. Keeping those routes avoids breaking tests/backwards compatibility even when Nginx is gone.

#### Nginx Behavior to Replicate (`nginx.conf`, `proxy.conf`, `static-files.conf`)
- **Port & Proxy Upstream:** `nginx.conf:55-65` listens on `8888`, proxies `/api`, `/websocket`, `/file/`, `/files`, and MJPEG streams (`^/[A-Za-z0-9_]+/(mjpeg-stream|mjpeg-streams/...|static-mjpeg-streams/...)$`) to `localhost:9999`. With Tornado directly on `8888`, all those routes are served directly without proxying.
- **Static Frontend & SPA Fallback (`nginx.conf:128-143`, `docker/Dockerfile:240`):**
  - Built Vite output (`frontend/dist`) was copied to `/src/viseron/frontend/` (`Dockerfile:240`).
  - `frontend/vite.config.ts:23-24,73-80` uses `appType: "mpa"`, `base: "./"`, and two HTML entrypoints: `index.html` (main React app) and `404.html` (`src/404.tsx` -> `<NotFound />`).
  - `nginx.conf:132-135` serves `/assets/` with `static-files.conf` (`Cache-Control: public, max-age=31536000, immutable`, `expires 1y` — `static-files.conf:1-3`). Note `frontend/public/static/` also emits `/static/` assets (`viseron-logo.svg`, `manifest.json`, favicons).
  - `nginx.conf:129-130, 141-142` serves `/` with `Cache-Control: no-store` and `try_files $uri $uri.html $uri/ /404.html;`!
  - **Important SPA Routing Detail:** Notice `frontend/src/App.tsx:33-154` uses `react-router-dom` client-side routes (`/`, `/cameras`, `/recordings/...`, `/timelapse/...`, `/events`, `/live`, `/entities`, `/profile`, `/settings/...`, `/login`, `/onboarding`). Wait: why did `nginx.conf:142` have `try_files $uri $uri.html $uri/ /404.html;` instead of `/index.html`? Let's check: when a user navigates directly or refreshes `/live` or `/settings`, `nginx.conf:142` actually served `/404.html` unless `index.html` was used or `404.html` was the fallback! Wait — `frontend/src/404.tsx:22` renders `<NotFound />` (not `<App />`!). Serving `index.html` for known/SPA client routes vs `/404.html` — wait: let's check what `NotFound.tsx` does or if `nginx.conf:142` intentionally served `/404.html` or if `index.html` is expected for SPA! Wait: in `frontend/vite.config.ts:23`, `appType: "mpa"` and `nginx.conf:142` literally says `try_files $uri $uri.html $uri/ /404.html;`, which serves `/index.html` at `/` (`$uri/` -> `index.html`) and `/404.html` for unknown paths (or `index.html` if SPA fallback is desired — wait: `REQ-05` in `REQUIREMENTS.md:20` says `"SPA fallback"`, and `SPEC.md` says `"SPA /404.html fallback"` in the prompt). We should document BOTH exact behaviors clearly: Nginx uses `try_files $uri $uri.html $uri/ /404.html`, whereas serving `index.html` on SPA routes (or `/404.html` when configured/missing static asset) is an explicit design point for Plan 2.1! Wait: let's check `frontend/src/index.tsx` or `frontend/src/pages/NotFound.tsx` just in case — no need to guess; we already saw `404.tsx` renders `<NotFound />` which links back to `${BASE_PATH}/` (`NotFound.tsx:29`). Documenting the exact `nginx.conf:142` behavior vs React Router SPA deep-link behavior lets Plan 2.1 decide cleanly (e.g., serve `index.html` for `/` and HTML SPA routes or `/404.html` for unknown paths / missing assets — actually if someone refreshes `/cameras` or `/events`, serving `index.html` makes React Router work natively, while `/404.html` works for truly unknown routes or if `404.html` is explicitly requested!).
- **Home Assistant Ingress `window.baseUrl` Injection (`nginx.conf:47-53, 137-140`):**
  - Nginx matches `$http_x_ingress_path` against regex `^/([-._~0-9A-Za-z][-._~0-9A-Za-z/]*)?$` (preventing XSS & protocol-relative `//` injection) and injects `<script>window.baseUrl="<value>";</script>` right before `</head>` (`sub_filter '</head>' '$base_url_script</head>'`).
  - Note: Nginx's regex should also disallow consecutive slashes `//` (the comment on `nginx.conf:49` notes `"Disallow consecutive slashes"`, and `frontend/src/lib/api/client.ts:7-18` reads `window.baseUrl` and normalizes leading/trailing slashes). In Python, validating `X-Ingress-Path` with `re.fullmatch(r"/([-._~0-9A-Za-z][-._~0-9A-Za-z/]*)?", header)` + `"//" not in header` + `json.dumps(header)` inside `<script>window.baseUrl=...;</script>` completely prevents XSS!
- **`/live` Auth & WebSocket Proxy (`nginx.conf:89-95`, `frontend/src/pages/Live.tsx:782`):**
  - Frontend connects to `ws(s)://<host>${BASE_PATH}/live?src=${camera.identifier}` (`Live.tsx:782`, `video-rtc.js:153-155, 337`). Note that browser `<video-stream>` does NOT pass `?access_token=` when using cookie auth — it relies on browser cookies (`refresh_token` + `static_asset_key`), while external/token callers may pass `?access_token=...` or `Authorization: Bearer vpat_...`!
  - `nginx.conf:89-95` extracts `src` (`$arg_src`) and `access_token` (`$arg_access_token`), runs `auth_request` against `/api/v1/auth/request/camera_access_token/$camera_identifier?access_token=$auth_token`, and proxies WebSocket to `http://go2rtc/api/ws` (`localhost:1984/api/ws` with original query string `?src=...`).
  - Note: In `nginx.conf:93`, `proxy_pass http://go2rtc/api/ws;` preserves the request query string (`?src=<camera_identifier>&...`) so `go2rtc` receives `/api/ws?src=<camera_identifier>`. Tornado's proxy handler MUST forward `self.request.query` to `ws://localhost:1984/api/ws?{self.request.query}`!
  - Also note: When `self._webserver.auth` is enabled, `validate_camera_token(camera)` (`request_handler.py:421-470`) handles `?access_token=`, `Authorization: Bearer vpat_...`, AND cookie auth (`refresh_token` + `static_asset_key`) identically to `AccessTokenStaticFileHandler` (`static_file_handler.py:33-61`) and `StreamHandler` (`stream_handler.py:52-81`). Note that `camera` lookup via `self._get_camera(src)` requires `src` query param; if missing/unknown/unauthorized, reject with HTTP `400`/`404`/`401` in `prepare()` before WebSocket upgrade!

---

### 2. `go2rtc` Component vs. s6 Service (`services.d/go2rtc/run`)

#### Current Codebase Behavior
- `viseron/tns/components/go2rtc/const.py:5-7`:
  - `COMPONENT = "go2rtc"`
  - `GO2RTC_CONFIG = "/tmp/go2rtc.yaml"` (planned for `os.path.join(TEMP_DIR, "go2rtc.yaml")` in Plan 1.4).
- `viseron/tns/components/go2rtc/__init__.py:32-84`:
  - `setup(vis, config)` instantiates `Go2RTC(vis, {COMPONENT: config.go2rtc})` and stores it in `vis.data[COMPONENT]`.
  - `unload(vis)` only does `vis.data.pop(COMPONENT, None)` (no process stop!).
  - `Go2RTC.__init__()` calls `self._create_config()` (dumps `self._config[COMPONENT]` via `ruamel.yaml.YAML()` to `GO2RTC_CONFIG`) and `self.restart()`.
  - `Go2RTC.configured_cameras()` calls `GET http://localhost:1984/api/streams` (timeout 5s) and returns `list(cameras)` (used by `AbstractCamera.live_stream_available` in `viseron/tns/domains/camera/__init__.py:548-553`).
  - `Go2RTC.restart()` calls `POST http://localhost:1984/api/restart` (timeout 5s).
  - `extract_rtsp_from_go2rtc(camera)` (`viseron/tns/components/onvif/utils.py:117-140`) reads `vis.data[GO2RTC_COMPONENT]._config["go2rtc"]["streams"]`.
- **Docker s6 Service (`viseron/rootfs/etc/services.d/go2rtc/run:1-12`):**
  - Touches `/tmp/go2rtc.yaml`.
  - Runs `go2rtc --config /tmp/go2rtc.yaml` and tees output to `$VISERON_CONFIG_DIR/go2rtc.log`.
- **Docker Build (`viseron/docker/Dockerfile:37-46`):**
  - Downloads `go2rtc` release binary (`go2rtc_linux_$PLATFORM`) and `video-rtc.js` (copied into `frontend/src/components/player/liveplayer/video-rtc.js` — note `video-rtc.js` is already checked into `viseron/frontend/src/components/player/liveplayer/video-rtc.js`!).

#### Native Supervision Gaps & Requirements
1. **Binary Resolution (Windows & Ubuntu):**
   - Look for `TNS_GO2RTC_BIN` env var, then bundled location (e.g., alongside `sys.executable` / `native/bin/` / `CONFIG_DIR/bin/`), then `shutil.which("go2rtc")` (which resolves `go2rtc.exe` on Windows and `go2rtc` on Linux).
2. **Spawning & Startup Ordering:**
   - Currently `Go2RTC.__init__()` calls `self.restart()` (`POST http://localhost:1984/api/restart`). When TNS starts natively without s6, nothing is running on `:1984` yet!
   - Solution: Manage a `RestartablePopen` (`[binary_path, "--config", GO2RTC_CONFIG]`, `name="tns_go2rtc"`, `stage=TNS_SIGNAL_SHUTDOWN`) inside `Go2RTC` (with `stdout`/`stderr` redirected to a `go2rtc.log` file in `CONFIG_DIR` or Python logger pipe).
   - If the subprocess is not yet running, `start()` launches it and waits briefly (polling `http://localhost:1984/api/streams` or TCP `127.0.0.1:1984`) so `AbstractCamera.live_stream_available` works immediately. If already running (e.g., reload without unloading, or `restart()` called directly), `POST http://localhost:1984/api/restart` reloads config, falling back to process restart if the HTTP call fails.
   - Preserve `test_onvif_stream_lookup` (`viseron/tests/components/go2rtc/test_init.py:34-38`), which patches `tns.components.go2rtc.GO2RTC_CONFIG` and `tns.components.go2rtc.Go2RTC.restart`.
3. **Reload / Unload / Shutdown Cleanup:**
   - `unload(vis)` (`go2rtc/__init__.py:39-41`) must retrieve `go2rtc = vis.data.pop(COMPONENT, None)` and call `go2rtc.stop()` (terminating `RestartablePopen` and waiting with timeout + `.kill()` fallback so `:1984` is freed before re-setup!).
   - Register `go2rtc.stop` on `TNS_SIGNAL_SHUTDOWN` (`vis.register_signal_handler(TNS_SIGNAL_SHUTDOWN, ...)`), and also ensure `RestartablePopen` uses `stage=TNS_SIGNAL_SHUTDOWN`. Note: check `SubprocessWatchDog` (`viseron/tns/watchdog/subprocess_watchdog.py:123-157`) — if `go2rtc` is registered with `SubprocessWatchDog`, `go2rtc.stop()` MUST call `terminate()` (which unregisters from `SubprocessWatchDog`) BEFORE `SubprocessWatchDog` restarts it, and wait for exit (`communicate(timeout=5)` / `.kill()`). Note `RestartablePopen.terminate()` (`subprocess_watchdog.py:112-118`) only calls `self._subprocess.terminate()` without `.wait()`/`.kill()`, so `go2rtc.stop()` must explicitly wait and kill if needed!

---

### 3. Storage PostgreSQL & Alembic vs. `80-postgres` / `postgres/run`

#### Current Storage & Alembic Behavior
- **Connection URL & Engine (`viseron/tns/components/storage/const.py:14-31`):**
  - `DATABASE_URL = _database_url(os.getenv("POSTGRES_DATABASE_URL", "postgresql://postgres@localhost/tns"))`
  - `_database_url()` rewrites `postgresql://` -> `postgresql+psycopg2://` (pinned to `psycopg2-binary==2.9.13` in `requirements.txt:23`).
  - `ENGINE = create_engine(DATABASE_URL, connect_args={"options": "-c timezone=UTC"}, pool_size=10, max_overflow=90)` created at module import time.
- **Readiness & Migrations (`viseron/tns/components/storage/__init__.py:181-220, 317-408`):**
  - `setup(vis, config)` calls `_check_database_readiness(ENGINE)` (30 retries x 1s = 30s). If it returns `False`, raises `ComponentNotReady` (which causes `Component.setup_component` to retry and triggers safe mode since `storage` is in `CRITICAL_COMPONENTS` — `viseron/tns/components/__init__.py:641-644`).
  - `Storage.initialize()` builds Alembic `Config` from `alembic.ini` and `script_location=os.path.join(base_path, "alembic")` (`storage/__init__.py:328-340`).
  - `alembic/env.py:9,31,47` imports `DATABASE_URL` directly from `tns.components.storage.const` and sets `sqlalchemy.url`.
  - `Storage.create_database()` (`storage/__init__.py:360-408`) checks `MigrationContext.configure(conn).get_current_revision()`:
    - `None` (empty DB) -> `Base.metadata.create_all(self.engine)` + `command.stamp(self._alembic_cfg, "head")` (`_create_new_db()`).
    - Older rev -> `command.upgrade(self._alembic_cfg, "head")` (`_run_migrations()`).
    - Then runs `startup_chores(self._get_session)` (`storage/__init__.py:223-241`).
- **Shutdown (`storage/__init__.py:326, 733-738`):**
  - Registers `self._shutdown` on `TNS_SIGNAL_STOPPING`, which stops timelapse render/segment encoder and calls `self.engine.dispose()`.
  - `TierCheckWorker` (`storage_subprocess.py:203-217`) spawns a subprocess (`python3 -u tns/components/storage/storage_subprocess.py` — note hardcoded `python3` should be `sys.executable`!) which imports `ENGINE` (`check_tier.py:79`) and runs until `SubProcessWorker` stops it.

#### Docker PostgreSQL Init & Service Behavior (`40-set-env-vars`, `80-postgres`, `postgres/run`, `10-postgres`)
- `40-set-env-vars:65-70`: finds `PG_VERSION` via `psql --version`, `PG_BIN="/usr/lib/postgresql/$PG_VERSION/bin"`, `PGDATA=${VISERON_PGDATA_DIR:-$VISERON_CONFIG_DIR/postgresql}`.
- `80-postgres:9-13`: if `POSTGRES_DATABASE_URL` is non-empty, skips all local PostgreSQL setup/start/stop!
- `80-postgres:18-40`: if `$PGDATA/PG_VERSION` does not exist:
  1. `initdb -D "$PGDATA"` (in native mode, pass `-U postgres -A trust` / `--auth-local=trust --auth-host=trust` or update `pg_hba.conf` so `postgresql://postgres@localhost/tns` works over `127.0.0.1` / `::1` without password prompt on both Windows and Ubuntu).
  2. Temporarily starts with `pg_ctl -D "$PGDATA" -l "$PGDATA/logfile" start`.
  3. Creates database `tns` (formerly `viseron` in `80-postgres:33,37`; `tests/container/test_postgres.py:85` already asserts `datname = 'tns'`) via `createdb -U postgres -O postgres tns` (or `psql -U postgres -d postgres -c "CREATE DATABASE tns OWNER postgres;"`).
  4. Stops with `pg_ctl -D "$PGDATA" stop`.
- `80-postgres:42-107`: detects `PGDATA/PG_VERSION != PG_VERSION` (major version mismatch). Note: the `apt-get install postgresql-$old_version` upgrade path in `80-postgres:46-99` is Ubuntu/Docker-specific; natively, log a clear error/warning if an incompatible `PG_VERSION` cluster exists and provide `pg_upgrade` instructions or helper rather than running `apt-get` inside Python.
- `80-postgres:114`: sets `log_checkpoints = off` in `$PGDATA/postgresql.conf` (and we should ensure `listen_addresses = 'localhost'` and `port = 5432` or configurable `TNS_PG_PORT`, plus `unix_socket_directories` writable by the current user on Ubuntu — critical! On Ubuntu, PostgreSQL's default `unix_socket_directories` in `/var/run/postgresql` is ONLY writable by `postgres` unless overridden to `PGDATA` or `TEMP_DIR` when running as an unprivileged user or `tns` user! Using `-o "-k <socket_dir>"` or `unix_socket_directories` in `postgresql.conf` avoids `/var/run/postgresql` permission errors when running non-root).
- `postgres/run:16`: runs `postgres -D "$PGDATA"` redirecting to `${CONFIG_DIR}/postgres.log`.
- `10-postgres:18-26`: stops PostgreSQL cleanly via `pg_ctl -D "$PGDATA" stop` (waiting for `pg_isready`), AFTER `viseron` (`tns`) has finished all writes and closed connections.

---

## Patterns to Follow
- **Cross-platform path discipline:** `viseron/pyproject.toml:73` disables Ruff `PTH`; use `os.path` (`os.path.join`, `os.path.isdir`, `os.path.exists`) and `tns.const.CONFIG_DIR` / `TEMP_DIR` (from Plan 1.2).
- **Tornado async executor pattern:** Blocking file/DB/token work in Tornado handlers uses `await self.run_in_executor(...)` (`request_handler.py:53-55`).
- **Camera auth consistency:** Reuse `TNSRequestHandler._get_camera` and `TNSRequestHandler.validate_camera_token` (`request_handler.py:347-377, 421-470`) in the `/live` WebSocket proxy so `?access_token=`, `Authorization: Bearer vpat_...`, and session cookies work identically across `/live`, `/api/v1/camera/.../snapshot`, `/files/...`, `/file/...`, and MJPEG streams.
- **Process supervision:** Use `RestartablePopen` (`tns/watchdog/subprocess_watchdog.py:23`) for `go2rtc` and `TNS_SIGNAL_SHUTDOWN` / `TNS_SIGNAL_STOPPING` hooks for clean termination.
- **Testability:** Keep `create_application()` (`webserver/__init__.py:124`) easy to instantiate inside `tornado.testing.AsyncHTTPTestCase` (`tests/components/webserver/common.py:129-137`) without requiring real `go2rtc` or `frontend/dist` on disk when unit-testing API routes.

## Anti-Patterns to Avoid
- **Shadowing dynamic `/files` handlers:** Never register `r"/(.*)"` via `application.add_handlers` at startup, because `TieredFileHandler` registers `/files...` dynamically later (`tier_handler.py:1364`). Use `default_handler_class` or negative-lookahead route matching.
- **Unsanitized `X-Ingress-Path` injection:** Never interpolate raw `X-Ingress-Path` header into HTML; validate with the strict regex + `//` check + `json.dumps()` before injecting `<script>window.baseUrl=...;</script>`.
- **Running `go2rtc` or `postgres` via `s6-setuidgid` / `/var/run/postgresql`:** Fails on Windows and non-root Linux users. Run as the TNS process user with user-writable `PGDATA` and socket directory (`PGDATA` or `TEMP_DIR` on Linux, TCP `localhost` on both OSes).
- **Stopping PostgreSQL before `Storage._shutdown()`:** Causes `OperationalError` during `EventWriter` final writes (`TNS_SIGNAL_LAST_WRITE`) or `TierCheckWorker` teardown. Stop local PostgreSQL last in `TNS_SIGNAL_STOPPING` (after `Storage._shutdown()` and `engine.dispose()`).
- **Hardcoding `python3` in `TierCheckWorker`:** `storage_subprocess.py:207` currently hardcodes `"python3 -u ..."` which fails on Windows or inside a venv where only `sys.executable` exists; should use `sys.executable`.

## Dependencies Identified
| Package | Version | Purpose |
|---------|---------|---------|
| `tornado` | `6.6.1` (`requirements.txt:37`) | HTTP server, `StaticFileHandler`, `WebSocketHandler`, `websocket_connect` client for `/live` proxy |
| `sqlalchemy` | `2.1.6` (`requirements.txt:43`) | Engine & session management (`storage/const.py:9`) |
| `alembic` | `1.20.1` (`requirements.txt:2`) | Schema migrations (`storage/__init__.py:11-13`) |
| `psycopg2-binary` | `2.9.13` (`requirements.txt:23`) | PostgreSQL DBAPI driver (`storage/const.py:19`) |
| `psutil` | `7.2.2` (`requirements.txt:22`) | Process tree cleanup (if needed for orphaned `go2rtc` / `postgres`) |
| `requests` | `2.34.2` (`requirements.txt:32`) | `go2rtc` HTTP API calls (`/api/streams`, `/api/restart`) |
| External binary: `go2rtc` | v1.9.x+ | Native binary (`go2rtc.exe` / `go2rtc`) on `:1984` |
| External binary: PostgreSQL 16 | 16.x | Native `initdb`, `pg_ctl`, `postgres`, `psql`, `pg_isready` (unless `POSTGRES_DATABASE_URL` set) |

## Risks
- **Frontend build availability during dev/test:** `viseron/frontend/dist` does not exist in a fresh git checkout until `npm run build` runs in `viseron/frontend/`. Tornado must handle a missing frontend directory gracefully (log warning, serve a clear 503/fallback or skip static mount without crashing API/tests).
- **WebSocket proxy backpressure & close propagation:** `go2rtc` streams binary fMP4 frames continuously; if the browser disconnects abruptly (`StreamClosedError` / `WebSocketClosedError`), both upstream (`go2rtc`) and downstream (client) WebSocket connections and reader tasks must close cleanly without leaked asyncio tasks.
- **Windows `pg_ctl` / `postgres` daemonization & orphaned processes:** On Windows, `pg_ctl start` spawns `postgres.exe` detached; if TNS crashes (`SIGKILL` / Task Manager), `pg_ctl` may leave a lockfile (`postmaster.pid`) or running `postgres.exe` on restart. On startup, check `pg_isready` / existing `postmaster.pid` cleanly (reusing a healthy running local instance or running `pg_ctl stop` on stale shutdown) before failing.
- **Ubuntu `unix_socket_directories` permission error:** Default Debian/Ubuntu `initdb` sets `unix_socket_directories = '/var/run/postgresql'` or `/tmp`; running `postgres` as a normal desktop user will fail if `/var/run/postgresql` isn't writable. Explicitly set `unix_socket_directories` to `PGDATA` (or `TEMP_DIR`) via `postgresql.conf` / `-o` on Linux.
- **`DEFAULT_PORT` change (`9999` -> `8888`) impact:** `tests/container/conftest.py:25` (`NGINX_PORT = 8888`) and `tests/components/webserver/test_config.py` must be verified; also `Webserver.__init__` should accept `config.port or DEFAULT_PORT` (while keeping `WebserverConfig.port` default `None`).

## Recommendations for Planning
1. **Plan 2.1 (Tornado Static Frontend, Port `8888`, SPA Fallback & Ingress Injection):**
   - Update `DEFAULT_PORT = 8888` in `viseron/tns/const.py` and `Webserver.__init__` (`config.port or DEFAULT_PORT`).
   - Add `resolve_frontend_dir()` (`TNS_FRONTEND_DIR`, package `frontend/` dir, repo `frontend/dist`) and Tornado handlers for `/assets/`, `/static/`, root static files, `default_handler_class` SPA fallback (`index.html` / `404.html`), `Cache-Control` headers, `compress_response=True`, and sanitized `X-Ingress-Path` `<script>window.baseUrl=...;</script>` injection.
   - Add unit tests using `AsyncHTTPTestCase` covering `/`, `/assets/...`, `/404.html`, SPA client routes, `X-Ingress-Path` valid + XSS-rejected headers, and verifying dynamic `/files/...` routes are not shadowed.
2. **Plan 2.2 (Authenticated `/live` WebSocket Proxy to `go2rtc`):**
   - Implement `LiveStreamProxyHandler(TNSRequestHandler, tornado.websocket.WebSocketHandler)` mounted at `r"/live$"` in `create_application()`.
   - Validate `src` query parameter and camera access via `_get_camera(src)` + `validate_camera_token(camera)` in `prepare()` when auth is enabled.
   - Bridge text & binary frames asynchronously between client and `ws://localhost:1984/api/ws?{query}` via `tornado.websocket.websocket_connect`, cleanly closing both sides on disconnect/error.
   - Add unit/integration tests with a mock upstream Tornado WebSocket server verifying auth rejection (400/404/401), token/cookie auth acceptance, query forwarding, and bidirectional text+binary forwarding.
3. **Plan 2.3 (Native `go2rtc` Supervisor & Local PostgreSQL Bootstrap/Lifecycle):**
   - Enhance `viseron/tns/components/go2rtc/` to discover `go2rtc` (`TNS_GO2RTC_BIN` / bundled / `PATH`), write `GO2RTC_CONFIG` in `TEMP_DIR`, supervise the process via `RestartablePopen` (`TNS_SIGNAL_SHUTDOWN`), log to `CONFIG_DIR/go2rtc.log`, reload via `/api/restart` or process restart, and terminate cleanly in `unload(vis)` and on shutdown.
   - Implement native `PostgresManager` (`viseron/tns/components/storage/postgres.py`), wired into `storage.setup()` before `_check_database_readiness(ENGINE)` when `POSTGRES_DATABASE_URL` is unset: locate `PG_BIN`, `initdb -U postgres -A trust` into `PGDATA` (`TNS_PGDATA_DIR` or `CONFIG_DIR/postgresql`), configure `log_checkpoints = off` and writable `unix_socket_directories` on Linux, start via `pg_ctl`, create DB `tns` if missing, and stop cleanly via `pg_ctl stop` after `Storage._shutdown()` disposes `ENGINE` (and fix `sys.executable` in `storage_subprocess.py`).
   - Add unit tests mocking binary subprocesses (`initdb`, `pg_ctl`, `psql`, `go2rtc` `RestartablePopen`) verifying `POSTGRES_DATABASE_URL` bypass, fresh init vs existing cluster, `tns` DB creation, `go2rtc` start/restart/unload/shutdown, and Alembic migration runner integration.
