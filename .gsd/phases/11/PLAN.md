---
phase: 11
title: Own File Type TNS Video and TNS Player
created: 2026-12-30
---

# TNS Video (.tnsv) and TNS Player

Why and the comparison with other brands: DECISION-026. How it works: ARCHITECTURE.md, "Downloads and TNS Video".

## Decided by the user (29 December)

- One own file, always signed; a password is optional for each export (like Milestone).
- TNS Player is built with Qt for Python.
- "Include TNS Player" is a choice for each export, on by default.
- Built now, as phase 11.
- No coordination with other sessions: wait until they are finished, then work normally.

## Steps

1. Format package `viseron/tnsv/`, with tests (`tests/tnsv/`).
2. Check that Qt's FFmpeg plays H.265 and H.264 on this PC without the HEVC extension. Fallback: python-mpv.
3. TNS Player `viseron/tns_player/`, `requirements-player.txt`, `scripts/build-player.mjs`, with tests (`tests/tns_player/`).
4. Server: `tnsv` in `DOWNLOAD_CONTAINER_PRESETS` (not allowed for the plain download), `POST /recordings/continuous/<id>/export`, `find_player_bundle()`, `player_available` in `GET /proof`, `.tnsv` headers in `/proof/check`, audit entry.
5. Page: TNS in the file type, password with confirmation, "Include TNS Player", Check a File for `.tnsv`; build `dist/`.
6. Documents.

## Checks

- The format: wrong or missing password, a changed byte, a changed manifest, moved parts, a file cut off in a part and at a border, other files, limited memory with 50 MB, nothing left behind.
- The server: plain, locked, too short a password, with and without the player, roles and cameras, temporary files removed, nothing of the password in the audit.
- The player: without a screen, H.264 and H.265, locked and plain; the built program with `--self-test` on footage from the site, also with a changed byte and a wrong password.
- The page: password rules, what is sent, the player box when no player is installed; Check a File alone and in the ZIP file.
- The running TNS with real recordings: export with the functions of the route and the key of the installation, Check a File, the player from the unpacked ZIP file.
- Signed in, through the requests of the page: exports locked with the player and plain, progress, refusals, Check a File, the activity log, the downloaded player.
- Not without the user: a build on Ubuntu.
