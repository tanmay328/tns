# GSD Methodology — Mission Control Rules

> **Single canonical source:** [`CLAUDE.md`](CLAUDE.md) holds all TNS engineering rules (Commercial VMS / Zero-Hardcoding & Component-Isolation, hard conventions, native cross-platform invariants). Architecture + "where to change X": [`.gsd/ARCHITECTURE.md`](.gsd/ARCHITECTURE.md). Active phase/blockers: [`.gsd/STATE.md`](.gsd/STATE.md).

## Mandatory Session Start & GSD Utilization

Before editing code, configuring the environment, or planning work in this workspace:
1. Read [`CLAUDE.md`](CLAUDE.md) — the canonical, non-negotiable TNS rules.
2. Read `.gsd/STATE.md` for current phase, decisions, and blockers.
3. Read the host OS platform guide **only when the task needs it** (setup/bootstrap, packaging, dependencies, OS-specific behavior, ports/paths, or debugging) — a routine code edit does not require it, since the essentials are in `CLAUDE.md`:
   - **Linux:** `.gsd/LINUX_GUIDE.md` and `.gsd/LINUX_VERIFICATION.md`
   - **Windows:** `.gsd/WINDOWS_GUIDE.md`
   - **Cross-platform / Phase 6:** read both OS guides plus `.gsd/LINUX_VERIFICATION.md`.
   - You must still append a change-history entry to both guides for every runtime/code change (then run `npm run changelog:rotate`).
4. Use the repo's GSD skills (`.agents/skills/` — e.g. `/plan`, `/execute`, `/verify`, `/map`, `/debug`, `/progress`, `/resume`, `/pause`, `/research-phase`) and subagents (`.agents/agents/` — `gsd-planner`, `gsd-executor`, `gsd-verifier`, `gsd-researcher`, `gsd-debugger`).
5. Enforce the **Commercial VMS / Zero-Hardcoding & Component-Isolation** rules in `CLAUDE.md` on every task: zero camera/vendor/IP/path hardcoding, dynamic `0`/`1`/`N` hot add/remove lifecycle safety, per-camera fault isolation, and zero conflicts with preexisting or future user-enabled components.

---

## Quick Reference

```text
Before coding    -> Read CLAUDE.md + .gsd/STATE.md + host OS guide
Before file read -> Search first, then targeted read
Shell commands   -> Never chain with && or || (PowerShell 5.1)
Before "Done"    -> Empirical proof + both OS guides synced
```
