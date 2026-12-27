---
phase: 5.24
title: Evidence
created: 2026-12-26
status: in-progress
---

# Evidence: who did what, locked video, proof for downloads

## Context

Stages 1 and 2 of closing the gaps to production VMS software are built and were tried with fake cameras. Stage 4 is the
largest remaining part that needs no real camera, and the user is not on the camera network now.

**The need:** when something happens, a recording must still be there, nobody may delete it unseen, and an exported video
must be provable. Today TNS deletes old video by age and size without exception, notes nowhere who deleted or downloaded
something, and an exported file can be changed without anybody noticing.

**Result:** a list of who did what, a lock for important video that every way of deleting respects, and an optional proof
file for downloads.

## Decided by the user (26 December)

- **Locking:** Super Admin and "Live View + Playback" users may lock. Only the Super Admin unlocks.
- **Log:** sign-ins, downloads, deletions, locks, cameras, users, settings, and **watching recordings** (one entry per user
  and camera in 10 minutes). Live view is not recorded.
- **Log is kept for 1 year**, adjustable.
- **Proof:** a tick box, off by default. Ticked, the download is one ZIP with video, proof file and explanation.
- Create `.gsd/phases/5.24/` for this stage. Fake cameras only. Phone messages stay switched off.

## Step 0 — Phase folder

Create `.gsd/phases/5.24/PLAN.md` from this plan, and `VERIFICATION.md` with the results as they come in. Set phase 5.24 to
in progress in `ROADMAP.md` and `STATE.md`.

**After each part I stop, and the user tries it on the test copy before the next part starts.**

## Part 1 — Who did what

**Backend**
- New table `audit_log` (time, user name, role, address, action, target, camera names, result) with a migration after
  `b7d4e1f60a92`. The user name is stored as text, so it survives when the user is deleted.
- New `viseron/tns/helpers/audit_log.py`: a queue with one writer thread. A slow or missing database never blocks or breaks
  the action itself; entries that can't be saved go to `tns.log`.
- Recorded in one place, `BaseAPIHandler` (`components/webserver/api/handlers.py`), when a request ends, so refused and
  failed attempts are listed too. The labels are in one new table, `components/webserver/audit_actions.py`, not in each
  route: that touches far fewer files with open changes. Every `POST`, `PUT` and `DELETE` route, also those under
  `api/v1/actions/onvif/`, needs a label or an explicit "not recorded"; a test fails when a new route has neither.
  Not recorded: searches and probes, PTZ (live view), token refresh, and retries that a page starts by itself.
- **The user is only named after the sign-in was checked.** `prepare()` takes the user from a cookie that anybody can set,
  so a request answered with 401 never gets a name. The address is that of the connection; one that a proxy header claims is
  shown separately, because it can be forged.
- Names of cameras and users are read before the action runs, because they are gone after a delete.
- Failed sign-in: the typed name is only stored when such a user exists, since people type passwords there by mistake.
- Separate entries for what does not pass there: `save_config`, reload and restart in `websocket_api/commands.py`, and
  playback (`api/v1/hls.py`, `tiered_file_handler.py`). Exports are recorded when the file is really fetched (`/download`);
  `DownloadToken` carries the camera and the time for that.
- For settings only the names of the changed fields are stored. **Never passwords, tokens or request contents.**
- `GET /audit` (Super Admin only; filter by time, user, action, camera; pages) and CSV export. No route changes or deletes
  entries. A daily job removes entries older than the setting (90 days, 1 year, forever).

**Frontend:** new page **Settings → Activity log** (`pages/settings/ActivityLog.tsx`, `lib/api/audit.ts`), with camera
names in every entry, filters and export.

## Part 2 — Lock important video

**Backend**
- New table `recording_locks` (camera, from, to, reason, who, when, optional end date), second migration.
- New `viseron/tns/components/storage/locks.py` as the only place that answers "is this file locked?". A lock covers a time
  range of one camera: continuous video, event clips, thumbnails and snapshots. A joined hour that overlaps is kept whole.
- Every way of deleting asks it:

| Way | Where |
|---|---|
| Age and size limits | `check_tier.py` (`get_files_to_move`, `get_recordings_to_move`), `tier_handler.py` |
| Low disk space | `low_space.py` `delete_oldest_continuous` |
| Delete buttons, Delete All | `domains/camera/recorder.py`, folder clean-up `wipe_camera_media_directories` |
| Clean-up jobs | `components/storage/jobs.py` |
| Data of removed cameras | `orphaned_cameras.py` `delete_orphaned_camera` refuses as a whole |

- **Last safety net:** `delete_file` in the storage worker checks once more before it removes anything. If the locks can't
  be read, nothing is deleted.
- Moving to another tier stays allowed. Locked video doesn't count towards size limits, otherwise it would push out newer
  recordings; the drive alert says how much space locks use.
- Deleting one locked recording is refused with who locked it and why. **Delete All** deletes the rest and says what stayed.
- New permission `playback.lock` in `permissions.py` and `lib/permissions.ts`. Users only lock cameras they may see.

**Frontend:** **Lock** on recording cards and for a chosen time in the timeline (reason required, end date optional), a lock
symbol on locked recordings, and a list of all locks with space used and **Unlock** for the Super Admin.

**The screen says honestly:** TNS can't stop somebody who deletes files in Windows itself.

## Part 3 — Proof for downloads

- New `viseron/tns/helpers/export_proof.py`: SHA-256 of the video and an Ed25519 signature (`cryptography` is already
  installed). The key is made once per installation, stays in the TNS config folder and is never sent or logged.
- Proof file: camera, from and to, who exported it and when, original or converted, **known gaps**, fingerprint, signature.
- **Include proof** in the download menu of continuous recordings, the timeline export and event clips
  (`prepare_continuous_download`, `export_recording`, `export_timespan`). The ZIP does not compress the video.
- Page **Check a file**: the file is read in a stream and never stored. Four answers: unchanged and from this TNS;
  unchanged but from another TNS; changed; no proof found. The explanation in the ZIP shows how to check the fingerprint
  without TNS.
- It proves the file is unchanged **since export**, not anything before that. The page says so.

## Rules

- 0, 1 or N cameras, hot add and remove, no fixed names or paths. One bad camera never affects others.
- Warnings name their cameras (`namedCameras`, `describe`).
- Re-read every file before editing; another session changes `onvif_encoder.py` and `api/v1/onvif.py`.
- Docs per part: both OS guides (top entry, then `npm run changelog:rotate`), `STATE.md`, `ROADMAP.md`, `ARCHITECTURE.md`,
  the phase folder; `DEBUG.md` for fixes. Rebuild `frontend/dist`. Commit only when the user asks.

## Verification

- **Login on the test copy:** it is switched off there now, so every entry would have no user. I switch it on for this stage;
  the user creates a Super Admin and one "Live View + Playback" user for the test in the browser. Their own TNS is not touched.
- **Part 1:** every changing route has a label; no secret in any entry; a forged user cookie never puts a name in the log;
  the CSV can't start formulas in Excel; a stopped database doesn't delay or break a delete;
  refused actions are listed; users without rights get 403; old entries go, new ones stay.
- **Part 2:** one test per way of deleting, each with a locked and an unlocked recording next to each other; locks that can't
  be read delete nothing; expired locks; a joined hour that overlaps; limits with locked video; a removed camera.
- **Part 3:** one changed byte is found in the video and in the proof; wrong key; cut-off file; large file with constant
  memory; the video in the ZIP plays.
- **Migrations** on a copy with existing data, forward and back.
- **On the test copy with fake cameras:** the user signs in, downloads, deletes and finds it in the log; locks a recording
  and tries Delete, Delete All, a tiny size limit and low disk space; downloads with proof, checks it, and checks a changed
  copy.
- Related suites after each part, the full backend and frontend run at the end, in independent groups at the same time.
- I don't start, stop or change the user's live TNS.

## Status of all stages

| Stage | Phase | Status |
|---|---|---|
| 1 Lost video, slow network | 5.21 | Built and tried with fake cameras, not committed. Real cameras: open |
| 2 Alerts | 5.22 | Built and tried with fake cameras on 25–26 December, not committed. Real cameras: open |
| 3 Fill gaps from the memory card | 5.23 | Not started. Needs the user's OK and a real camera with a card |
| 4 Evidence | 5.24 | This plan |

**Stage 3 in short:** first check on a real camera whether it offers ONVIF recording search and replay (Profile G). Only then
fetch missing video, oldest gap first, one camera at a time, off by default, never overwriting anything. Without support the
stage ends there.

Still open: rare pauses of 0.5–1.4 s without a proven cause (`.gsd/DEBUG.md`), and whether record-only cameras should show a
picture from their latest recording on the Cameras page.

## Test on the real cameras — waits for the user's "I am connected"

The user changes networks and settings and starts TNS; I only read recordings, logs and the database.
**Start:** connect to **TNSPL_1**, run `npm run dev`, press Ctrl+F5, tell me.

**A. Good network (TNSPL_1), about 15 minutes**
- [ ] No warning on Live and Recordings, all cameras complete in Settings → Health.
- [ ] I count the saved frames per camera and compare them with the figures from before (on ceoitbox about half was missing).
- [ ] Live runs without stops; `hang_dumps` has no new "All of TNS stood still".
- [ ] Play one hour, two cameras in the timeline, download 10 minutes. The time shown fits the clock in the picture.
- [ ] Unplug one camera: one alert with its name, and it closes when the camera is back.
- [ ] Lock one recording, download it with proof, check the file.

**B. Weak network (ceoitbox), about 10 minutes**
- [ ] The warning appears within about 2 minutes and names the network of this PC.
- [ ] Live in **Auto** changes to the sub stream and keeps running.
- [ ] Back on TNSPL_1, the warning goes away after a few minutes.

**C. Only if the user wants to, about 15 minutes on ceoitbox**
- [ ] **Record the sub stream until the network recovers**: cameras change one at a time and return after about 10 good
  minutes. Then back to **Only warn me**.

The checks of phase 5.20 in `.gsd/STATE.md` need the same network.

## After all stages: remind the user

- [ ] Fix refreshing pages: a refresh below the first level shows a blank page, and `/live` answers 400
  (`.gsd/DEBUG.md`, PAGES-CANNOT-BE-REFRESHED). The user asked on 25 December to be reminded of this.
