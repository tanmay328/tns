# Project State

> Only what is true now. Replace, never add; limit 6 KB. History: [`JOURNAL.md`](JOURNAL.md), [`CHANGELOG.md`](CHANGELOG.md). Phase status: Progress table in [`ROADMAP.md`](ROADMAP.md).

## Now

Milestone v1.0-native. The stages of the plan "Close the gaps between TNS and production VMS software" that can be built with fake cameras are built. What is open are checks on real cameras (below) and phase 5.23.

**Running since 28 December:** one plan for all open bugs and unbuilt plans, done by one session, committed after every stage. Other sessions do not edit the project meanwhile. Stages 1 (pages, folders, leftovers, move back), 2 (recording core), 3 (PC and network), 4 (decoding and motion) and 5 (live view) are done. Next: 6 self-test. Real cameras come after that.

Real cameras: start such a test only when the user says the PC is connected to the camera network. The user changes networks and settings.

## Blockers

- Phase 5.23 needs the user's OK and a direct camera with a memory card.
- Phase 6 waits for the Linux check ([`LINUX_VERIFICATION.md`](LINUX_VERIFICATION.md)).

## Owed checks

**On the good camera network (TNSPL_1):**
- Live for 5 minutes, one hour of playback, two cameras in the timeline, unplug one camera (5.21, 5.22).
- Lock one recording, download it with proof, check the file; one event recording with proof (5.24).
- Live grid of all 16 channels for 30 minutes: no freezes, WebRTC consumers in go2rtc `/api/streams` (5.15). Also with HD on all tiles, where YOLO uses the same graphics chip.
- Log in as each role; operator PTZ on a PTZ camera; tripwire walk test IN and OUT with the pop-up; a custom layout (5.11).
- YOLO runs on the integrated GPU according to Settings → Health; then raise the fps of channel 14 from 1 to 5 in Recording Settings.
- Unplug the recorder for 5 minutes, also once before TNS starts: direct cameras go on, and all channels are back about 1 minute after it answers.
- **Credentials / IP** on the NVR panel, by hand.
- Motion from the NVR and from a direct camera: Settings → Recording must say "NVR's motion detection" right now, also after a quiet hour (events never worked before 28 December).
- Delay of pages and live streams against NFR-03; no measurement is on record.

**Camera times:** set `recorder: timestamps: camera` on two cameras, then on all, and compare with the clock in the picture. If good, `auto` becomes the default. Also: do stalls of up to 15 s still cost video?

**On the weak network (ceoitbox), about 10 minutes:** a banner with the right reason, also during device searches started on purpose, without and with the Wi-Fi mode; saved frames compared with the figures from before 5.21.

**Direct cameras (5.20):** channel addresses from the real recorder and whether its cameras can be reached; adding over ONVIF; first setup of one factory-new camera per brand (stays Beta until then); change of password, IP and clock.

**From a second computer on the same network:** `http://<TNS PC>:1984` and `rtsp://<TNS PC>:8554` must not answer; live view on `:8888` must (go2rtc closed to the network, 27 December).

**Ubuntu:** the full Linux check; keeping the PC awake (`helpers/power.py`) has only unit tests there.

## Open questions for the user

- None. Decided on 28 December: cards of cameras that only record show the newest recorded picture (stage 5); phase 5.25 is part of the running plan (stages 2 to 4); the go2rtc comparison runs only if live view still freezes on real cameras.

## Known open problems

- Rare pauses without CPU time: [`DEBUG.md`](DEBUG.md), MEMORY-CLEAN-UPS-STOP-ALL-THREADS.
- Cameras with Dahua firmware need their first password set on their own page.

## Next steps

1. The owed checks, when the user is on the camera network.
2. Phase 5.23, after the user's OK.
3. Backup and restore of the TNS settings; running TNS as a service; camera audio.
4. Phase 5.16. Clock, password and IP changes exist already (`helpers/onvif_admin.py`, `helpers/camera_provisioning.py`): reuse them.
5. Linux check, then phase 6.
