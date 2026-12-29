# Project State

> Only what is true now. Replace, never add; limit 6 KB. History: [`JOURNAL.md`](JOURNAL.md), [`CHANGELOG.md`](CHANGELOG.md). Phase status: Progress table in [`ROADMAP.md`](ROADMAP.md).

## Now

Milestone v1.0-native. The stages of the plan "Close the gaps between TNS and production VMS software" that can be built with fake cameras are built. What is open are checks on real cameras (below) and phases 6 to 10. New work gets its own phase number, no sub-phases of 5 (user, 28 December).

**28 December:** the plan for all open bugs and unbuilt plans is built (stages 1 to 6). Its checks on real cameras are partly done, on ceoitbox with 16 cameras: recording, live view on two devices, one camera cut off, the recorder away for 5 minutes (13 channels reported after 12 s, back 8 s after it answered), start without cameras, downloads of 10 minutes, an hour of playback of two cameras, sound switched during recording, lock and proof of normal and event recordings, tripwire IN and OUT in HD, camera times. The results are in the changelog and the bug log.

**29 December, on ceoitbox:** a real hour with AI in HD and the new crossing logic: 61 crossings, all real, all pictures in HD, live view paused 0.1 % of 30 minutes (at worst 2.7 s), no gap in the recordings. Crossings that were missed only live are fixed; after that 47 of 48 of the video were counted live. Load of the AI on one camera: 30 instead of 21 % of the processor. PTZ: only channel 11 has a motor, for zoom only, and the recorder does not hand the command on. Clock of channel 15 set. The people counter still contains false crossings from 28 December; the user may reset it.

**Paused by the user on 29 December, 15:15. Go on with "Resume here".** TNS was switched off for measuring at 15:12, so nothing is recorded until somebody starts it.

Real cameras: start such a test only when the user says the PC is connected to the camera network. The user changes networks and settings.

## Resume here: four free AI models instead of YOLO (DECISION-025)

Plan, approved: `can-you-make-a-swift-squirrel-of-….md` in `C:\Users\ACER\.claude\plans\`. **Steps 1 to 4 are built**, with tests, self-test and documents. **Open: steps 5 (points 2 and 3), 6 and 7**, in this order:

1. Start TNS. The real system never ran with this code. Channel 14 must go on with YOLO and all its settings, and the page must say so. If not, `410f7d2` is the last commit before.
2. Finish the comparison of the D-FINE small file with `ustc-community/dfine-small-coco`: 95 % of the weights are explained, 5 % not yet (probably turned, or only used for training). If they really differ, convert the official file.
3. Tell the user, stop TNS for about 45 minutes, charger plugged in. Recorded hours through the finished detector: at least 57 of 61 found, at most 1 false; second hour: 74 crossings. Also with uneven arrival times.
4. Load with 1, 4, 8 and 16 fake cameras, each model, graphics chip and processor. The numbers replace the estimates (`reference_ms` and texts in `helpers/ai_models.py`, `_USABLE_SHARE` in `components/detr/measure.py`). RF-DETR nano once took 416 ms instead of 60 while TNS ran: look at it.
5. Balloons decide: D-FINE nano or small as default. Try "Measure on this PC". **Show the user the results first**, then change channel 14, watch one real hour, go back to YOLO if it is worse.

Test material, with a README: `%LOCALAPPDATA%\TNS-tests\ai-models\`.

## Blockers

- Phase 10 needs the user's OK and a direct camera with a memory card.
- The Ubuntu part of phase 6 waits for the Linux check ([`LINUX_VERIFICATION.md`](LINUX_VERIFICATION.md)).

## Owed checks

**On the camera network:**
- Operator PTZ on a camera that turns. There is none on this site.
- Zoom of channel 11 (Honeywell H4W4PER2): ask the user if it zooms on the page of the recorder itself.
- Motion from the NVR: its motion detection is off (looked at channels 1, 5 and 13). Switch it on for one channel, ask first. The direct cameras send theirs.
- **Credentials / IP** on the NVR panel, by hand. Ask first.
- Live view for 30 minutes on TNSPL_1.
- The banner names the right reason when Windows searches for Wi-Fi networks or devices.

**Direct cameras (5.20):** change of password (channel 15, its old one was in the git history; the user skipped it on 29 December) and IP; clocks of channels 14 and 16 (46 s off, with a US summer time rule); adding over ONVIF; first setup of one factory-new camera per brand (stays Beta until then).

**Ubuntu:** the full Linux check; keeping the PC awake (`helpers/power.py`) has only unit tests there.

## Open questions for the user

- Other licences before the first sale: one face model of `dlib` excludes commercial use; FFmpeg is a GPL build; the footer says TNS itself is MIT; models of `fast-alpr` without a stated licence; do not ship CodeProject.AI (SSPL) or YOLOv7 (GPL).

## Known open problems

- The drive of this PC has less free space than the reserve of 50 GB, so TNS keeps only about one hour of 24/7 recordings.
- Live view pauses for 1 to 3 s now and then on ceoitbox, because the connection of this laptop pauses: LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS in the bug log.
- The first call of `/system/health` takes about 7 s, because it loads the library of YOLO. Not measured with the free models.
- Rare pauses without CPU time: [`DEBUG.md`](DEBUG.md), MEMORY-CLEAN-UPS-STOP-ALL-THREADS.
- Cameras with Dahua firmware need their first password set on their own page.

## Next steps

The user set this order on 28 December:

1. "Resume here", then the owed checks above.
2. Then what remains: phases 6 to 10 of the roadmap. Do not start or ask about them before.
