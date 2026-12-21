# GitHub Copilot Instructions — TNS Surveillance

> **Canonical Sources:** [`AGENTS.md`](../AGENTS.md) · [`PROJECT_RULES.md`](../PROJECT_RULES.md) · [`.agents/rules/viseron-native.md`](../.agents/rules/viseron-native.md) · [`.gsd/STATE.md`](../.gsd/STATE.md)

Before making changes, check `.gsd/STATE.md` and the host OS platform guide (`.gsd/WINDOWS_GUIDE.md` on Windows, `.gsd/LINUX_GUIDE.md` + `.gsd/LINUX_VERIFICATION.md` on Linux; both for cross-platform work).

## Non-Negotiable Rule: Commercial VMS / Zero-Hardcoding & Component Isolation

TNS Surveillance is **commercial, production-grade VMS/NVR software** (CP Plus, Hikvision, Dahua, Axis standard). Every change MUST comply with `.agents/rules/viseron-native.md` Section 6:

1. **Zero Hardcoding:** Never hardcode camera IDs, display names, channel numbers, fixed channel counts, IPs, subnets, RTSP/HTTP URLs, credentials, vendor quirks as global logic, or local machine paths. Drive behavior from config, discovery, and registries; isolate vendor presets with generic fallbacks.
2. **Dynamic `0` / `1` / `N` Lifecycle:** Handle `0`, `1`, or arbitrary `N` cameras cleanly across backend, storage, `go2rtc`, watchers, DB, and UI. Support runtime hot-add, edit, disable, retry, and remove without restarts, leaks, or impacting other cameras.
3. **Fault Isolation:** One failing, offline, or slow camera must never crash the server, stall healthy cameras, or block startup/shutdown.
4. **Strict Component Isolation:** Never conflict with, overwrite, break, or assume enabled/disabled state for any of the 25 backend components, 8 domains, optional accelerators, or future user-enabled components. Use opt-in defaults, capability checks, namespaced keys/paths, and graceful degradation.
5. **Clean-Install Portability:** Fresh Windows/Ubuntu installs must boot cleanly with zero pre-populated cameras, sensible empty states, validated input, and safe migrations.

Also follow: no `&&`/`||` shell chaining (PowerShell 5.1), TNS / "TNS Surveillance" branding, cross-platform native parity (zero Docker/s6/Nginx), and update both `.gsd/LINUX_GUIDE.md` and `.gsd/WINDOWS_GUIDE.md` on every change.
