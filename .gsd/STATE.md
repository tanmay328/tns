# Project State

> Only what is true now. Replace, never add; limit 6 KB. History: [`JOURNAL.md`](JOURNAL.md), [`CHANGELOG.md`](CHANGELOG.md). Phase status: Progress table in [`ROADMAP.md`](ROADMAP.md).

## Now

Milestone v1.0-native. The stages of the plan "Close the gaps between TNS and production VMS software" that can be built with fake cameras are built. What is open are checks on real cameras (below) and phases 6 to 10. New work gets its own phase number, no sub-phases of 5 (user, 28 December).

**28 December:** the plan for all open bugs and unbuilt plans is built (stages 1 to 6). Its checks on real cameras are partly done, on ceoitbox with 16 cameras: recording, live view on two devices, one camera cut off, the recorder away for 5 minutes (13 channels reported after 12 s, back 8 s after it answered), start without cameras, downloads of 10 minutes, an hour of playback of two cameras, sound switched during recording, lock and proof of normal and event recordings, tripwire IN and OUT in HD, camera times. The results are in the changelog and the bug log.

**29 December, on ceoitbox:** a real hour with AI in HD and the new crossing logic: 61 crossings, all real, all pictures in HD, live view paused 0.1 % of 30 minutes (at worst 2.7 s), no gap in the recordings. Crossings that were missed only live are fixed; after that 47 of 48 of the video were counted live. Load of the AI on one camera: 30 instead of 21 % of the processor. PTZ: only channel 11 has a motor, for zoom only, and the recorder does not hand the command on. Clock of channel 15 set. The people counter still contains false crossings from 28 December; the user may reset it.

TNS is off since 29 December, 15:12, for measuring, so nothing is recorded until somebody starts it.

Real cameras: start such a test only when the user says the PC is connected to the camera network. The user changes networks and settings.

## Resume here: four free AI models instead of YOLO (DECISION-025)

Plan, approved: `can-you-make-a-swift-squirrel-of-….md` in `C:\Users\ACER\.claude\plans\`. **Steps 1 to 4 are built**, with tests, self-test and documents. **Open: steps 5 (points 2 and 3), 6 and 7.**

**Done in the evening of 29 December, without cameras:** the real system starts with this code, channel 14 is set up with YOLO and its settings. "Measure on this PC" works (12 s): D-FINE nano 21 ms, small 37, RF-DETR nano 47, small 90. The D-FINE small file gives the same answers as the official one, so nothing has to be converted. Changing YOLO to a free model while cameras run keeps line, zones, masks, labels and counters; the AI pauses for about 30 s, the counters go on.

**Stopped at 22:14, because the charger gave no power.** Go on in this order, with the programs in the test folder (`README.txt` there), run from `viseron/`:

1. The program "prepare_cams yesterday", then `today` (3 minutes each).
2. `direct yesterday dfine_nano=10 dfine_small=10 rfdetr_nano=5 rfdetr_small=5`, the same with `today yolov8n=10 ...` (about 1.5 hours together, goes on after a stop), then the program "score". Goal: at least 57 of 61, at most 1 false. The video of 28 December is 33 minutes long, not an hour.
3. `live dfine_nano`: both videos as live cameras in a separate TNS (70 minutes). Compare every crossing with the video, check HD pictures, counter, alerts and live view. Also `dfine_small` if nano fails or takes the balloons for a person.
4. The program "change" again. `load2 <model> 1,4,8,16 gpu`, then `cpu`. The numbers replace the estimates (`reference_ms` and texts in `helpers/ai_models.py`, `_USABLE_SHARE` in `components/detr/measure.py`).
5. **Show the user one table with the suggested default.** Channel 14 is changed only on the camera network, then one real hour; back to YOLO if it is worse.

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
- Rare pauses without CPU time: [`DEBUG.md`](DEBUG.md), MEMORY-CLEAN-UPS-STOP-ALL-THREADS.
- Cameras with Dahua firmware need their first password set on their own page.

## Next steps

The user set this order on 28 December:

1. "Resume here", then the owed checks above.
2. Then what remains: phases 6 to 10 of the roadmap. Do not start or ask about them before.
