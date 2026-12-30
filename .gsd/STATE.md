# Project State

> Only what is true now. Replace, never add; limit 6 KB. History: [`JOURNAL.md`](JOURNAL.md), [`CHANGELOG.md`](CHANGELOG.md). Phase status: Progress table in [`ROADMAP.md`](ROADMAP.md).

## Now

Milestone v1.0-native. The stages of the plan "Close the gaps between TNS and production VMS software" that can be built with fake cameras are built. What is open are checks on real cameras (below) and phases 6 to 10. New work gets its own phase number, no sub-phases of 5 (user, 28 December).

**28 December:** the plan for all open bugs and unbuilt plans is built (stages 1 to 6). Its checks on real cameras are partly done, on ceoitbox with 16 cameras: recording, live view on two devices, one camera cut off, the recorder away for 5 minutes (13 channels reported after 12 s, back 8 s after it answered), start without cameras, downloads of 10 minutes, an hour of playback of two cameras, sound switched during recording, lock and proof of normal and event recordings, tripwire IN and OUT in HD, camera times. The results are in the changelog and the bug log.

**29 December, on ceoitbox:** a real hour with AI in HD and the new crossing logic: 61 crossings, all real, all pictures in HD, live view paused 0.1 % of 30 minutes (at worst 2.7 s), no gap in the recordings. Crossings that were missed only live are fixed; after that 47 of 48 of the video were counted live. Load of the AI on one camera: 30 instead of 21 % of the processor. PTZ: only channel 11 has a motor, for zoom only, and the recorder does not hand the command on. Clock of channel 15 set. The people counter still contains false crossings from 28 December; the user may reset it.

TNS is off since 30 December, 17:52, at the wish of the user; it ran with 16 cameras on TNSPL_1. All older recordings and snapshots were deleted for the user, except one locked hour of channel 14 (16:10 to 17:10, for tests). Copies of the crossing counts and of material that was once locked for the police: `%LOCALAPPDATA%\TNS-tests\before-delete-20261230\`. Do not start it again while server code of another session is unfinished.

**30 December:** own file type TNS Video (`.tnsv`) and TNS Player, phase 11 (DECISION-026), checked on the running TNS with real recordings of channels 1 and 11, also signed in. Owed: a build of the player on Ubuntu.

Real cameras: start such a test only when the user says the PC is connected to the camera network. The user changes networks and settings.

## Resume here

**The four free AI models (DECISION-025) are done.** Channel 14 runs on D-FINE nano since 30 December, 12:10; the real hour on TNSPL_1 found 97 of 102 crossings. The settings from before are in `config.yaml.before-detr-20261230-064028`, next to `config.yaml`. Test material, with a README: `%LOCALAPPDATA%\TNS-tests\ai-models\`.

Left for the user:
1. Delete the access token (Profile > Access tokens).
2. Decide about the police material above: keep the copy, or delete it.

## Blockers

- Phase 10 needs the user's OK and a direct camera with a memory card.
- The Ubuntu part of phase 6 waits for the Linux check ([`LINUX_VERIFICATION.md`](LINUX_VERIFICATION.md)).

## Owed checks

**On the camera network:**
- Operator PTZ on a camera that turns. There is none on this site.
- Zoom of channel 11 (Honeywell H4W4PER2): ask the user if it zooms on the page of the recorder itself.
- Motion from the NVR: its motion detection is off (looked at channels 1, 5 and 13). Switch it on for one channel, ask first. The direct cameras send theirs.
- **Credentials / IP** on the NVR panel, by hand. Ask first.
- The banner names the right reason when Windows searches for Wi-Fi networks or devices.

**Direct cameras (5.20):** change of password (channel 15, its old one was in the git history; the user skipped it on 29 December) and IP; clocks of channels 14 and 16 (46 s off, with a US summer time rule); adding over ONVIF; first setup of one factory-new camera per brand (stays Beta until then).

**Converting without GPL parts (DECISION-028):** a PC with NVIDIA and one with AMD; MJPEG or H.265 on a real camera; the download menu on the running TNS.

**Clean stop:** after the next stop of the TNS with 16 cameras, `postgres.log` must end with "database system is shut down".

**Ubuntu:** the full Linux check, also `npm run selftest -- --formats`; keeping the PC awake (`helpers/power.py`) has only unit tests there.

## Open questions for the user

- TNS Player ships Qt for Python and FFmpeg under the LGPL as separate libraries with a notice (`tns_player/LICENSES/NOTICE.txt`) but without the full licence texts; a lawyer should confirm this before the first sale.
- Other licences before the first sale: one face model of `dlib` excludes commercial use; the patent licence for H.264 (Via LA, the first 100,000 copies a year are free) and a lawyer about H.265; the footer says TNS itself is MIT; models of `fast-alpr` without a stated licence; do not ship CodeProject.AI (SSPL) or YOLOv7 (GPL).

## Known open problems

- Live view of all 16 cameras stood still at the same moment 6 times for 1 to 4 s, within 5 minutes of 30 (30 December, 12:28 to 12:33). No connection was lost and nothing is in the log. Cause unknown.
- The drive of this PC has less free space than the reserve of 50 GB, so TNS keeps only about one hour of 24/7 recordings.
- Live view pauses for 1 to 3 s now and then on ceoitbox, because the connection of this laptop pauses: LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS in the bug log.
- Rare pauses without CPU time: [`DEBUG.md`](DEBUG.md), MEMORY-CLEAN-UPS-STOP-ALL-THREADS.
- Cameras with Dahua firmware need their first password set on their own page.

## Next steps

The user set this order on 28 December:

1. "Resume here", then the owed checks above.
2. Then what remains: phases 6 to 10 of the roadmap. Do not start or ask about them before.
