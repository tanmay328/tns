# Requirements Template

Template for `.gsd/REQUIREMENTS.md` — formal requirements tracking with traceability.

---

## File Template

```markdown
---
milestone: {name}
updated: [ISO timestamp]
---

# Requirements

## Overview

Requirements derived from SPEC.md for traceability and coverage tracking.

---

## Functional Requirements

| ID | Requirement | Source | Phase |
|----|-------------|--------|-------|
| REQ-01 | {requirement description} | SPEC Goal 1 | 1 |
| REQ-02 | {requirement description} | SPEC Goal 1 | 1 |
| REQ-03 | {requirement description} | SPEC Goal 2 | 2 |
| REQ-04 | {requirement description} | SPEC Goal 2 | 2 |
| REQ-05 | {requirement description} | SPEC Goal 3 | 3 |

---

## Non-Functional Requirements

| ID | Requirement | Category | Phase |
|----|-------------|----------|-------|
| NFR-01 | Response time < 200ms | Performance | 4 |
| NFR-02 | Mobile responsive | UX | All |
| NFR-03 | 99% uptime | Reliability | 4 |

---

## Constraints

| ID | Constraint | Source | Impact |
|----|------------|--------|--------|
| CON-01 | {constraint} | SPEC | {affected areas} |
| CON-02 | {constraint} | Technical | {affected areas} |

---

## Traceability Matrix

| Requirement | Plans | Tests |
|-------------|-------|-------|
| REQ-01 | 1.1, 1.2 | TC-01 |
| REQ-02 | 1.2 | TC-02, TC-03 |
| REQ-03 | 2.1 | TC-04 |

> Status is in the Progress table of `ROADMAP.md`, not here.
```

---

## Guidelines

**Requirement IDs:**
- REQ-XX: Functional requirements
- NFR-XX: Non-functional requirements
- CON-XX: Constraints

**Good requirements are:**
- Testable
- Specific
- Traceable to SPEC goals

**Update when:**
- Scope changes (add/defer requirements)
