---
name: complete-milestone
description: Mark current milestone as complete and archive
---

# /complete-milestone Workflow

<objective>
Finalize the current milestone, archive documentation, and prepare for next milestone.
</objective>

<process>

## 1. Verify All Phases Complete

**PowerShell:**
```powershell
# Check ROADMAP.md for incomplete phases
Select-String -Path ".gsd/ROADMAP.md" -Encoding UTF8 -Pattern "^\| [0-9.]+ \|" | Where-Object { $_.Line -notmatch "✅" }
```

**Bash:**
```bash
# Check ROADMAP.md for incomplete phases
grep -E "^\| [0-9.]+ \|" ".gsd/ROADMAP.md" | grep -v "✅"
```

**If incomplete phases found:**
```
⚠️ Cannot complete milestone — {N} phases incomplete

Run /progress to see status.
```

---

## 2. Run Final Verification

Verify all must-haves from ROADMAP.md:
- Run verification commands
- Capture evidence
- Create VERIFICATION.md if not exists

---

## 3. Generate Milestone Summary

Create `.gsd/milestones/{name}-SUMMARY.md`:

```markdown
# Milestone: {name}

## Completed: {date}

## Deliverables
- ✅ {must-have 1}
- ✅ {must-have 2}

## Phases Completed
1. Phase 1: {name} — {date}
2. Phase 2: {name} — {date}
...

## Metrics
- Total commits: {N}
- Files changed: {M}
- Duration: {days}

## Lessons Learned
{Auto-extract from DECISIONS.md and JOURNAL.md}
```

---

## 4. Archive Current State

**PowerShell:**
```powershell
# Create milestone archive
New-Item -ItemType Directory -Force ".gsd/milestones/{name}"

# Move phase-specific files
Move-Item ".gsd/phases/*" ".gsd/milestones/{name}/"

# Archive decisions and journal (prevent monolithic growth across milestones)
if (Test-Path ".gsd/DECISIONS.md") {
    Copy-Item ".gsd/DECISIONS.md" ".gsd/milestones/{name}/DECISIONS.md"
}
if (Test-Path ".gsd/JOURNAL.md") {
    Copy-Item ".gsd/JOURNAL.md" ".gsd/milestones/{name}/JOURNAL.md"
}
```

**Bash:**
```bash
# Create milestone archive
mkdir -p ".gsd/milestones/{name}"

# Move phase-specific files
mv .gsd/phases/* ".gsd/milestones/{name}/"

# Archive decisions and journal (prevent monolithic growth across milestones)
[ -f ".gsd/DECISIONS.md" ] && cp ".gsd/DECISIONS.md" ".gsd/milestones/{name}/DECISIONS.md"
[ -f ".gsd/JOURNAL.md" ] && cp ".gsd/JOURNAL.md" ".gsd/milestones/{name}/JOURNAL.md"
```

---

## 5. Reset for Next Milestone

**Show the user what will be emptied and wait for their OK** before clearing any file in this step.

Clear ROADMAP.md phases section (keep header).
Replace **Now** and **Next steps** in STATE.md.

**Reset DECISIONS.md** — replace contents with a fresh header referencing the archive:

```markdown
# Decisions

> Previous milestone decisions archived in `.gsd/milestones/{name}/DECISIONS.md`

---
```

**Reset JOURNAL.md** — replace contents with a fresh header:

```markdown
# Journal

> Previous milestone journal archived in `.gsd/milestones/{name}/JOURNAL.md`

---
```

---

## 5c. Refresh Architecture

Correct `.gsd/ARCHITECTURE.md` where the codebase changed in the milestone. Keep its structure:

1. **Scan the project** — identify new components, removed modules, changed dependencies
2. **Update the architecture diagram** — reflect structural changes from this milestone
3. **Update STACK.md** — refresh technology and dependency information
4. **Keep it lean** — remove details about components that no longer exist; summarize, don't accumulate

> This prevents ARCHITECTURE.md from becoming stale or bloated across milestones (addresses the issue where architecture only updates via `/map`).

---

## 5d. Update Requirements

If `.gsd/REQUIREMENTS.md` exists, archive a copy to `.gsd/milestones/{name}/REQUIREMENTS.md`. It carries no status; status is in the ROADMAP Progress table.

---

## 6. Commit and Tag

**Only if the user asked for a commit.** Otherwise skip this step and leave the changes in the working tree. Stage the files you changed by name, never everything.

```bash
git add {files you changed}
git commit -m "docs: complete milestone {name}"
git tag -a "{name}" -m "Milestone {name} complete"
```

---

## 7. Celebrate

```
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
 GSD ► MILESTONE COMPLETE 🎉
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

{name}

Phases: {N} completed
Tag: {name}

───────────────────────────────────────────────────────

▶ NEXT

/new-milestone — Start next milestone
/audit-milestone {name} — Review this milestone

───────────────────────────────────────────────────────
```

</process>
