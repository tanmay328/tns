---
phase: 5.24
status: built, real cameras open
---

# Verification

## Before part 1: the tests are kept away from the real TNS

- [x] `tests/isolation.py` gives every test process its own database and folders, and opening port 55432 fails.
- [x] `tests/test_isolation.py` proves both. Why this was needed: `DEBUG.md`, TESTS-DELETED-REAL-RECORDINGS.

## Part 1: who did what

- [x] Every route with POST, PUT or DELETE has a label or is explicitly not recorded (`test_every_change_is_listed`).
- [x] No secret in any entry, for every label (`test_no_secret_is_ever_described`).
- [x] A forged user cookie never puts a name in the log; a password typed as user name is not kept.
- [x] A database that is gone delays nothing; entries are saved later or go to `tns.log`.
- [x] Filters, pages, CSV without formulas, removal by age only, no way to change an entry.
- [x] Tried on the test copy with login: two users, wrong password, watching, download, deletion, refused deletion. The user wanted no stop for a test of their own.

## Part 2: lock important video

- [x] One test per way of deleting, with a locked and an unlocked recording side by side: age, size, low disk space, the delete buttons, Delete All, the sweep over the folders, every cleanup job, removed cameras, a failed move, and the storage worker (`tests/components/storage/test_locks.py`).
- [x] Locks that can't be read: nothing is deleted. Locks that ran out protect nothing. A lock added while something is being deleted counts.
- [x] Rights: a guard locks, only the Super Admin unlocks, nobody sees locks of cameras that are not theirs.
- [x] On the test copy: the locked hour survived its delete button, Delete Day, Delete All and an age limit of 3 minutes, and still plays; everything else went.
- [x] On the test copy with a low drive: the locked hour was the only video older than one hour; it stayed, and the alert names the space that locks use.

## Part 3: proof for downloads

- [x] One changed byte in the video, any changed value in the proof, a foreign key, a cut-off file, something that is no proof.
- [x] The key is made once, is in no download, and is not replaced silently when it is damaged.
- [x] 64 MB are written with less than 16 MB of memory. On the test copy: one hour (1.4 GB) in 12.6 s, checked on the page in 17 s with at most 148 MB of memory.
- [x] The videos in the ZIP files play (copy, and converted to MKV), gaps are listed, nothing stays behind in the temporary folder.
- [x] Timeline download with proof, checked on the page.
- [ ] Download with proof of an event recording was not tried: the fake cameras make no events. It uses the same code as the timeline download.

## Real cameras

- [x] 26 December, TNSPL_1, 12:23–12:39: 15 of 16 cameras complete, no gap, no stop of TNS over 1 s. Alerts opened and closed with the names of the cameras. Channel 16 saved only sound: fixed, see `DEBUG.md`.
- [x] Time in TNS against the clock in the picture: within 2 s for two of four cameras; the other two have clocks that are about 52 s behind this PC.
- [ ] Live for 5 minutes, one hour of playback, two cameras in the timeline, unplug one camera.
- [ ] Lock one recording, download it with proof, check the file (checklist in `PLAN.md`).

## Suites

- Backend: 3525 passed, 13 skipped, 6 failed in the full run. Five compared exact old answers and one measures time under load; corrected or repeated, all six pass (no second full run).
- Frontend: 557 passed (all).
