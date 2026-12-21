<!-- GSD Project Profile: TNS-SURVEILLANCE-NATIVE (Windows + Ubuntu Linux, Python + React/TS) -->

# PROJECT_RULES.md — TNS Surveillance Canonical Rules

> **Model-agnostic workflow rules.** TNS-specific technical, cross-platform, and commercial VMS rules live in [`.agents/rules/viseron-native.md`](.agents/rules/viseron-native.md) (single source of truth).

## TNS Surveillance Project Overrides

1. **Unified Repository (`[DECISION-008]`)**: Single Git repository at the workspace root (`tanmay328/tns`). Root tracks `.gsd/`, rule files, `assets/`, `scripts/`, and all backend/frontend code under `viseron/`.
2. **Branding & Naming**: Frontend display name is **"TNS Surveillance"** (`assets/tns-logo.png`); backend package is `tns` / `TNS` (`viseron/tns/`). Never reintroduce `Viseron` / `viseron` in new user-facing copy, defaults, or paths.
3. **Zero-Docker Native Parity**: Runs natively on Windows 10/11 (x64) and Ubuntu 22.04/24.04 without Docker, s6-overlay, or Nginx. Guard POSIX APIs with `sys.platform == "win32"`.
4. **Full Component & UI Parity**: Preserve and natively support all **25 backend components** (24 user-facing + `data_stream`) and **8 domains** with graceful degradation when optional hardware/packages are absent. Native Tornado serves built frontend assets and `/live` WS proxy on port `8888`.
5. **Installer Sync (Phase 6+)**: Once `installers/windows/` and `installers/ubuntu/` (or Electron packaging configs) exist, keep both in sync for dependency/service changes.
6. **Commercial VMS / Zero-Hardcoding & Component Isolation**: Commercial VMS/NVR standard (CP Plus, Hikvision, Dahua, Axis). Never hardcode camera IDs, names, channel counts, IPs, URLs, credentials, vendor quirks, or developer-machine paths. Handle `0`/`1`/`N` cameras with safe hot add/remove, per-camera fault isolation, clean-install portability, and zero conflicts with preexisting or future user-enabled components (full spec: `.agents/rules/viseron-native.md` Section 6).

---

## Core Protocol

**SPEC -> PLAN -> EXECUTE -> VERIFY -> COMMIT**

- Check `.gsd/SPEC.md` (`Status: FINALIZED`) and `.gsd/STATE.md` before coding.
- Only commit to Git when explicitly requested by the user (`type(scope): description`, verify with `git log -1 --oneline`, never `--allow-empty`).

## Proof Requirements

Every change requires empirical evidence before marking done — never assume correctness:

| Change Type | Required Proof |
|-------------|----------------|
| API endpoint | HTTP/test response |
| UI change | Screenshot / Vitest + build output |
| Build/compile | Command output |
| Test | Test runner output |
| Config / Rules | Verification command output |

## Search-First Discipline

1. Search first (`Select-String` / grep / ripgrep) before reading large files.
2. Read targeted line ranges instead of loading whole files blindly.
3. Prefer concise summaries in `.gsd/STATE.md` over re-reading unchanged files.

## Shell Discipline

- **One command per invocation.** Never chain with `&&` or `||` (Windows PowerShell 5.1 rejects both operators with a parse error).
- Read each command's output before running the next.

## Delegation

- For large multi-plan execution, planning, verification, research, or clean-context debugging, delegate to `.agents/agents/` (`gsd-executor`, `gsd-planner`, `gsd-verifier`, `gsd-researcher`, `gsd-debugger`) with paths (not full file dumps).
- Protocol: `.agents/skills/subagent-delegation/SKILL.md`.

## Key Repository Layout

```text
AGENTS.md                 # Universal cross-IDE entry point
GEMINI.md                 # Antigravity entry point (auto-includes .agents/rules/viseron-native.md)
CLAUDE.md                 # Claude Code entry point
PROJECT_RULES.md          # This file (canonical workflow rules)
.agents/
├── rules/viseron-native.md  # Single source of truth for TNS technical & VMS rules
├── agents/                  # GSD subagent definitions
└── skills/                  # GSD skills & workflows
.cursor/rules/            # Cursor alwaysApply rule
.github/                  # GitHub Copilot instructions
.gsd/                     # SPEC, ROADMAP, STATE, DECISIONS, OS guides, DEBUG
scripts/                  # Dev & setup scripts
assets/                   # TNS brand assets
viseron/                  # TNS backend (tns/), frontend (frontend/src/), tests/
```
