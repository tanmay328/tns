---
name: pause
description: Context hygiene — dump state for clean session handoff
---

# /pause Workflow

<objective>
Safely pause work with complete state preservation for session handoff.
</objective>

<when_to_use>
- Ending a work session
- Context getting heavy (many failed attempts)
- Switching to a different task
- Before taking a break
- After 3+ debugging failures (Context Hygiene rule)
</when_to_use>

<process>

## 1. Capture Current State

Replace the sections of `.gsd/STATE.md` that changed. Never add a session summary or a second copy of a section; history goes to `.gsd/JOURNAL.md`. Limit: 10 KB (`npm run docs:check`).

Sections: **Now**, **Blockers**, **Owed checks**, **Open questions**, **Next steps**. Remove what is no longer true.

Approaches that failed go to `.gsd/DEBUG.md`, decisions to `.gsd/DECISIONS.md`.

---

## 2. Add Journal Entry

Create entry in `.gsd/JOURNAL.md`:

```markdown
## Session: {YYYY-MM-DD HH:MM}

### Objective
{What this session was trying to accomplish}

### Accomplished
- {Item 1}
- {Item 2}

### Verification
- [x] {What was verified}
- [ ] {What still needs verification}

### Paused Because
{Reason for pausing}

### Handoff Notes
{Critical info for resuming}
```

---

## 3. Commit State

**Only if the user asked for a commit.** Otherwise skip this step and leave the changes in the working tree. Stage the files you changed by name, never everything.

```bash
git add .gsd/STATE.md .gsd/JOURNAL.md
git commit -m "docs: pause session - {brief reason}"
```

---

## 4. Display Handoff

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 GSD ► SESSION PAUSED ⏸
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

State saved to:
• .gsd/STATE.md
• .gsd/JOURNAL.md

───────────────────────────────────────────────────────

To resume later:

/resume

───────────────────────────────────────────────────────

💡 Fresh context = fresh perspective
   The struggles end here. Next session starts clean.

───────────────────────────────────────────────────────
```

</process>

<context_hygiene>
If pausing due to debugging failures:

1. Be explicit about what failed
2. Document exact error messages
3. List files that were touched
4. State your hypothesis clearly
5. Suggest what to try next (different approach)

A fresh context often immediately sees solutions that a polluted context missed.
</context_hygiene>

<proactive_state_save>
## Proactive Auto-Save (Session Limit Protection)

**Problem:** If a session hard-terminates (usage/context limit), `/pause` becomes unreachable.

**Solution:** The agent should auto-save state BEFORE limits are hit.

### When to Auto-Save

| Trigger | Action |
|---------|--------|
| Context usage reaches ~50-70% | Bring `.gsd/STATE.md` up to date |
| 3-strike debugging rule fires | Save state dump BEFORE recommending `/pause` |
| Extended session detected | Periodic state checkpoints to `.gsd/STATE.md` |

### Auto-Save Protocol

1. **Detect** context health warning signals (see context-health-monitor skill)
2. **Write** current state to `.gsd/STATE.md` immediately
3. **Then** inform the user and recommend `/pause`
4. If session terminates unexpectedly, state is already saved

### Minimum Auto-Save Content

The **Now** and **Next steps** sections of `.gsd/STATE.md`, replaced with the current phase, task, last action and next step. Do not add an "Auto-Save" block.

**Key principle:** Save first, recommend second. Never rely on the user being able to issue `/pause`.
</proactive_state_save>
