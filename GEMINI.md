# GSD Methodology — Mission Control Rules

> **Get Shit Done**: A spec-driven, context-engineered development methodology.
> 
> These rules enforce disciplined, high-quality autonomous development.

---

## Canonical Rules

**All canonical rules are in [PROJECT_RULES.md](PROJECT_RULES.md) and [.agents/rules/viseron-native.md](.agents/rules/viseron-native.md).**

This file provides Antigravity integration for the **TNS Surveillance (Native Windows & Ubuntu Linux)** project. For the complete methodology, TNS branding rules, and cross-platform engineering rules, see [PROJECT_RULES.md](PROJECT_RULES.md).

### Mandatory Session Start & GSD Utilization

Before editing code, configuring the environment, or planning work in this workspace:
1. Read `.gsd/STATE.md` and `.gsd/POST_PHASE_5_CHANGES.md` to stay aligned with current phase, decisions, and recent changes.
2. Read the host OS platform guide:
   - **Linux:** `.gsd/LINUX_GUIDE.md` and `.gsd/LINUX_VERIFICATION.md`
   - **Windows:** `.gsd/WINDOWS_GUIDE.md`
   - **Cross-platform / Phase 6:** Read both OS guides plus `.gsd/LINUX_VERIFICATION.md`.
3. Utilize the repo's built-in GSD skills (`.agents/skills/` — e.g., `/plan`, `/execute`, `/verify`, `/map`, `/debug`, `/progress`, `/resume`, `/pause`, `/research-phase`) and GSD subagents (`.agents/agents/` — `gsd-planner`, `gsd-executor`, `gsd-verifier`, `gsd-researcher`, `gsd-debugger`).

---

## Project-Specific Rules (Auto-Included)

@[viseron-native](.agents/rules/viseron-native.md)

---

## Core Principles

1. **Plan Before You Build** — No code without specification
2. **State Is Sacred** — Every action updates persistent memory
3. **Context Is Limited** — Prevent degradation through hygiene
4. **Verify Empirically** — No "trust me, it works"

---

## Quick Reference

```
Before coding    → Check SPEC.md is FINALIZED
Before file read → Search first, then targeted read
After each task  → Update STATE.md
After 3 failures → State dump + fresh session
Before "Done"    → Empirical proof captured
```

---

## Workflow Integration

These rules integrate with the GSD workflows (available as skills in `.agents/skills/` and legacy workflows in `.agent/workflows/`):

| Workflow | Rules Enforced |
|----------|----------------|
| `/map` | Updates ARCHITECTURE.md, STACK.md |
| `/plan` | Enforces Planning Lock, creates ROADMAP |
| `/execute` | Enforces State Persistence after each task |
| `/verify` | Enforces Empirical Validation |
| `/pause` | Triggers Context Hygiene state dump |
| `/resume` | Loads state from STATE.md |

---

## Gemini-Specific Tips

For Gemini-specific enhancements, see [adapters/GEMINI.md](adapters/GEMINI.md).

Key recommendations:
- **Flash** for quick iterations and simple edits
- **Pro** for complex planning and analysis
- Large context is available but **search-first** still applies

---

*GSD Methodology adapted for Google Antigravity*
*Canonical rules: [PROJECT_RULES.md](PROJECT_RULES.md)*
*Source: https://github.com/glittercowboy/get-shit-done*
