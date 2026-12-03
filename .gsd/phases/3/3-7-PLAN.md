---
phase: 3
plan: 7
wave: 3
depends_on:
  - "3-2"
  - "3-3"
  - "3-4"
  - "3-5"
  - "3-6"
files_modified:
  - viseron/tns/helpers/schema_serializer.py
  - viseron/tns/components/registry.py
  - viseron/tns/components/webserver/api/v1/__init__.py
  - viseron/tns/components/webserver/api/v1/components.py
  - viseron/tests/components/webserver/api/v1/test_components.py
autonomous: true
gap_closure: false

must_haves:
  truths:
    - "GET /api/v1/components returns all 24 user-facing components by default and all 25 (including internal data_stream) when include_internal=true"
    - "Each component entry reports accurate metadata (title, description with TNS naming, tags, category, domains, internal), live 4-state status (loaded, failed, missing_dependency, disabled) plus raw_state, errors, validation_error, domain_entries, and dependency probe diagnostics"
    - "GET /api/v1/components/<name> returns serialized JSON config schema (supporting both Voluptuous and Pydantic ComponentRoot models, plus ffmpeg/gstreamer camera schemas), current config snippet (preserving !secret safely), and YAML template without crashing when optional packages (dlib, gi, hailo, edgetpu, etc.) are absent"
    - "PUT /api/v1/components/<name> and POST /api/v1/components/<name>/config validate component config against CONFIG_SCHEMA, persist to CONFIG_PATH via ruamel.yaml preserving comments/!secrets, and optionally trigger reload_config()"
  artifacts:
    - "viseron/tns/helpers/schema_serializer.py converts Voluptuous and Pydantic schemas to JSON-safe option trees at runtime without importing scripts/gen_docs"
    - "viseron/tns/components/registry.py holds metadata and dependency probes for all 25 components"
    - "viseron/tns/components/webserver/api/v1/components.py implements ComponentsAPIHandler integrated via APIRouter"
    - "viseron/tests/components/webserver/api/v1/test_components.py tests all 25 components, all 4 states, schema serialization, config update, and auth/RBAC"
  key_links:
    - "APIRouter.get_handler('v1', 'components') and get_handler('v1', 'components/ffmpeg') resolve ComponentsAPIHandler via webserver/api/v1/__init__.py and components.py without importing optional deps"
    - "ComponentsAPIHandler validates config updates via tns.helpers.config_validation.validate_config and applies live reloads via tns.reload.reload_config"
---

# Plan 3.7: Component Registry, Schema Serializer & `/api/v1/components` Status/Config API

## Objective
Build the runtime component catalog (`tns/components/registry.py`), self-contained schema serializer (`tns/helpers/schema_serializer.py`), and Tornado REST API (`viseron/tns/components/webserver/api/v1/components.py` + `v1/__init__.py` integration) exposing all 25 backend components (24 user-facing + `data_stream`), live 4-state status (`loaded`, `failed`, `missing_dependency`, `disabled`), dependency diagnostics, JSON config schemas, and validated YAML configuration updates.

Purpose: Power Phase 4's **TNS Surveillance** Web UI `Components` page so every native component can be discovered, monitored, diagnosed, and configured visually without Docker or manual YAML guesswork.
Output: `schema_serializer.py`, `registry.py`, `api/v1/__init__.py`, `api/v1/components.py`, and `test_components.py`.

## Context
Load these files for context:
- .gsd/SPEC.md
- .gsd/DECISIONS.md
- .gsd/phases/3/RESEARCH.md
- viseron/scripts/gen_docs/__main__.py
- viseron/scripts/gen_docs/model_docs.py
- viseron/tns/components/__init__.py
- viseron/tns/const.py
- viseron/tns/helpers/config_validation.py
- viseron/tns/helpers/validators.py
- viseron/tns/helpers/config_types.py
- viseron/tns/reload.py
- viseron/tns/components/webserver/api/__init__.py
- viseron/tns/components/webserver/api/v1/__init__.py
- viseron/tns/components/webserver/api/handlers.py
- viseron/tns/components/webserver/api/v1/tune.py
- viseron/tests/components/webserver/common.py

## Tasks

<task type="auto">
  <name>Build runtime schema serializer and 25-component registry with dependency probes</name>
  <files>
    viseron/tns/helpers/schema_serializer.py
    viseron/tns/components/registry.py
  </files>
  <action>
    Create the runtime schema serializer and the canonical 25-component registry:

    Steps:
    1. Create `viseron/tns/helpers/schema_serializer.py`:
       - Adapt `convert_schema()`, `convert()`, `convert_model()`, and `sort_required()` logic from `viseron/scripts/gen_docs/__main__.py` and `model_docs.py` directly into runtime `tns.helpers.schema_serializer` (NEVER import `scripts.gen_docs`, which sets `TNS_CONFIG_DIR=/config` and is outside the `tns` runtime package!).
       - Handle both Voluptuous schemas (`vol.Schema`, `Mapping`, `Maybe`, `vol.Any`, `vol.All`, `vol.Clamp`/`vol.Range`, `vol.Length`, `vol.Datetime`, `vol.In`, `Url`, `PathExists`, `vol.Coerce`, `CameraIdentifier`, `Slug`, `StringKey`, `Deprecated`, `CronExpression`, `Timezone`, `jinja2_template`, `CoerceNoneToDict`) and Pydantic `BaseModel`/`RootModel` (`ComponentRoot`, `SecretStr`, `OneOf`, `MapKey`, `Docs`, `Undefinable`, `Literal`, `Union`, `Annotated`, `annotated_types` bounds).
       - Add `_json_safe(value)` helper converting `UNDEFINED` -> `None`, `SecretStr` -> `None`, `Enum` -> `.value`, non-JSON primitives -> `str(value)` so `json.dumps(..., allow_nan=False)` never fails.
       - For unknown callable/exotic validators, fall back gracefully to `{"type": "string", "value": repr(schema)}` instead of raising `ValueError` and crashing the API.
       - Provide `serialize_component_schema(component_name: str) -> list[dict[str, Any]] | None`: imports `tns.components.{component_name}`, reads `CONFIG_SCHEMA` (returns `None` for `data_stream`), passes `custom_convert` from `tns.components.{component_name}.config` if present, merges domain `CONFIG_SCHEMA` ONLY for placeholder map nodes (`ffmpeg.camera` / `gstreamer.camera` where `{str: object}` yields empty value list, wrapped in `try ... except ImportError`), runs `sort_required()`, and returns JSON-safe option list.
       - AVOID importing unnecessary domain submodules (`yolo.object_detector`, `codeprojectai.object_detector`, `deepstack.object_detector`, etc.) during schema serialization when `component_module.CONFIG_SCHEMA` already embeds the full domain schema.
    2. Create `viseron/tns/components/registry.py`:
       - Define `ComponentMetadata` dataclass / TypedDict and `COMPONENT_REGISTRY: dict[str, ComponentMetadata]` covering ALL 25 components:
         - 24 user-facing components: `background_subtractor`, `codeprojectai`, `compreface`, `darknet`, `deepstack`, `discord`, `dlib`, `edgetpu`, `fastalpr`, `ffmpeg`, `go2rtc`, `gotify`, `gstreamer`, `hailo`, `logger`, `mog2`, `mqtt`, `nvr`, `onvif`, `storage`, `telegram`, `webhook`, `webserver`, `yolo`
         - 1 core internal component: `data_stream` (`internal=True`)
       - Populate `title`, `description` (using `"TNS"` instead of `"Viseron"` for `logger`, `nvr`, `onvif`, `storage`, `webserver`), `tags`, `category` (`"required"`, `"featured"`, `"choose_one"`, `"new"`, or `None`), `domains`, `internal`, `required_packages`, `required_binaries`, `platforms` (`["linux"]` for `hailo`, `["windows", "linux"]` for others), and `yaml_template`.
       - Implement fast, import-free `probe_component_dependencies(meta)`:
         - Checks `sys.platform` against `meta.platforms`.
         - Checks each package in `meta.required_packages` using `importlib.util.find_spec(pkg) is not None` (never executing heavy module imports!).
         - Checks each binary in `meta.required_binaries` using `find_ffmpeg_binary`, `find_ffprobe_binary`, `find_go2rtc_binary`, or `shutil.which(bin_name)`.
         - Returns `{"satisfied": bool, "missing_packages": [...], "missing_binaries": [...], "platform_supported": bool, "notes": [...]}`.
       - Implement `get_component_live_status(vis: TNS, name: str)` computing:
         - `configured`: `name in vis.config or name in (CORE_COMPONENTS | DEFAULT_COMPONENTS)`
         - Check `vis.data[LOADED]`, `vis.data[LOADING]`, `vis.data[FAILED]` for `Component` instance (`comp.as_status_dict()`).
         - Determine 4-state `state`:
           - `"failed"` if in `FAILED` (or `errors` with `ComponentErrorSource.IMPORT` and missing dep -> `"missing_dependency"` if `not deps["satisfied"]` else `"failed"`)
           - `"loaded"` if in `LOADED` or `LOADING` (preserving `raw_state`: `"loaded"`, `"loading"`, `"retrying"`)
           - `"missing_dependency"` if not loaded/failed and `not deps["satisfied"]`
           - `"disabled"` otherwise
         - Return `{name, title, description, tags, category, domains, internal, configured, state, raw_state, errors, validation_error, domain_entries, dependencies, yaml_template}`.
       - Implement `list_components(vis: TNS, *, include_internal: bool = False)` and `get_component_detail(vis: TNS, name: str)`.

    AVOID: Importing `scripts.gen_docs` or importing optional ML packages (`ultralytics`, `hailo_platform`, `gi`, `dlib`, `paho`, etc.) inside `probe_component_dependencies()`.
    USE: `importlib.util.find_spec()` for dependency probing and `viseron/tns/helpers/schema_serializer.py` for runtime schema inspection.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.registry import COMPONENT_REGISTRY; from tns.helpers.schema_serializer import serialize_component_schema; assert len(COMPONENT_REGISTRY) == 25; schemas = {k: serialize_component_schema(k) for k in COMPONENT_REGISTRY}; assert schemas['data_stream'] is None; assert all(schemas[k] is not None for k in COMPONENT_REGISTRY if k != 'data_stream'); print('OK 25/25 schemas serialized')"
  </verify>
  <done>
    `COMPONENT_REGISTRY` contains all 25 components (`data_stream` marked `internal=True`, 24 user-facing marked `internal=False`), and `serialize_component_schema()` serializes all 24 configurable schemas to JSON-safe option trees without crashing on missing optional packages.
  </done>
</task>

<task type="auto">
  <name>Implement ComponentsAPIHandler and integrate cleanly with webserver/api/v1</name>
  <files>
    viseron/tns/components/webserver/api/v1/__init__.py
    viseron/tns/components/webserver/api/v1/components.py
  </files>
  <action>
    Implement the `/api/v1/components` Tornado API handler and clean v1 API package integration:

    Steps:
    1. In `viseron/tns/components/webserver/api/v1/__init__.py`:
       - Keep `v1/__init__.py` lightweight and free of optional dependency imports; define `API_V1_ENDPOINTS = ("components", "config", "tune", ...)` or `get_v1_router_info()` metadata helper without eagerly importing handlers that don't need eager loading, and ensure `import tns.components.webserver.api.v1` + `APIRouter.get_handler("v1", "components")` never triggers optional imports (`dlib`, `gi`, `hailo`, `edgetpu`, etc.).
    2. Create `viseron/tns/components/webserver/api/v1/components.py` defining `ComponentsAPIHandler(BaseAPIHandler)`:
       - Routes:
         1) `{"requires_role": [Role.ADMIN], "path_pattern": r"/components", "supported_methods": ["GET"], "method": "get_components", "request_arguments_schema": vol.Schema({vol.Optional("include_internal", default=False): request_argument_bool})}`
         2) `{"requires_role": [Role.ADMIN], "path_pattern": r"/components/(?P<component_name>[a-z0-9_]+)", "supported_methods": ["GET"], "method": "get_component"}`
         3) `{"requires_role": [Role.ADMIN], "path_pattern": r"/components/(?P<component_name>[a-z0-9_]+)", "supported_methods": ["PUT"], "method": "update_component", "json_body_schema": UPDATE_COMPONENT_SCHEMA}`
         4) `{"requires_role": [Role.ADMIN], "path_pattern": r"/components/(?P<component_name>[a-z0-9_]+)/config", "supported_methods": ["POST"], "method": "update_component", "json_body_schema": UPDATE_COMPONENT_SCHEMA}`
       - `UPDATE_COMPONENT_SCHEMA` accepts:
         - `config`: dict or `None` (component body under `<component_name>:` in `config.yaml`) OR `yaml`: str (raw YAML text for the component section), `enabled`: optional bool (default `True`; when `False`, removes `<component_name>` from `config.yaml`), `reload`: optional bool (default `False` — if `True`, calls `reload_config(self._vis)` in executor).
       - `get_components`: runs `list_components(self._vis, include_internal=...)` in executor and returns `{"components": [...]}`.
       - `get_component(component_name)`: returns 404 if unknown; otherwise runs `get_component_detail(self._vis, component_name)` in executor including `schema`, `config` (read safely from `CONFIG_PATH` via `ruamel.yaml` `YAML(typ="rt")` if file exists, preserving `!secret <key>` tags as `"!secret <key>"` instead of resolving secrets, or `{}`/`vis.config.get(component_name)` sanitized fallback), and `yaml_snippet`.
       - `update_component(component_name)`:
         - Validates `component_name` exists in `COMPONENT_REGISTRY` (404 if not, 400 if `internal`).
         - Parses `yaml` string (if supplied) using `ruamel.yaml` or uses `config` dict.
         - If `enabled` is `False`, removes `component_name` from `config.yaml`.
         - If `enabled` is `True`, validates `{component_name: component_payload}` against `component_module.CONFIG_SCHEMA` via `validate_config(component_module.CONFIG_SCHEMA, {component_name: component_payload})` (returning HTTP 400 with `ConfigValidationError` message if invalid!). Note: for `ffmpeg`/`gstreamer`, also validate each camera config against `camera.CONFIG_SCHEMA` if present!
         - Writes updated `CONFIG_PATH` using `ruamel.yaml` `YAML(typ="rt")` preserving existing comments and `!secret` tags.
         - If `reload` is `True`, runs `reload_config(self._vis)` in executor and returns `{"success": result.success, "restart_required": result.restart_required, "errors": [...]}` (HTTP 400 if reload validation failed, 200 otherwise).

    AVOID: Exposing plaintext resolved `!secret` values from `vis.config` in `GET /api/v1/components/<name>` or calling `yaml.safe_dump` which strips user comments and `!secret` tags from `config.yaml`.
    USE: `ruamel.yaml.YAML(typ="rt")` for comment/tag-preserving reads and writes, `validate_config()` for validation, and `BaseAPIHandler` conventions (`routes`, `run_in_executor`, `response_success`, `response_error`).
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\python.exe -c "import sys; sys.path.insert(0, 'viseron'); from tns.components.webserver.api import get_handler; h1 = get_handler('v1', 'components'); h2 = get_handler('v1', 'components/ffmpeg'); h3 = get_handler('v1', 'components/ffmpeg/config'); assert h1.__name__ == 'ComponentsAPIHandler' and h1 is h2 and h2 is h3; print('OK', h1)"
  </verify>
  <done>
    `APIRouter.get_handler` resolves `v1/components`, `v1/components/<name>`, and `v1/components/<name>/config` to `ComponentsAPIHandler` cleanly without importing optional dependencies.
  </done>
</task>

<task type="auto">
  <name>Add comprehensive API and registry tests for /api/v1/components across all 25 components</name>
  <files>
    viseron/tests/components/webserver/api/v1/test_components.py
  </files>
  <action>
    Create `viseron/tests/components/webserver/api/v1/test_components.py` using `TestAppBaseAuth` (from `tests/components/webserver/common.py`) and pytest unit tests:

    Steps:
    1. Test `GET /api/v1/components` (default `include_internal=false`):
       - Returns HTTP 200 with 24 user-facing components (excluding `data_stream`) when authenticated as `Role.ADMIN`.
       - With `?include_internal=true`, returns all 25 components including `data_stream` (`internal: true`).
       - Verify 401 without auth and 403 for `Role.READ` user.
    2. Test all 4 live component states (`loaded`, `failed`, `missing_dependency`, `disabled`) plus `loading`/`retrying`:
       - Populate `self.vis.data[LOADED]`, `self.vis.data[FAILED]`, `self.vis.data[LOADING]` with `Component` instances (including `ComponentError` & `DomainEntry`), mock `find_spec` / `find_ffmpeg_binary` for missing dependency scenarios, and verify each state, `raw_state`, `errors`, `validation_error`, and `dependencies` payload.
    3. Test `GET /api/v1/components/<name>`:
       - Parameterized or loop test verifying ALL 25 components return HTTP 200 even when optional deps (`dlib`, `gi`, `hailo_platform`, `pycoral`, `paho`, `telegram`, `onvif`, `ultralytics`, `fast_alpr`, `deepstack`, `codeprojectai`, `compreface`) are missing / blocked in `sys.modules`.
       - Verify `schema` is non-empty list for all 24 configurable components (including `ffmpeg` and `gstreamer` camera schemas and `storage` Pydantic schema) and `None` for `data_stream`.
       - Verify `!secret` tags in `config.yaml` remain masked as `"!secret ..."` in the returned `config` snippet, and unknown component returns HTTP 404.
    4. Test `PUT /api/v1/components/<name>` and `POST /api/v1/components/<name>/config`:
       - Valid config (`logger`, `webhook`, `discord`, etc.) updates temp `CONFIG_PATH` while preserving unrelated sections, comments, and `!secret` tags.
       - Invalid config returns HTTP 400 with validation error and leaves `CONFIG_PATH` unmodified.
       - `enabled: false` removes component from `CONFIG_PATH`.
       - `reload: true` triggers `reload_config()` and returns `restart_required` / `success`.

    AVOID: Writing to the real user `%LOCALAPPDATA%\TNS\config\config.yaml` during tests.
    USE: `tempfile.mkdtemp()` + `patch("tns.components.webserver.api.v1.components.CONFIG_PATH", ...)` just like `tests/components/webserver/api/v1/test_tune.py`.
  </action>
  <verify>
    c:\Users\ACER\Desktop\tns\.venv\Scripts\pytest.exe viseron/tests/components/webserver/api/v1/test_components.py viseron/tests/components/webserver/api/v1/test_tune.py -v && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe check --config viseron/pyproject.toml viseron/tns/helpers/schema_serializer.py viseron/tns/components/registry.py viseron/tns/components/webserver/api/v1/__init__.py viseron/tns/components/webserver/api/v1/components.py viseron/tests/components/webserver/api/v1/test_components.py && c:\Users\ACER\Desktop\tns\.venv\Scripts\ruff.exe format --check --config viseron/pyproject.toml viseron/tns/helpers/schema_serializer.py viseron/tns/components/registry.py viseron/tns/components/webserver/api/v1/__init__.py viseron/tns/components/webserver/api/v1/components.py viseron/tests/components/webserver/api/v1/test_components.py
  </verify>
  <done>
    All tests in `test_components.py` and `test_tune.py` pass on Windows, all 25 components import & serialize schemas without optional dependencies installed, and Ruff check + format check pass cleanly.
  </done>
</task>

## Must-Haves
After all tasks complete, verify:
- [ ] `GET /api/v1/components` covers all 24 user-facing components and 25 total (`?include_internal=true`) with live 4-state status and dependency diagnostics
- [ ] `GET /api/v1/components/<name>` returns JSON-safe Voluptuous/Pydantic schemas for all configurable components without crashing when optional packages are absent
- [ ] `PUT /api/v1/components/<name>` / `POST /api/v1/components/<name>/config` validates config, preserves comments & `!secret` tags, and supports optional `reload_config()`
- [ ] Integrates cleanly with `webserver/api/v1/__init__.py` and `APIRouter`

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] No regressions in `tests/components/webserver/`
