# Roadmap Template

Template for `.gsd/ROADMAP.md` — phase structure and progress tracking.

---

## File Template

```markdown
---
milestone: {name}
version: {semantic version}
updated: [ISO timestamp]
---

# Roadmap

> **Current Phase:** {N} - {name}

## Must-Haves (from SPEC)

- [ ] {Must-have 1}
- [ ] {Must-have 2}
- [ ] {Must-have 3}

---

## Phases

### Phase 1: {Foundation}
**Objective:** {What this phase delivers}
**Requirements:** REQ-01, REQ-02

**Plans:**
- [ ] Plan 1.1: {name}
- [ ] Plan 1.2: {name}

---

### Phase 2: {Core Feature}
**Objective:** {What this phase delivers}
**Depends on:** Phase 1

**Plans:**
- [ ] Plan 2.1: {name}
- [ ] Plan 2.2: {name}

---

### Phase 3: {Integration}
**Objective:** {What this phase delivers}
**Depends on:** Phase 2

---

### Phase 4: {Polish/Launch}
**Objective:** {Final touches and deployment}
**Depends on:** Phase 3

---

## Progress

| Phase | Status | Started | Completed | Notes |
|---|---|---|---|---|
| 1 | ⬜ | — | — | |
| 2 | ⬜ | — | — | |
| 3 | ⬜ | — | — | |
| 4 | ⬜ | — | — | |
```

---

## Status Icons

- ⬜ Not Started
- 🔄 In Progress
- ✅ Complete
- ⏸️ Paused
- ❌ Blocked

## Guidelines

- 3-5 phases per milestone
- Each phase has clear deliverable
- Dependencies flow forward
- Phase status lives only in the Progress table
