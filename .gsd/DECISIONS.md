# DECISIONS.md — Architecture Decision Records

> **Purpose**: Log significant technical decisions and their rationale.

---

## Decisions

## [DECISION-001] Dual-Repository Workspace Layout
**Date**: 2026-12-03
**Status**: Accepted

### Context
The workspace `c:\Users\ACER\Desktop\tns` contains the GSD 1.6.0 governance framework, while upstream Viseron (`https://github.com/roflcoopter/viseron.git`) must be pulled and modified for native Windows/Ubuntu execution, UI customization, and OS installers.

### Decision
Keep `viseron/` as a cloned git repository tracking `roflcoopter/viseron`, while tracking `.gsd/`, `PROJECT_RULES.md`, `.gemini/`, `native/`, and `installers/` in the root repository (with `viseron/` ignored in root `.gitignore`).

### Rationale
Preserves clean upstream git history for `git fetch`/`git merge` from `roflcoopter/viseron` without mixing GSD governance files into upstream commits.

### Consequences
Code changes inside `viseron/` are committed in `viseron/`, while GSD docs and installers are committed at the workspace root.

---

## [DECISION-002] Replace Nginx with Native Tornado Serving & WebSocket Proxy
**Date**: 2026-12-03
**Status**: Accepted

### Context
Upstream Docker runs Nginx on port `8888` to serve static React files, inject `window.baseUrl` for Ingress, forward API/WebSocket/MJPEG to Tornado (`9999`), and auth-proxy `/live` WebSockets to `go2rtc` (`1984`).

### Decision
Eliminate Nginx in native mode. Configure Tornado to listen on `8888` (configurable via `webserver.port` / `DEFAULT_PORT`), serve `frontend/dist` natively with SPA fallback, and implement an authenticated Tornado WebSocket proxy handler for `/live` forwarding to `go2rtc` (`1984/api/ws`).

### Rationale
Removes an external reverse-proxy binary/service dependency on Windows and Ubuntu while preserving identical URLs, auth checks, and WebRTC/MSE live streaming behavior.

### Consequences
Requires implementing a lightweight async Tornado WebSocket client-server bridge (`tornado.websocket.websocket_connect`) and static asset handler with cache headers.

---

## [DECISION-003] Cross-Platform Multiprocessing (`spawn` on Windows, `forkserver` on POSIX)
**Date**: 2026-12-03
**Status**: Accepted

### Context
`viseron/helpers/child_process_context.py` hardcodes `forkserver`, and `process_watchdog.py` uses `os.setsid()`, `os.getpgid()`, `os.killpg()`, and `signal.SIGKILL`, all of which fail on Windows.

### Decision
Select `"spawn"` when `sys.platform == "win32"` and keep `"forkserver"` on POSIX. Replace POSIX process-group killing with a cross-platform `psutil` process-tree termination helper on Windows while retaining `os.killpg` on POSIX.

### Rationale
Viseron's `ChildProcessWork` architecture already enforces picklable payloads for `forkserver`, making `"spawn"` naturally compatible without rewriting worker interfaces.

### Consequences
Windows child process startup is slightly slower than Linux `forkserver`, and Windows `SharedMemory` handle lifetime must be verified under `spawn`.

---

*Last updated: 2026-12-03*
