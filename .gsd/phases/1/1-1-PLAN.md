---
phase: 1
plan: 1
wave: 1
depends_on: []
files_modified:
  - viseron/tns/
  - viseron/setup.py
  - viseron/pyproject.toml
  - viseron/tests/
  - viseron/scripts/
autonomous: true
must_haves:
  truths:
    - "Python package directory is viseron/tns/ and setup.py / pyproject.toml declare package name tns"
    - "All imports, core class Viseron -> TNS, signals VISERON_SIGNAL_* -> TNS_SIGNAL_*, env vars VISERON_* -> TNS_*, loggers, and test references use tns / TNS"
    - "Zero broken imports or syntax errors under ruff check tns tests"
  artifacts:
    - "viseron/tns/__init__.py and viseron/tns/__main__.py exist (viseron/viseron/ removed via git mv)"
    - "viseron/setup.py and viseron/pyproject.toml reference tns"
---

# Plan 1.1: Backend Rebrand (viseron -> tns / TNS)

## Objective
Rename the Python backend package, core symbols, environment variables, logger namespaces, database/storage identifiers, and test references from `viseron` / `Viseron` / `VISERON_` to `tns` / `TNS` / `TNS_` inside `viseron/` before cross-platform portability changes are layered on top.

## Context
Load these files for context:
- `.gsd/SPEC.md`
- `.gsd/DECISIONS.md` (`DECISION-004`)
- `.gsd/phases/1/RESEARCH.md`
- `viseron/setup.py`
- `viseron/pyproject.toml`

## Tasks

<task type="auto">
  <name>Rename Python package directory and update packaging metadata</name>
  <files>
    viseron/tns/
    viseron/setup.py
    viseron/pyproject.toml
    viseron/.mypy.ini
    viseron/.pylintrc
    viseron/tox.ini
  </files>
  <action>
    Inside `viseron/`:
    1. Rename `viseron/viseron/` to `viseron/tns/` using `git mv viseron tns` so git tracks file renames cleanly.
    2. Update `setup.py` (`name="tns"`, `description="TNS - Self-hosted, local only NVR with object detection"`, `packages=["tns"]`).
    3. Update `pyproject.toml` (`src = ["tns", "tests", "scripts"]`, `include = ["tns/**/*.py", ...]`, `known-first-party = ["tns", "tests", "manager"]`), plus `.mypy.ini`, `.pylintrc`, `.coveragerc`, and `tox.ini` module references from `viseron` to `tns`.

    AVOID: Deleting and recreating files manually without `git mv` because git rename history would be lost.
    AVOID: Renaming the outer repository folder `c:\Users\ACER\Desktop\tns\viseron` right now because root `.gitignore` expects it; only rename the Python package inside it (`viseron/tns/`).
  </action>
  <verify>python -c "import os; assert os.path.isdir('viseron/tns') and not os.path.exists('viseron/viseron'); print('OK')"</verify>
  <done>`viseron/tns/` exists with intact module tree and `setup.py` / `pyproject.toml` point to `tns`.</done>
</task>

<task type="auto">
  <name>Rebrand backend imports, classes, env vars, loggers, and identifiers to TNS</name>
  <files>
    viseron/tns/
    viseron/scripts/
  </files>
  <action>
    Perform a structured, token-safe codebase refactor across `viseron/tns/` and `viseron/scripts/` (via a deterministic Python refactoring script run once and deleted, or AST/word-boundary replacements):
    1. Replace package imports `from viseron` / `import viseron` -> `from tns` / `import tns` (and string module paths like `"viseron.helpers.child_process_preload"` -> `"tns.helpers.child_process_preload"`).
    2. Rename core identifiers: `Viseron` class -> `TNS`, `ViseronError` -> `TNSError`, `ViseronConfig` -> `TNSConfig` (if present), `VISERON_SIGNAL_*` -> `TNS_SIGNAL_*`, `VISERON_LOG_PATH` -> `TNS_LOG_PATH`, `VISERON_*` env vars -> `TNS_*`, `.viseron` storage folder -> `.tns`, `viseron.log` -> `tns.log`, logger prefixes `viseron.` -> `tns.`, `viseron_` process name prefixes -> `tns_`, and user-facing strings `"Viseron"` -> `"TNS"`.
    3. Update Alembic/PostgreSQL references (`viseron` DB name/descriptions -> `tns`) and MQTT/Home Assistant manufacturer/origin strings (`Viseron` -> `TNS`).

    AVOID: Blind substring replacement inside external URLs or third-party identifiers (e.g. don't corrupt upstream git links if kept in comments, or Python keywords). Verify with Python `ast.parse` on every `.py` file after replacement!
  </action>
  <verify>python -c "import ast, glob; [ast.parse(open(f, encoding='utf-8').read()) for f in glob.glob('viseron/tns/**/*.py', recursive=True)]; print('AST OK')"</verify>
  <done>All `.py` files in `viseron/tns/` parse cleanly with `ast.parse` and zero `from viseron` / `import viseron` statements remain.</done>
</task>

<task type="auto">
  <name>Update test suite imports and fixtures to tns / TNS</name>
  <files>
    viseron/tests/
  </files>
  <action>
    Update all test files, `conftest.py`, mocks, and patch paths (`patch("viseron...")` -> `patch("tns...")`, `from viseron...` -> `from tns...`, `Viseron` -> `TNS`, `VISERON_*` -> `TNS_*`) across `viseron/tests/`.
    Verify zero remaining `viseron` package references in `viseron/tns/` and `viseron/tests/` via `git grep`, and run `ast.parse` across all `viseron/tests/**/*.py`.

    AVOID: Leaving stale string-based `mock.patch("viseron...")` targets, which silently fail or patch non-existent modules.
  </action>
  <verify>git -C viseron grep -n -E "(from|import) viseron|patch\([\"']viseron" -- tns/ tests/</verify>
  <done>`git grep` returns zero matches for old `viseron` imports or patch targets in `tns/` and `tests/`, and all test files parse cleanly.</done>
</task>

## Must-Haves
- [ ] `viseron/tns/` package exists and `viseron/viseron/` is gone
- [ ] `pyproject.toml`, `setup.py`, `tns/`, `scripts/`, and `tests/` reference `tns` / `TNS` consistently
- [ ] Zero syntax errors (`ast.parse`) and zero stale `viseron` imports or `mock.patch("viseron...")` targets

## Success Criteria
- [ ] All tasks verified passing
- [ ] Must-haves confirmed
- [ ] Ready for Wave 2 (Plans 1.2 and 1.3)
