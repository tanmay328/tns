# SPEC.md — Project Specification

> **Status**: `FINALIZED`
>
> **Updated**: 2026-12-30 (foundation for 300+ cameras, DECISION-029)

## Vision
**TNS Surveillance** is commercial VMS software that customers install on their own servers. One server records and serves 300 cameras and more, day and night, without anybody signed in; the same software also runs on a single PC with a few cameras. The bar is CP Plus, Hikvision, Dahua, Axis and Milestone.

## Goals
1. **Recording first** — No video is lost because of TNS. Recording goes on when the AI, the web interface or the management stops.
2. **300 cameras and more per server** — Proven with a long test, not only calculated.
3. **Server and operator separated** — The server runs as Windows services. Operators use TNS Client or the browser, on other PCs.
4. **Ready to sell** — Offline installers, HTTPS, encrypted camera passwords, signed updates that return to the old version if they fail, licences.
5. **The operator never has to leave the app** — Cameras of many brands are added, set up and looked after in TNS.
6. **Evidence** — Signed exports, locked video, activity log.

## Non-Goals (Out of Scope)
- Compatibility with the `config.yaml` or the database of Viseron.
- Parity with later versions of Viseron. The components TNS has today stay.
- Docker, WSL2 or container runtimes.
- Servers of our own that hold video of customers.

## Users
- Companies with up to 300 cameras and more per server, with security staff at operator PCs.
- Small sites with one PC that does everything.

## Constraints
- **Systems:** Windows 10/11 and Windows Server (x64) first. Ubuntu 22.04 / 24.04 LTS stays possible: no design that only works on Windows without an alternative.
- **Existing installations:** recordings and settings of TNS are moved over.
- **Licences:** no GPL encoder (DECISION-028), YOLO stays locked (DECISION-025).
- **Code style:** Python follows the Ruff rules in `viseron/pyproject.toml`; Go follows `gofmt` and `go vet`; the frontend passes ESLint, Prettier, `tsc` and `vite build`.
- **Hardware:** missing graphics cards or accelerators never stop recording.

## Success Criteria

> What must be true at the end. How far each phase is: Progress table in [`ROADMAP.md`](ROADMAP.md).

- One server records 300 simulated cameras for 30 days without losing video through TNS, with power cuts, full drives and network failures in between.
- After a restart of the server recording starts again without a login.
- Stopping the AI, the web interface or the management does not interrupt recording.
- Cameras can be added, changed and removed while the others go on recording.
- TNS Server and TNS Client install, update, return to the old version and uninstall on fresh machines without the internet.
- Three roles with switches per user, limited to the assigned cameras, are enforced across API and UI.
- Every recording can be downloaded in every way, also signed.
- The name "TNS Surveillance" and its logo appear everywhere; Viseron only in the licence text.
