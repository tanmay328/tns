---
phase: 2
plan: 1
wave: 1
depends_on: []
files_modified:
  - viseron/tns/const.py
  - viseron/tns/components/webserver/frontend_handler.py
  - viseron/tns/components/webserver/__init__.py
  - viseron/tests/components/webserver/test_frontend_handler.py
gap_closure: false
autonomous: true
must_haves:
  truths:
    - "Tornado webserver listens on port 8888 by default and honors config.port or TNS_PORT overrides"
    - "Tornado serves built frontend/dist (or TNS_FRONTEND_DIR) with immutable caching on /assets/ and /static/, no-store HTML caching, and SPA fallback to index.html without shadowing dynamically added /files/... TieredFileHandler routes"
    - "Valid X-Ingress-Path headers inject sanitized <script>window.baseUrl=...;</script> before </head>, while protocol-relative // or XSS payloads are rejected"
    - "Missing frontend/dist logs a warning and returns 503 on HTML routes without breaking API routes or tests"
  artifacts:
    - "viseron/tns/const.py sets DEFAULT_PORT = 8888"
    - "viseron/tns/components/webserver/frontend_handler.py exists with resolve_frontend_dir, ImmutableStaticFileHandler, and FrontendSPAHandler"
    - "viseron/tns/components/webserver/__init__.py mounts frontend static routes and default_handler_class=FrontendSPAHandler"
    - "viseron/tests/components/webserver/test_frontend_handler.py passes under pytest"
  key_links:
    - "create_application() resolves frontend_dir via resolve_frontend_dir() and wires default_handler_class=FrontendSPAHandler after API, WebSocket, file, and MJPEG routes"
    - "FrontendSPAHandler reads X-Ingress-Path and configured_subpath to inject window.baseUrl consumed by frontend/src/lib/api/client.ts"
---

# Plan 2.1: Native Tornado Port 8888, Static Frontend Serving, SPA Fallback & Ingress Injection

## Objective
Eliminate Nginx's static serving and reverse-proxy port layer by moving Tornado's default port from `9999` to `8888` (configurable via `webserver.port` or `TNS_PORT`), enabling HTTP response compression, serving the built Vite frontend (`frontend/dist` or `TNS_FRONTEND_DIR`) directly with Nginx-equivalent cache headers and sanitized Home Assistant Ingress `window.baseUrl` injection, and using `default_handler_class` for SPA fallback so dynamically registered `/files/...` `TieredFileHandler` routes are never shadowed.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/DECISIONS.md` (`DECISION-002`)
- `.gsd/phases/2/RESEARCH.md`
- `viseron/tns/const.py`
- `viseron/tns/components/webserver/__init__.py`
- `viseron/tns/components/webserver/config.py`
- `viseron/tns/components/webserver/request_handler.py`
- `viseron/tns/components/storage/tier_handler.py` (lines 1350-1381)
- `viseron/rootfs/usr/local/nginx/conf/nginx.conf`
- `viseron/rootfs/usr/local/nginx/conf/static-files.conf`
- `viseron/tests/components/webserver/common.py`
- `viseron/tests/components/webserver/test_config.py`

## Tasks

<task type="auto">
  <name>Implement frontend directory resolver, static cache handler, and Ingress-aware SPA fallback</name>
  <files>
    viseron/tns/components/webserver/frontend_handler.py
  </files>
  <action>
    Create `viseron/tns/components/webserver/frontend_handler.py` using `os.path` (not `pathlib`, per `viseron/pyproject.toml` Ruff `PTH` rule) and Google-style docstrings:
    1. Implement `resolve_frontend_dir() -> str | None`:
       - Check `os.getenv("TNS_FRONTEND_DIR")`: if set and `os.path.isdir(env_dir)` with `index.html`, return `os.path.abspath(env_dir)` (if set but missing, log a warning and return `None`).
       - Otherwise check bundled package dir `os.path.join(os.path.dirname(tns.__file__), "frontend")` and dev checkout dir `os.path.abspath(os.path.join(os.path.dirname(tns.__file__), "..", "frontend", "dist"))`; return the first directory containing `index.html`, or `None` if neither exists.
    2. Implement `sanitize_ingress_path(raw_path: str | None) -> str | None` and `inject_base_url(html: str, base_url: str | None) -> str`:
       - Validate `raw_path` with `re.fullmatch(r"/([-._~0-9A-Za-z][-._~0-9A-Za-z/]*)?", raw_path)` AND `"//" not in raw_path` (matching `nginx.conf` XSS/protocol-relative protection).
       - If valid, inject `<script>window.baseUrl={json.dumps(safe_path)};</script>` once before `</head>` (case-insensitive fallback for `</HEAD>`).
    3. Implement `ImmutableStaticFileHandler(tornado.web.StaticFileHandler)`:
       - Override `set_extra_headers(self, path: str) -> None` to set `Cache-Control: public, max-age=31536000, immutable` (matching `static-files.conf`).
    4. Implement `FrontendSPAHandler(TNSRequestHandler)`:
       - Note: runs as Tornado's `default_handler_class` so `initialize(self, vis: TNS, frontend_dir: str | None = None)` calls `super().initialize(vis)` (ensuring `_xsrf` cookie is set for frontend `axios`) and stores `self._frontend_dir`.
       - In `prepare()`: call `await super().prepare()`, and if `self.request.method not in ("GET", "HEAD")`, raise `tornado.web.HTTPError(HTTPStatus.NOT_FOUND)`.
       - Implement `async def get(self)` and `async def head(self)` calling `_serve_frontend(include_body=...)`:
         - Return 404 immediately for backend/asset prefixes `("/api", "/api/", "/files", "/files/", "/file", "/file/", "/assets/", "/static/")`.
         - Resolve `frontend_dir = self._frontend_dir or resolve_frontend_dir()`. If `None`, set `503 Service Unavailable`, `Cache-Control: no-store`, `Content-Type: text/plain; charset=utf-8`, write clear build hint when `include_body`, and finish.
         - Unquote `self.request.path` via `urllib.parse.unquote`, resolve candidate via `os.path.realpath`, and enforce `os.path.commonpath([real_root, candidate]) == real_root` (403 on traversal attempt).
         - Run blocking `os.path` / file reads inside `await self.run_in_executor(...)` (Ruff `ASYNC230`/`ASYNC240` compliance):
           - `/` -> `index.html`; exact file match (`os.path.isfile`); directory `index.html`; or `<path>.html` (`$uri.html`).
           - Unknown extensionless SPA paths (not ending in static extensions `.js`, `.mjs`, `.css`, `.map`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.svg`, `.ico`, `.webp`, `.woff`, `.woff2`, `.ttf`, `.json`, `.xml`, `.txt`, `.wasm`) -> fall back to `index.html` (or `404.html` with 404 if `index.html` absent); unknown static asset extensions -> 404.
           - For `.html` responses: set `Cache-Control: no-store` and `Content-Type: text/html; charset=utf-8`, and inject `window.baseUrl` using sanitized `X-Ingress-Path` first, or `self._webserver.configured_subpath` if non-empty.
           - For non-HTML files: guess MIME type and serve bytes with `Cache-Control: no-store`.

    AVOID: Interpolating raw `X-Ingress-Path` directly into HTML or falling back to `index.html` for missing `/assets/...`, `/static/...`, or `/files/...` paths.
    USE: `await self.run_in_executor(...)` for disk checks/reads and `json.dumps()` after regex + `//` sanitization.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.frontend_handler import FrontendSPAHandler, ImmutableStaticFileHandler, inject_base_url, resolve_frontend_dir, sanitize_ingress_path; assert sanitize_ingress_path('//evil.com') is None; assert sanitize_ingress_path('/<script>') is None; assert sanitize_ingress_path('/api/hassio_ingress/abc') == '/api/hassio_ingress/abc'; print('OK')"</verify>
  <done>`frontend_handler.py` imports cleanly, sanitizes ingress paths against XSS and `//`, and provides `ImmutableStaticFileHandler` and `FrontendSPAHandler`.</done>
</task>

<task type="auto">
  <name>Switch Tornado DEFAULT_PORT to 8888, support configurable port, and wire frontend routes into create_application</name>
  <files>
    viseron/tns/const.py
    viseron/tns/components/webserver/__init__.py
  </files>
  <action>
    1. In `viseron/tns/const.py`:
       - Change `DEFAULT_PORT = 9999` to `DEFAULT_PORT = 8888`.
    2. In `viseron/tns/components/webserver/__init__.py`:
       - Add helper `resolve_webserver_port(config_port: int | None) -> int`: returns `config_port` if not `None`, else parses `TNS_PORT` env var (validating integer in `1..65535`, raising `ValueError` if invalid), else `DEFAULT_PORT` (`8888`).
       - In `Webserver.__init__`: resolve `self._port = resolve_webserver_port(config.port)`, expose `@property def port(self) -> int`, and call `self._application.listen(self._port, xheaders=True)`.
       - In `create_application()`:
         - Enable `compress_response=True` on `tornado.web.Application(...)`.
         - Call `frontend_dir = resolve_frontend_dir()` inside `create_application()` (logging a warning once if `None` so missing `frontend/dist` never crashes API startup or tests).
         - Register `(r"/assets/(.*)", ImmutableStaticFileHandler, {"path": assets_dir})` and `(r"/static/(.*)", ImmutableStaticFileHandler, {"path": static_dir})` via `application.add_handlers` only when those subdirectories exist inside `frontend_dir`.
         - Pass `default_handler_class=FrontendSPAHandler` and `default_handler_args={"vis": vis, "frontend_dir": frontend_dir}` to `tornado.web.Application(...)`.

    AVOID: Changing `WebserverConfig.port` default `None` in `webserver/config.py`, because `tests/components/webserver/test_config.py` asserts `port` defaults to `None`.
    AVOID: Registering a catch-all `r"/(.*)"` route with `add_handlers`, because `tier_handler.py:add_file_handler()` registers `/files...` dynamically later and would be shadowed; `default_handler_class` runs strictly after all `add_handlers` rules.
  </action>
  <verify>python -c "import sys; sys.path.insert(0, 'viseron'); from tns.const import DEFAULT_PORT; from tns.components.webserver import resolve_webserver_port; assert DEFAULT_PORT == 8888 and resolve_webserver_port(None) == 8888 and resolve_webserver_port(8080) == 8080; print('OK')"</verify>
  <done>`DEFAULT_PORT == 8888`, `Webserver` listens on configurable port (`config.port` / `TNS_PORT` / `8888`), and `create_application` mounts frontend static handlers + `default_handler_class=FrontendSPAHandler`.</done>
</task>

<task type="auto">
  <name>Add Tornado AsyncHTTPTestCase suite for port config, static UI, SPA fallback, Ingress injection, and TieredFileHandler safety</name>
  <files>
    viseron/tests/components/webserver/test_frontend_handler.py
  </files>
  <action>
    Create `viseron/tests/components/webserver/test_frontend_handler.py` extending `TestAppBaseNoAuth` (from `tests.components.webserver.common`) and unit tests with `monkeypatch`:
    - Add a module-scoped or function-scoped `autouse` fixture patching `tns.components.storage.config._check_path_exists`, `tns.components.storage.setup` (populating `vis.data[STORAGE_COMPONENT] = MagicMock(spec=Storage)` and returning `True`), and `tns.TNS.start_event_writer` so `TestAppBaseNoAuth` boots Tornado cleanly without requiring a live PostgreSQL server or `/segments` directory.
    1. Verify `DEFAULT_PORT == 8888`, `resolve_webserver_port(None)` uses `TNS_PORT` when set and falls back to `8888`, `config.port` overrides `TNS_PORT`, and `tests/components/webserver/test_config.py` still passes.
    2. Create a temporary built frontend directory (`index.html` with `</head>`, `404.html`, `assets/app.js`, `static/manifest.json`, `robots.txt`) pointed to by `TNS_FRONTEND_DIR`:
       - Verify `GET /` and `GET /events` (SPA client route) return `200`, `Cache-Control: no-store`, and `index.html` content.
       - Verify `GET /404.html` returns `404.html` content and `GET /assets/app.js` / `GET /static/manifest.json` return `Cache-Control: public, max-age=31536000, immutable`.
       - Verify `GET /assets/missing.js` and `GET /missing-chunk.js` return `404` (NOT `index.html`).
       - Verify path traversal (`GET /../secrets.yaml` / `%2e%2e`) is blocked (`403` or `404`, never reads outside root).
    3. Verify `X-Ingress-Path: /api/hassio_ingress/token123` injects `<script>window.baseUrl="/api/hassio_ingress/token123";</script>` before `</head>`, while `//evil.com` and `/bad<script>` are NOT injected.
    4. Verify missing frontend directory (`TNS_FRONTEND_DIR` pointing to nonexistent path) returns `503` on `GET /` while `/api/v1/auth/enabled` still responds normally.
    5. Verify `TieredFileHandler` safety: dynamically call `self._app.add_handlers(r".*", [(rf"/files{tier_dir}/(.*)", TieredFileHandler, ...)])` AFTER `create_application()` and confirm `GET /files{tier_dir}/clip.jpg` serves the file (`200`) rather than SPA `index.html`.
    Run `pytest viseron/tests/components/webserver/test_frontend_handler.py viseron/tests/components/webserver/test_config.py viseron/tests/components/webserver/test_request_handler.py -v` and `ruff check --config viseron/pyproject.toml viseron/tns/const.py viseron/tns/components/webserver viseron/tests/components/webserver/test_frontend_handler.py`.
  </action>
  <verify>pytest viseron/tests/components/webserver/test_frontend_handler.py viseron/tests/components/webserver/test_config.py viseron/tests/components/webserver/test_request_handler.py -v && ruff check --config viseron/pyproject.toml viseron/tns/const.py viseron/tns/components/webserver viseron/tests/components/webserver/test_frontend_handler.py</verify>
  <done>All tests in `test_frontend_handler.py`, `test_config.py`, and `test_request_handler.py` pass with 0 failures and pass Ruff lint.</done>
</task>

## Must-Haves
- [ ] `DEFAULT_PORT = 8888` in `viseron/tns/const.py` and `Webserver` honors `config.port`, `TNS_PORT`, and `8888`
- [ ] `create_application()` serves `frontend/dist` (configurable via `TNS_FRONTEND_DIR`), handles missing frontend gracefully (`503`), enables `compress_response=True`, and never shadows dynamic `/files/...` `TieredFileHandler` routes
- [ ] `X-Ingress-Path` `window.baseUrl` injection rejects protocol-relative `//` and XSS payloads
- [ ] All new and existing webserver config/tiered/frontend tests pass and pass Ruff lint

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Ready for Wave 2 (`2-2-PLAN.md`)
