# GSD Methodology — Mission Control Rules

> **Canonical Sources:** [`PROJECT_RULES.md`](PROJECT_RULES.md) · [`.agents/rules/viseron-native.md`](.agents/rules/viseron-native.md) · [`.gsd/STATE.md`](.gsd/STATE.md)

## Mandatory Session Start & GSD Utilization

Before editing code, configuring the environment, or planning work in this workspace:
1. Read `.gsd/STATE.md` to stay aligned with current phase, decisions, and blockers.
2. Read the host OS platform guide:
   - **Linux:** `.gsd/LINUX_GUIDE.md` and `.gsd/LINUX_VERIFICATION.md`
   - **Windows:** `.gsd/WINDOWS_GUIDE.md`
   - **Cross-platform / Phase 6:** Read both OS guides plus `.gsd/LINUX_VERIFICATION.md`.
3. Utilize the repo's GSD skills (`.agents/skills/` — e.g., `/plan`, `/execute`, `/verify`, `/map`, `/debug`, `/progress`, `/resume`, `/pause`, `/research-phase`) and subagents (`.agents/agents/` — `gsd-planner`, `gsd-executor`, `gsd-verifier`, `gsd-researcher`, `gsd-debugger`).
4. Enforce **Section 6 (Commercial VMS / Zero-Hardcoding & Component Isolation)** of `.agents/rules/viseron-native.md` on every task: zero camera/vendor/IP/path hardcoding, dynamic `0`/`1`/`N` hot add/remove lifecycle safety, per-camera fault isolation, and zero conflicts with preexisting or future user-enabled components.

---

## Project-Specific Rules (Auto-Included)

@[viseron-native](.agents/rules/viseron-native.md)

---

## Quick Reference

```text
Before coding    -> Check SPEC.md is FINALIZED & read STATE.md + OS guide
Before file read -> Search first, then targeted read
Shell commands   -> Never chain with && or || (PowerShell 5.1)
Before "Done"    -> Empirical proof + OS guides synced
```
