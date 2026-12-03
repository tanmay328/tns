<!-- GSD Project Profile: TNS-SURVEILLANCE-NATIVE (Windows + Ubuntu Linux, Python + React/TS) -->

## TNS Surveillance Native Project Overrides

1. **Workspace & Dual-Repo Layout**: Root (`c:\Users\ACER\Desktop\tns`) owns GSD governance (`.gsd/`, `.agent/`, `.agents/`, `.gemini/`, `PROJECT_RULES.md`), branding assets (`assets/tns-logo.png`), `native/`, and `installers/`. `viseron/` holds the upstream `roflcoopter/viseron` source; commit GSD/installer/asset files at root and TNS backend/frontend code changes inside `viseron/`.
2. **Branding & Naming Parity (`TNS` Backend / `TNS Surveillance` Frontend)**:
   - **Frontend (`viseron/frontend/`)**: Software MUST be branded **"TNS Surveillance"** everywhere (page titles, `index.html`, `manifest.json`, header, drawer, login, onboarding, loading, error screens, footer) using the TNS logo from `assets/tns-logo.png` (replacing `viseron-logo.svg` and Viseron favicons/icons).
   - **Backend (`viseron/tns/` after Phase 1.1 rename)**: Replace `Viseron` / `viseron` with `TNS` / `tns` across package name, CLI entrypoint, `TNS` core class, logger names (`tns.*`), env vars (`TNS_*`), config/log/DB paths (`TNS`, `tns.log`, `.tns`, `tns` PostgreSQL DB), API/UI messages, MQTT/HA identifiers, and OS service names (`tns`).
3. **Zero-Docker Native Parity**: TNS must run natively on **Windows 10/11 (x64)** and **Ubuntu Linux (22.04/24.04)** without Docker, s6-overlay, or Nginx. Never introduce unguarded POSIX imports (`pwd`, `grp`, `fcntl`, `resource`), POSIX signals (`SIGHUP`, `SIGKILL`, `signal.pause()`), `os.setsid()`/`os.getpgid()`/`os.killpg()`, `forkserver`-only code, or hardcoded `/config`, `/tmp`, `/segments`, `/dev/` paths.
4. **Full Component & UI Parity**: Preserve and natively support all **25 backend components** (24 user-facing + `data_stream`) and 8 domains (graceful degradation if host hardware lacks an accelerator), and expose them visually in the **TNS Surveillance** Web UI (`Components` page via `/api/v1/components`). Serve built frontend assets and authenticated `/live` WS proxy natively from Tornado on port `8888`.
5. **Dual-Installer Sync**: Every dependency, service, env var, or binary change must update both `installers/windows/` and `installers/ubuntu/`.
6. **See also**: `.gemini/rules/viseron-native.md` for session enforcement.
# PROJECT_RULES.md — GSD Canonical Rules

> **Single Source of Truth** for the Get Shit Done methodology.
> 
> Model-agnostic. All adapters and extensions reference this file.

---

## Core Protocol

**SPEC → PLAN → EXECUTE → VERIFY → COMMIT**

1. **SPEC**: Define requirements in `.gsd/SPEC.md` until status is `FINALIZED`
2. **PLAN**: Decompose into phases in `.gsd/ROADMAP.md`, then detailed plans
3. **EXECUTE**: Implement with atomic commits per task
4. **VERIFY**: Prove completion with empirical evidence
5. **COMMIT**: One task = one commit, message format: `type(scope): description`

**Planning Lock**: No implementation code until SPEC.md contains "Status: FINALIZED".

---

## Proof Requirements

Every change requires verification evidence:

| Change Type | Required Proof |
|-------------|----------------|
| API endpoint | curl/HTTP response |
| UI change | Screenshot |
| Build/compile | Command output |
| Test | Test runner output |
| Config | Verification command |

**Never accept**: "It looks correct", "This should work", "I've done similar before".

**Always require**: Captured output, screenshot, or test result.

---

## Search-First Discipline

**Before reading any file completely:**

1. **Search first** — Use grep, ripgrep, or IDE search to find relevant snippets
2. **Evaluate snippets** — Determine if full file read is justified
3. **Targeted reads** — Only read specific line ranges when needed

**Benefits:**
- Reduces context pollution
- Faster understanding of large codebases
- Prevents reading irrelevant code

**Anti-pattern**: Reading entire files "to understand the context" without searching first.

---

## Delegation

**Rule:** Orchestrator workflows delegate the work and keep the routing.

Where `invoke_subagent` exists (Antigravity 2.0+), heavy work runs in a subagent with its own
context. The orchestrator reads compact results only.

| Work | Subagent |
|------|----------|
| Plan execution | `gsd-executor` (one per PLAN.md) |
| Plan authoring | `gsd-planner` |
| Phase verification | `gsd-verifier` |
| Mapping and research | `gsd-researcher` |
| Bug diagnosis | `gsd-debugger` |

**Non-negotiable:**
- A subagent inherits **no** conversation history — put every needed fact in its prompt
- Pass **paths**, never file contents
- Never re-read an artifact a subagent already summarized just to confirm it
- Where subagents are unavailable, say so out loud and degrade to one plan per session —
  never claim delegation that did not happen

Full protocol: `.agents/skills/subagent-delegation/SKILL.md`

---

## Wave Execution

Plans are grouped into **waves** based on dependencies:

| Wave | Characteristic | Execution |
|------|----------------|-----------|
| 1 | Foundation tasks, no dependencies | Run in parallel |
| 2 | Depends on Wave 1 | Wait for Wave 1, then parallel |
| 3 | Depends on Wave 2 | Wait for Wave 2, then parallel |

**Parallelism is real only with subagents.** A wave with multiple plans runs one
`gsd-executor` per plan in `branch` workspace mode (isolated git worktrees), merged when the
wave closes. Without subagents, a "wave" degrades to sequential execution in one context —
plan it as such.

**Wave Completion Protocol:**
1. All tasks in wave verified
2. State snapshot created
3. Commit all wave work
4. Update STATE.md with position

---

## State Snapshots

At the end of each wave or significant work block, create a state snapshot:

```markdown
## Wave N Summary

**Objective:** {what this wave aimed to accomplish}

**Changes:**
- {change 1}
- {change 2}

**Files Touched:**
- {file1}
- {file2}

**Verification:**
- {command}: {result}

**Risks/Debt:**
- {any concerns}

**Next Wave TODO:**
- {item 1}
- {item 2}
```

---

## Model Independence

**Absolute Rule**: No rule, workflow, or skill may require a specific model provider.

**Allowed:**
- Optional adapters with provider-specific enhancements
- Capability-based recommendations (e.g., "use a reasoning model for planning")
- Examples mentioning specific models as illustrations

**Forbidden:**
- Hard dependencies on provider features
- Breaking behavior when a specific model is unavailable
- Duplicating canonical rules in adapters

**Adapter Pattern:**
```
adapters/
├── CLAUDE.md    # Optional Claude enhancements
├── GEMINI.md    # Optional Gemini enhancements
└── GPT_OSS.md   # Optional GPT/OSS enhancements
```

Each adapter must begin with:
> "Everything in this file is optional. For canonical rules, see PROJECT_RULES.md."

---

## Commit Conventions

**Format:**
```
type(scope): description
```

**Types:**
| Type | Usage |
|------|-------|
| `feat` | New feature |
| `fix` | Bug fix |
| `docs` | Documentation only |
| `refactor` | Code restructure (no behavior change) |
| `test` | Adding/updating tests |
| `chore` | Maintenance, dependencies |

**Rules:**
- One task = one commit
- Verify before commit
- Scope = phase number for phase work (e.g., `feat(phase-1): ...`)
- **Confirm the commit landed** with `git log -1 --oneline` before starting the next task
- **Never `--allow-empty`** — a task with no tracked change is not complete, and git does not
  track directories

---

## Shell Discipline

**Rule:** one command per invocation. Never chain with `&&` or `||`.

The host shell is not knowable from inside a workflow. Windows PowerShell 5.1 rejects both
operators with a parse error, so `git add X && git commit -m "..."` does not partially run —
it does not run at all, while looking like it did.

| Do | Don't |
|----|-------|
| `git add -A` then `git commit -m "..."` as two calls | `git add -A && git commit -m "..."` |
| Read each command's output before the next | Assume success from absence of a visible error |
| Provide both PowerShell and Bash forms in workflows | Ship a bash-only example as "the" command |

**Why it matters:** a command that never ran produces no error the agent recognises. Work is
reported as done, the worktree is discarded, and the change is gone.

---

## Repository Structure

```
PROJECT_RULES.md          # ← This file (canonical rules)
GSD-STYLE.md              # Style and conventions

.agent/
└── workflows/            # Slash commands (/plan, /execute, etc.)

.agents/
├── agents/               # Subagent definitions (invoked via invoke_subagent)
└── skills/               # Agent specializations (Agent Skills standard)

.gemini/                  # Gemini-specific configuration
.gsd/                     # Project state and artifacts
├── SPEC.md               # Requirements (must be FINALIZED)
├── ROADMAP.md            # Phases and progress
├── STATE.md              # Session memory
├── templates/            # Document templates
└── examples/             # Usage examples

adapters/                 # Optional model-specific enhancements
docs/                     # Operational documentation
scripts/                  # Utility scripts
```

---

## Context Management

**Context Quality Thresholds:**

| Usage | Quality |
|-------|---------|
| 0-30% | **PEAK** — Comprehensive, thorough work |
| 30-50% | **GOOD** — Solid, confident output |
| 50-70% | **DEGRADING** — Efficiency mode |
| 70%+ | **POOR** — Rushed, incomplete |

**Context Hygiene Rules:**
- Keep plans under 50% context usage
- Fresh context for each plan execution — enforced by one `gsd-executor` subagent per plan,
  not by hoping the orchestrator stays tidy
- After 3 debugging failures → state dump → fresh session
- STATE.md = memory across sessions

---

## Token Efficiency Rules

**Goal:** Minimize token consumption while maintaining output quality.

### Loading Rules

| Action | Rule |
|--------|------|
| Before reading file | Search first (grep, ripgrep) |
| File >200 lines | Use outline, not full file |
| File already understood | Reference summary, don't reload |
| >5 files needed | Stop, reconsider approach |

### Budget Thresholds

| Usage | Action Required |
|-------|-----------------|
| 0-50% | Proceed normally |
| 50-70% | Switch to outline mode, compress context |
| 70%+ | State dump required, recommend fresh session |

### Compression Protocol

After understanding a file:
1. Create summary in STATE.md or task notes
2. Reference summary instead of re-reading
3. Only reload specific sections if needed

### Per-Wave Efficiency

- Start each wave with minimal context
- Load files just-in-time (when task requires)
- Compress/summarize before moving to next wave
- Document token usage in state snapshots (optional)

**Anti-patterns:**
- Loading files "just in case"
- Re-reading files already understood
- Full file reads when snippets suffice
- Ignoring budget warnings

---

## Quick Reference

```
Before coding    → SPEC.md must be FINALIZED
Before file read → Search first, then targeted read
After each task  → Commit + update STATE.md
After each wave  → State snapshot
After 3 failures → State dump + fresh session
Before "Done"    → Empirical proof captured
```

---

*GSD Methodology — Model-Agnostic Edition*
*Reference implementation for multi-LLM environments*
