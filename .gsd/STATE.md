# Project State

> Only what is true now. Replace, never add; limit 6 KB. History: [`JOURNAL.md`](JOURNAL.md), [`CHANGELOG.md`](CHANGELOG.md). Phase status: Progress table in [`ROADMAP.md`](ROADMAP.md).

## Now

Milestone v1.0-native. The stages of the plan "Close the gaps between TNS and production VMS software" that can be built with fake cameras are built. What is open are checks on real cameras (below) and phase 5.23.

**28 December:** the plan for all open bugs and unbuilt plans is built (stages 1 to 6). Its checks on real cameras are partly done, on ceoitbox with 16 cameras: recording, live view on two devices, one camera cut off, start without cameras, download, proof and lock of a recording, tripwire IN, camera times. The results are in the changelog and the bug log.

Real cameras: start such a test only when the user says the PC is connected to the camera network. The user changes networks and settings.

## Blockers

- Phase 5.23 needs the user's OK and a direct camera with a memory card.
- Phase 6 waits for the Linux check ([`LINUX_VERIFICATION.md`](LINUX_VERIFICATION.md)).

## Owed checks

**On the camera network:**
- One hour of playback, two cameras in the timeline, sound switched during recording.
- One event recording locked and downloaded with proof (5.24).
- Tripwire OUT with the pop-up; operator PTZ on a PTZ camera; a custom layout (5.11).
- HD on all 16 tiles, where YOLO uses the same graphics chip. Then raise the fps of channel 14 from 1 to 5.
- The recorder off for 5 minutes: direct cameras go on, all channels are back about 1 minute after it answers.
- Motion from the NVR: it accepts the subscription, but sent nothing in 35 s. Also after a quiet hour.
- **Credentials / IP** on the NVR panel, by hand. Ask first.
- Live view on TNSPL_1, and with a network cable: do the pauses of ceoitbox stay away?
- The banner names the right reason when Windows searches for Wi-Fi networks or devices.

**Direct cameras (5.20):** channel addresses from the real recorder and whether its cameras can be reached; adding over ONVIF; first setup of one factory-new camera per brand (stays Beta until then); change of password, IP and clock.

**From a second computer on the same network:** `http://<TNS PC>:1984` and `rtsp://<TNS PC>:8554` must not answer; live view on `:8888` must (go2rtc closed to the network, 27 December).

**Ubuntu:** the full Linux check; keeping the PC awake (`helpers/power.py`) has only unit tests there.

## Open questions for the user

- May the two "Microsoft Wi-Fi Direct Virtual Adapter" devices be switched off for a test, or can the PC use a network cable?

## Known open problems

- Live view pauses for 1 to 3 s now and then on ceoitbox, because the connection of this laptop pauses: LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS in the bug log.
- The first call of `/system/health` takes about 7 s, because it loads the AI library.
- Rare pauses without CPU time: [`DEBUG.md`](DEBUG.md), MEMORY-CLEAN-UPS-STOP-ALL-THREADS.
- Cameras with Dahua firmware need their first password set on their own page.

## Next steps

1. The owed checks, when the user is on the camera network.
2. Phase 5.23, after the user's OK.
3. Backup and restore of the TNS settings; running TNS as a service; camera audio.
4. Phase 5.16. Clock, password and IP changes exist already (`helpers/onvif_admin.py`, `helpers/camera_provisioning.py`): reuse them.
5. Linux check, then phase 6.
