# TNS Surveillance Native — Project Rules

> Canonical methodology lives in [PROJECT_RULES.md](../../PROJECT_RULES.md). These rules bind all agent sessions working on the **TNS Surveillance** project.

## 1. Repository & GSD Discipline
- Follow **SPEC -> PLAN -> EXECUTE -> VERIFY -> COMMIT** strictly.
- Before modifying code, verify `.gsd/SPEC.md` is `FINALIZED` and check `.gsd/STATE.md` for active phase, blockers, and decisions.
- Commit `.gsd/`, `PROJECT_RULES.md`, `.gemini/`, `assets/`, `native/`, and `installers/` changes in the workspace root git repository, and commit backend/frontend source edits inside `viseron/`.
- Always run separate shell commands (never chain with `&&` or `||` — Windows PowerShell 5.1 compatibility).

## 2. Branding & Naming Rules
- **Frontend:** Display name is **"TNS Surveillance"** everywhere; brand logo comes from `assets/tns-logo.png` (converted/scaled into SVG/PNG/ICO assets replacing `viseron-logo.svg` and Viseron icons).
- **Backend:** Replace `Viseron` / `viseron` with `TNS` / `tns` across Python package (`viseron/tns/`), symbols (`TNS` class, `TNS_SIGNAL_*`, `TNS_*` env vars), loggers (`tns.*`), paths (`TNS`, `tns.log`, `.tns`), database (`tns`), API/user strings, and Windows/systemd services (`tns`).
- Never reintroduce `Viseron` / `viseron` in newly written user-facing copy, UI strings, installer metadata, or default paths.

## 3. Cross-Platform Native Code Rules (Windows + Ubuntu)
- **No Docker / s6 / Nginx assumptions**: Never assume `/config`, `/tmp/viseron`, `/segments`, `/src/viseron/frontend`, `s6-setuidgid`, or an external Nginx container.
- **No unguarded POSIX APIs**: Guard or replace `signal.SIGHUP`, `signal.SIGKILL`, `signal.pause()`, `os.setsid()`, `os.getpgid()`, `os.killpg()`, `resource`, `pwd`, `grp`, and `fcntl` with `sys.platform == "win32"` cross-platform equivalents.
- **Multiprocessing safety**: Use `"spawn"` on Windows and `"forkserver"` on POSIX via `tns.helpers.child_process_context`; keep all worker payloads picklable.
- **Python style**: Adhere to `viseron/pyproject.toml` Ruff rules (`os.path` preferred over `pathlib` per Ruff `PTH` ignore, Google-style docstrings, type annotations).

## 4. UI & Installer Synchronization
- Frontend edits happen in `viseron/frontend/src/` (React 19 + TypeScript + MUI v7 + Zustand + TanStack Query). Verify with `npm run lint`, `npm run test`, and `npm run build`.
- Any dependency or service lifecycle change must update both `installers/windows/` and `installers/ubuntu/` specifications/scripts and `.gsd/REQUIREMENTS.md`.
