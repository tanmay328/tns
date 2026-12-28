# Project State

> Only what is true now. Replace, never add; limit 6 KB. History: [`JOURNAL.md`](JOURNAL.md), [`CHANGELOG.md`](CHANGELOG.md). Phase status: Progress table in [`ROADMAP.md`](ROADMAP.md).

## Now

Milestone v1.0-native. The stages of the plan "Close the gaps between TNS and production VMS software" that can be built with fake cameras are built. What is open are checks on real cameras (below) and phases 6 to 10. New work gets its own phase number, no sub-phases of 5 (user, 28 December).

**28 December:** the plan for all open bugs and unbuilt plans is built (stages 1 to 6). Its checks on real cameras are partly done, on ceoitbox with 16 cameras: recording, live view on two devices, one camera cut off, the recorder away for 5 minutes (13 channels reported after 12 s, back 8 s after it answered), start without cameras, downloads of 10 minutes, an hour of playback of two cameras, sound switched during recording, lock and proof of normal and event recordings, tripwire IN, camera times. The results are in the changelog and the bug log.

Real cameras: start such a test only when the user says the PC is connected to the camera network. The user changes networks and settings.

## Blockers

- Phase 10 needs the user's OK and a direct camera with a memory card.
- The Ubuntu part of phase 6 waits for the Linux check ([`LINUX_VERIFICATION.md`](LINUX_VERIFICATION.md)).

## Owed checks

**On the camera network:**
- Tripwire OUT with the pop-up; operator PTZ on a PTZ camera; a custom layout (5.11).
- HD on all 16 tiles, where YOLO uses the same graphics chip. Then raise the fps of channel 14 from 1 to 5.
- Motion from the NVR: it lists `VideoSource/MotionAlarm`, but sent nothing in 75 s while people moved. Look at its own page whether motion detection is on for the channels. The direct cameras send theirs.
- **Credentials / IP** on the NVR panel, by hand. Ask first.
- Live view for 30 minutes with the Killer Wi-Fi software stopped (`KAPS.exe`, see LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS in the bug log), and on TNSPL_1.
- The banner names the right reason when Windows searches for Wi-Fi networks or devices.

**Direct cameras (5.20):** channel addresses from the real recorder and whether its cameras can be reached; adding over ONVIF; first setup of one factory-new camera per brand (stays Beta until then); change of password, IP and clock.

**From a second computer on the same network:** `http://<TNS PC>:1984` and `rtsp://<TNS PC>:8554` must not answer; live view on `:8888` must (go2rtc closed to the network, 27 December).

**Ubuntu:** the full Linux check; keeping the PC awake (`helpers/power.py`) has only unit tests there.

## Open questions for the user

- None.

## Known open problems

- Live view pauses for 1 to 3 s now and then on ceoitbox, because the connection of this laptop pauses: LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS in the bug log.
- The first call of `/system/health` takes about 7 s, because it loads the AI library.
- Rare pauses without CPU time: [`DEBUG.md`](DEBUG.md), MEMORY-CLEAN-UPS-STOP-ALL-THREADS.
- Cameras with Dahua firmware need their first password set on their own page.

## Next steps

The user set this order on 28 December:

1. The complete test run, then the owed checks above.
2. Then what remains: phases 6 to 10 of the roadmap. Do not start or ask about them before.
