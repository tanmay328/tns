# AGENTS.md — TNS Surveillance Agent Instructions

> **Universal Cross-IDE Entry Point** (read automatically by Antigravity, Codex, Cursor, Windsurf, Cline, Zed, OpenCode, and compatible coding agents).
> **Canonical Sources:** [`PROJECT_RULES.md`](PROJECT_RULES.md) · [`.agents/rules/viseron-native.md`](.agents/rules/viseron-native.md) · [`.gsd/STATE.md`](.gsd/STATE.md)

## Mandatory Session Start (Before Any Task)

1. Read `.gsd/STATE.md` for active phase, decisions, and blockers.
2. Read the host OS platform guide:
   - **Windows:** `.gsd/WINDOWS_GUIDE.md`
   - **Linux:** `.gsd/LINUX_GUIDE.md` (and `.gsd/LINUX_VERIFICATION.md` before running tests or packaging)
   - **Cross-platform / Phase 6:** read both OS guides plus `.gsd/LINUX_VERIFICATION.md`.
3. Follow `.agents/rules/viseron-native.md` and `PROJECT_RULES.md` strictly.

## Non-Negotiable Rule: Commercial VMS / Zero-Hardcoding & Component Isolation

TNS Surveillance is **commercial, production-grade VMS/NVR software** (CP Plus, Hikvision, Dahua, Axis standard). Every change MUST follow these rules (full spec: `.agents/rules/viseron-native.md` Section 6):

1. **Zero Hardcoding:** Never hardcode camera IDs, display names, channel numbers, fixed channel counts (e.g. `1`/`4`/`16`/`32`), IP addresses, subnets, RTSP/HTTP URLs, credentials, vendor quirks as global logic, or developer-machine paths in code, defaults, migrations, UI, or installers. Put vendor-specific handling inside explicit presets/adapters with generic fallbacks. Use synthetic/mock fixtures in tests.
2. **Dynamic `0` / `1` / `N` Camera Lifecycle:** Every backend loop, worker, API, storage path, `go2rtc` stream, file watcher, cache, DB query, and UI view MUST handle `0`, `1`, or arbitrary `N` cameras cleanly. Hot-adding, editing, disabling, retrying, or removing any camera/NVR at runtime must not require a restart, leak resources, or disrupt other cameras.
3. **Fault Isolation:** One offline, slow, misconfigured, or unsupported camera must fail gracefully on its own and never crash the server, stall healthy cameras, or block startup/shutdown.
4. **Strict Component Isolation:** Never break, overwrite, conflict with, or assume the presence/absence of any of the 25 backend components, 8 domains, optional accelerators, or future user-enabled components. Use opt-in defaults, capability/registry checks, namespaced keys/paths, and graceful degradation when dependencies/hardware are absent.
5. **Clean-Install Portability:** Fresh installs on any customer Windows or Ubuntu machine must boot cleanly with zero pre-populated cameras, clear empty states, validated input, and backward-compatible migrations.

**Pre-Completion Check:** Confirm no hardcoded camera/vendor/IP/path/count assumptions, safe `0`/`1`/`N` hot add/remove, per-camera fault isolation, zero component conflicts, and clean-install portability before marking any task done.

## Core Project Constraints (Quick Summary)

- **Shell:** Run separate commands; never chain with `&&` or `||` (Windows PowerShell 5.1 compatibility).
- **Branding:** Frontend display name **"TNS Surveillance"**; backend package `tns` / `TNS` (never reintroduce `Viseron` / `viseron` in new copy or defaults).
- **Native Only:** Zero Docker, s6, or Nginx assumptions; cross-platform Windows + Ubuntu (`sys.platform == "win32"` guards for POSIX APIs).
- **OS Guides Sync:** Update **both** `.gsd/LINUX_GUIDE.md` (Section 8) and `.gsd/WINDOWS_GUIDE.md` (Section 7) in the same turn/commit for every change.
