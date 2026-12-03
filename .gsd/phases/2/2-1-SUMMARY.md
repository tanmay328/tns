---
phase: 2
plan: 1
completed_at: 2026-12-03T10:19:00+05:30
duration_minutes: 9
---

# Summary: Native Tornado Port 8888, Static Frontend Serving, SPA Fallback & Ingress Injection

## Results
- 3 tasks completed (`65c9c627`, `2c5b0ceb`, `68168c3a` in `viseron/`)
- All plan verifications passed (`46 passed` in pytest, `All checks passed!` in Ruff)

## Tasks Completed
| Task | Description | Commit | Status |
|------|-------------|--------|--------|
| 1 | Implement frontend directory resolver, static cache handler, and Ingress-aware SPA fallback | `65c9c627` | ✅ |
| 2 | Switch Tornado `DEFAULT_PORT` to `8888`, support configurable port, and wire frontend routes into `create_application` | `2c5b0ceb` | ✅ |
| 3 | Add Tornado `AsyncHTTPTestCase` suite for port config, static UI, SPA fallback, Ingress injection, and `TieredFileHandler` safety | `68168c3a` | ✅ |

## Deviations Applied
None — executed as planned.

## Files Changed
- `viseron/tns/components/webserver/frontend_handler.py` — Added `resolve_frontend_dir`, `sanitize_ingress_path`, `inject_base_url`, `ImmutableStaticFileHandler`, and `FrontendSPAHandler` (with `run_in_executor` disk reads, path traversal protection, reserved `/api`/`/files`/`/file`/`/assets`/`/static` 404 guards, `no-store` HTML caching, and `503` fallback when frontend build is absent).
- `viseron/tns/const.py` — Changed `DEFAULT_PORT` from `9999` to `8888`.
- `viseron/tns/components/webserver/__init__.py` — Added `resolve_webserver_port(config.port)` honoring `config.port`, `TNS_PORT`, and `DEFAULT_PORT`, exposed `Webserver.port`, enabled `compress_response=True`, mounted `/assets/` and `/static/` `ImmutableStaticFileHandler` routes when present, and wired `default_handler_class=FrontendSPAHandler`.
- `viseron/tests/components/webserver/test_frontend_handler.py` — Added unit and `AsyncHTTPTestCase` integration tests covering port precedence, invalid `TNS_PORT`, `TNS_FRONTEND_DIR` resolution, `window.baseUrl` Ingress/subpath injection and XSS/`//` rejection, SPA fallback, immutable static caching, path traversal blocking, `503` missing-frontend handling with working `/api/v1/auth/enabled`, and dynamic `/files...` `TieredFileHandler` non-shadowing.

## Verification
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.frontend_handler import FrontendSPAHandler, ImmutableStaticFileHandler, inject_base_url, resolve_frontend_dir, sanitize_ingress_path; assert sanitize_ingress_path('//evil.com') is None; assert sanitize_ingress_path('/<script>') is None; assert sanitize_ingress_path('/api/hassio_ingress/abc') == '/api/hassio_ingress/abc'; print('OK')"`: ✅ Passed (`OK`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.const import DEFAULT_PORT; from tns.components.webserver import resolve_webserver_port; assert DEFAULT_PORT == 8888 and resolve_webserver_port(None) == 8888 and resolve_webserver_port(8080) == 8080; print('OK')"`: ✅ Passed (`OK`)
- `c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/test_frontend_handler.py viseron/tests/components/webserver/test_config.py viseron/tests/components/webserver/test_request_handler.py -v`: ✅ Passed (`46 passed, 8 warnings in 2.20s`)
- `Set-Location viseron; c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config pyproject.toml tns/const.py tns/components/webserver tests/components/webserver/test_frontend_handler.py`: ✅ Passed (`All checks passed!`)

## Deferred
- Pre-existing webserver tests (`viseron/tests/components/webserver/test_tiered_file_handler.py` and `viseron/tests/components/webserver/test_init.py`) fail during `TestAppBase.setUp()` on Windows because upstream `StorageRoot` validation checks `/segments` and `/snapshots` before Tornado runs (outside Plan 2.1 scope; addressed in Plan 2.3/native storage config).
- Accessing `config.port` in `Webserver.__init__` emits Pydantic's `DeprecationWarning: deprecated` because `WebserverConfig.port` in `viseron/tns/components/webserver/config.py` still carries `deprecated=True` (kept untouched per plan scope).
