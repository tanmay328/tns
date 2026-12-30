# Archived debug sessions

# Debug Session: DELETED-VIDEO-STAYS-ON-THE-DRIVE (2026-12-29)

## Symptom
- After a start on a full drive: "Error processing command: delete_file ... WinError 32", and the pieces stayed on the drive without an entry in the database.

## Cause
- TNS joined the pieces of an hour while it deleted the oldest ones. Windows does not delete a file that is read. The entry was removed first, so nothing tried again.
- `OrphanedFilesCleanup` removes such files, but only at midnight, when a desktop PC is often off. It also deleted files that had no entry yet because they were new.

## Resolution
- `delete_file` in `check_tier.py` tries three times, `CleanupManager.run_all` runs 30 minutes after a start, files younger than `NEW_FILE_SECONDS` stay.

---

# Debug Session: FALSE-CROSSINGS-AND-SMALL-PICTURES (2026-12-28)

## Symptom
- Tripwire marked "IN" on people who sat or stood far from the line, about 25 times in a busy hour. 45 of 49 tripwire pictures stayed small although HD was built the day before.

## Cause
- The tracker allowed a distance that grew with the time since the last picture, without a limit, and half a body height at any time. So a person was followed as somebody else next to them or, after a slow moment, metres away. If the line was in between, that counted.
- Somebody half hidden has a short box whose lower edge is not where the feet are. Two special rules for that also lost real crossings.
- HD was searched in the recording around the same time. The main stream came 9 s late after a disturbance, so the moment was not there.

## Resolution
- Overlap and same height (`tripwire.py`), the AI looks at HD (DECISION-024).
- The load test found a bug in the new code: above 1920 pixels FFmpeg still made pictures 640 wide while TNS read 1920, so nine were glued to one. `test_what_is_analysed` compares both now.
- Known limit: when legs only come into sight behind the line, nobody can tell where they were before. That is not counted. Things that the AI takes for a person, such as balloons, can count when their box sways over the line (seen once).

---

# Debug Session: RECORDINGS-PAGE-STAYS-OLD-AND-SMALL (2026-12-28)

## Symptom
- New tripwire snapshots and clips appeared only after a click on a switch. All tripwire pictures and some thumbnails were SD. Both were repaired before, and came back with the next kind of picture.

## Cause
- Every list had its own events (from Viseron: only "started" and "stopped"). `recorder/complete`, sent when clip and thumbnail are ready, had no listener. Object and other analytics snapshots were never announced, but the trespass view shows them too.
- Pictures are drawn on the frame of the detection (from Viseron). Since detection uses the sub stream, that is 704x576 or 352x288. Only thumbnails were replaced later, from the finished clip: a long recording kept the small one, and one without a clip for ever.

## Resolution
- One announcement and one function for HD pictures, see `ARCHITECTURE.md` §4, and a rule in `CLAUDE.md`.
- Guards: two checks in `npm run selftest`, `test_hd_picture.py`.

---

# Debug Session: ONE-CAMERA-RECONNECTS-OTHERS-TOO (2026-12-28)

## Symptom
- When one camera connected again, by itself or by the button, some others did too. Repaired several times, and it came back.

## Cause
- The server has two lists, running and failed cameras (from Viseron). While a camera starts, it is in neither. In the browser it vanished, and all cameras behind it moved up one place. The matrix tied each tile to its place, so every one of them opened a new stream. Other grids only changed their order.
- The number of cameras decided about streams, and it changed for that moment too.
- Since stage 5, tiles shared HD. One that went offline gave its share to another, which changed from SD to HD.
- The server itself is fine: a retry starts only the camera asked for.

## Resolution
- `lib/lastSeenCameras.ts` keeps the place for up to 2 minutes. Tiles have the camera as key. `lib/hdBudget.ts` is deleted, all tiles of a view have the same quality.
- Guards: "keeps its place" in `LiveGrid.test.tsx`, `test_only_the_failed_one_of_16_cameras_starts_again`.
- If the recorder or the network drops several channels at once, several really connect again.

---

# Debug Session: GO2RTC-KEEPS-OLD-ADDRESSES (2026-12-28)

## Symptom
- Live view on a second device buffered and kept loading. go2rtc listened on 10.11.159.13, an address the PC no longer had, and not on its present one. The log said three times that go2rtc was restarted.

## Cause
- `POST /api/restart` of go2rtc replaces the running program with itself. Windows cannot do that: the answer is 200, and nothing happens.

## Resolution
- On Windows, `Go2RTC.restart()` ends and starts the process.

---

# Debug Session: WRONG-FRAME-RATE-MAKES-RECORDINGS-JUMP (2026-12-28)

## Symptom
- Channel 13 on the real recorder: "losing video: 18.8 of 100.0 frames per second are saved". Its pieces had 9 gaps of about 4 s in 68 s, and the pictures in between were 25 ms apart. Live view was fine, and so was the stream itself (steps of 80, 40, 40 and 40 ms, no pause over 0.8 s).

## Cause
- The recorder sends no average frame rate. FFprobe then guesses `r_frame_rate` from the shortest step it saw: 25 in one try, 100 in the next.
- `_smoothing()` places each picture about one frame after the last, and at most 2.5 frames. With 100 that is 25 ms, so a camera with 50 ms per picture runs away until it is 4 s ahead and jumps back in line.
- `CameraQualityTracker` expected 100 too. It did not believe the measured 20, because that is less than half of what it expected.

## Resolution
- `_MAX_BELIEVABLE_FPS` and `_USUAL_FPS` where the guess is read, `_SMOOTHING_SLOWEST` in `_smoothing()`.

---

# Debug Session: STILLS-FROM-RECORDINGS-EMPTY (2026-12-28)

## Symptom
- The new card pictures stayed empty although recordings were there. The same call makes the HD stills of tripwire events, which had been taking the slower way over go2rtc unnoticed.

## Cause
- `-sseof -1` means "end minus 1 s". Pieces carry the time since the recorder started, and the length FFmpeg reads from them is already their end. FFmpeg adds the start once more and looks far behind the end: no picture, no error.

## Resolution
- `-seek_timestamp 1 -sseof -1` in `_ffmpeg_still_from_source()`; right for files that start at 0 too. Test with a piece made by FFmpeg: `test_still_of_a_piece_that_does_not_start_at_zero`.

---

# Debug Session: PAGES-FOLDERS-AND-LEFTOVERS (2026-12-28)

## Symptom
- `/settings/logs` blank and `/live` 400 (PAGES-CANNOT-BE-REFRESHED); no recording with forward slashes in `TNS_TEMP_DIR`; 146 MB of old pieces in `%TEMP%\tns\segments`; undoing a move to direct impossible after a restart; the card of a recorder channel did not offer to remove all channels.

## Cause
- The app keeps its pages behind `#` and loads its scripts relative to the address, so a page served at another address stays blank.
- FFmpeg on Windows does not recognise `C:/...` as a full path in `-hls_fmp4_init_filename` and appends it to the folder.
- `_get_mp4_files_to_fragment` takes only pieces that are in the playlist, and a new recorder replaces that. A crash itself leaves little: FFmpeg writes a piece when it is complete.
- The undo data was kept in memory on purpose, because it holds the recorder's login. The button existed only in the last step of the dialog.
- `/camera/<id>` does not return `source_type`, but the card used it instead of the value from the page.

## Resolution
- `page_address()` redirects to `/#/...`; `_dir_from_env()` normalises the folders; `set_aside_leftovers()` runs before the recorder starts, `FragmenterWork.save_all()` saves in the background; `helpers/direct_undo.py` saves everything but logins, and nothing at all if a password is part of an address.

## Good to know for tests
- Without `continuous: max_age` in the storage settings, TNS deletes all pieces that belong to no event within a minute. That looks like lost recordings.

---

# Debug Session: OFFLINE-RECORDER-HOLDS-UP-THE-START (2026-12-28)

## Symptom
- With no camera within reach (PC on another Wi-Fi, 16 cameras, 13 on one recorder) TNS needed 97 s to finish starting. Until then no alerts, no activity log, and adding, changing or retrying cameras waited. The log said "likely a deadlock". Cameras also came back late after an outage.

## Cause
- `setup_domains` waits until every camera has failed once. An unanswered check took about 20 s (go2rtc, then 15 s directly), and `acquire_host_slot` lets only 3 per host run: 5 rounds.
- Each attempt had a longer time limit (15, 30, 45 s ...) and a longer pause (up to 5 min), although an absent device says nothing about its streams.
- "TNS initialized" was missing in the log only because `config.yaml` sets `tns.core: warning`.

## Resolution
- `helpers/device_reachability.py`: `FFprobe.run_ffprobe` first asks the address and port (5 s at most, one question for all channels, without taking a place). No answer raises `DeviceUnreachable`; `_wait_until_device_is_back` repeats only this question every 10 s, without a new setup, log line or longer limit.
- A recorder that accepts connections and sends nothing: once 3 channels have no answer, the others step back once for 5 s. Only once, so that empty channels never keep a working one from its turn.
- Retries run in a loop. Before, each one started a thread that lived until the camera was back.
- The message about a long start names the cameras; a deadlock is suspected only if no camera explains it, or after 150 s.

---

# Debug Session: GO2RTC-OPEN-TO-THE-NETWORK (2026-12-27)

## Symptom
- go2rtc has no login, and its ports `1984` (control and video) and `8554` (video) answered on the network address of the PC. Any computer on the network could watch every camera without a TNS login and read the camera addresses with their passwords. The Windows firewall has an "allow" rule for TNS's `go2rtc.exe`, so it did not help.
- Second gap, found while planning the fix: `/live?src=A&src=B` checked the right to see B, and go2rtc delivered A. A user limited to some cameras could see all of them.

## Cause
- go2rtc listens on all addresses unless told otherwise. In the Docker version only Nginx could be reached. Phase 2, plan 2.3 (3-4 December) started go2rtc natively without a limit; PostgreSQL got one in plan 2.4.
- Found on 22 December (session "Production-grade TNS VM software", item "go2rtc lockdown") and put on the list for later.
- `/live` read `src` with `get_argument` (the last value, also from the request body) and passed the whole query on; go2rtc takes the first.
- `TNS_GO2RTC_PORT` and `TNS_GO2RTC_RTSP_PORT` changed only where TNS looks, not where go2rtc listens.

## Resolution
- `Go2RTC._config_for_go2rtc` writes `127.0.0.1` and the port into `api.listen` and `rtsp.listen` where the user set nothing. A value of the user is kept, with a warning in the log if it is open. `8555` (WebRTC) stays open: browsers on other computers need it.
- `live_proxy_handler.py` accepts one `src`, from the address only, and passes on the checked camera.
- Checked with the real `go2rtc.exe` (start, hot-add, removal, restart, 0 cameras) and with a separate TNS with login and fake cameras, opened over the PC's network address.

---

# Debug Session: RECORDING-WITHOUT-A-PICTURE (2026-12-26)

## Symptom
- After the network was away for a moment (PC asleep 11:58, other Wi-Fi 12:00), one of 16 real cameras saved only sound from 12:00:19 on. Health showed 100 %, no alert. go2rtc delivered its picture all the time.

## Cause
- FFmpeg takes the streams it finds when it opens the input, and nothing asked for a picture. That it opened while only the sound was known is the likely start; it was not reproduced.
- `_count_frames` returned `None` ("could not be counted") for a file without a video track, and that counts as fine.

## Resolution
- `Stream.recorder_map_args`, `has_only_sound`, `StreamHealthMonitor._note_no_picture`, `_kind_of_file` in `hourly_compactor.py`. FFmpeg with these arguments ends with an error on a stream with only sound, without them it goes on.

## In the same hours: "losing video" that was not true
- "Car Parking 3" stayed "losing video" for hours on a good network. It sends 20 frames per second evenly, with time stamps 40, 40, 40, 80 ms: TNS took the median step (25 per second) for its rate. `_rhythm_rate` recognises a fixed rhythm; randomly lost frames are still found (`tests/helpers/test_stream_health.py`).

---

# Debug Session: LIVE-TILES-WITH-BARS (2026-12-26)

## Symptom
- Black bars beside every picture in SD, for the third time: `contain` (bars) → `cover`, 21 December (cut off) → `contain` unless nearly equal, 23 December (bars).

## Cause
- The shape of the stream was taken for the shape of the picture. Cameras squeeze 16:9 into 704x576 for the sub stream. And some layouts had tiles of a shape no camera has (4x2 on a wide screen: 0.9:1).

## Resolution
- Tiles get the shape of a camera picture, and the picture always fills them (`fill`). Do not go back to `contain` or `cover`: change the grid instead. `videoFit.test.ts` checks every layout. LIVE-GRID-PRESETS-CROP below is replaced by this.

---

# Debug Session: DOWNLOADS-NAMED-AFTER-SERVER-PATH (2026-12-26)

## Symptom
- On Windows, a file from the timeline or an event was saved as `C__Users_..._downloads_gate-2026-12-26-07-10-00.mp4`: the whole folder path of the server.

## Cause and resolution
- `lib/api/download.ts` cut the path at `/` only. It now cuts at both kinds of slash (`tests/lib/download.test.ts`).

---

# Debug Session: TESTS-DELETED-REAL-RECORDINGS (2026-12-24, found 2026-12-26)

## Symptom
- `files`, `recordings`, `motion`, `objects` and `tripwire_events` of the installed TNS were empty, and the folder with the recordings held 23 MB. The folders changed at 22:04:06–22:04:08 on 24 December. TNS was not running.

## Cause
- `TestRoleMatrix.test_matrix` (`tests/components/webserver/test_permissions.py`) really sends `DELETE /api/v1/recordings` as an administrator. `TestAppBase` starts a whole TNS, whose storage opened the default database on port 55432: the one of the installed TNS. `delete_all_recordings` then removed the rows and the files they named.
- Found with a made-up file in a separate database, looking after every test whether it was still there.

## Resolution
- `tests/isolation.py` runs before anything of TNS is imported: own database, own config, data and temp folders, and a guard that refuses to open port 55432. `tests/test_isolation.py` checks it. The web tests also became about four times faster.

## Lessons
- A test that starts the application needs its own database before its first run. Check what `DATABASE_URL` and the folders point to, not only what the test patches.

---

# Debug Session: ENCODER-IGNORES-SAVED-ONVIF-LOGIN (2026-12-26)

## Symptoms
- The encoder screen (bitrate etc.) used the RTSP login and a guessed port even when a camera had its own saved ONVIF port/login; that fails on direct cameras with separate ONVIF users or non-default ports.

## Cause
- `onvif_encoder.py` lookups read `onvif.camera`; TNS writes and the ONVIF component reads `onvif.cameras`. Saved entries carry no host, but the resolver matched by host. The test fixture used the same wrong key.

## Resolution
- Merged per-camera view, `login="device"|"onvif"` (default keeps old behaviour for vendor APIs; ONVIF encoder endpoints use `onvif`). 103 tests pass; real config read-only check shows port 80 found.

---

# Debug Session: OLD-CAMERA-STATUS-RESTARTS-CAMERAS (2026-12-25)

## Symptom
- Live showed "Camera Disconnected" for NVR 1 and "4 / 5 Online" at 18:06:39, although TNS had it as connected since 18:06:31. The recording of that camera has a gap of 5 s at 18:06:22. The alert "5 cameras offline" stayed open long after all were back.

## Cause
1. `useCameras` loaded `["cameras"]` once and listened only to `domain/registered/camera`. After the restart of a camera the list was loaded while it was still connecting, and then not again.
2. A tile that shows a camera as disconnected calls `POST /cameras/<id>/retry` after 5, 15, 30 and 60 s. `retry_camera_domains` stopped and started a camera that was fine.
3. The first interruption came from the PC: the lid was closed, modern standby from 17:47:41 to 17:57:46.
4. Direct A had failed twice within 10 minutes, so the alert it shared with four others needed 10 quiet minutes.

## Resolution
- The list follows `*/camera/status`, is loaded again every 15 s and on focus. Automatic retries leave cameras alone that are set up and switched on. Separate `AlertBook`s for the bell and for messages.
- Checked on the copy: the analysis process of NVR 1 killed with a Live page open. The page asked for a retry, the pieces of the recording have no gap, and the tile was back after 10 s.

## Lessons
- `psutil.cpu_times()` goes on counting during modern standby, so it does not tell that the PC slept. The Kernel-Power events do.
- `HangWatchdog.start` used to publish its thread before it had started; a `stop` at that moment failed with "cannot join thread before it is started".

---

# Debug Session: PLAYBACK-STOPS-AT-DAMAGED-PICTURES (2026-12-24)

## Symptom
- A recording stopped for good at some point; clicking further along helped.

## Cause
- `MEDIA_ERR_DECODE` (`video.error.code === 3`) ends playback in Chrome and Edge. hls.js emits nothing.

## Resolution
- `setupDamageRecovery` attaches the video again at the next fragment. Found while testing: (1) browsers round positions, so "the next fragment" must begin at least 0.1 s later, or the player loops at the same place for ever; (2) `hls.currentLevel` is −1 while a player waits, so the timeline uses `latestLevelDetails`.

---

# Debug Session: RECORDER-STARTS-AND-DECODER-LOSE-VIDEO (2026-12-24)

## Causes
- `-fflags nobuffer` threw away what FFmpeg received while it analysed the stream: 2–4 s with every recorder start.
- A problem of the decoder also stopped the recorder, although that was fine.
- After a slow phase the expected frame rate was too high, so a complete recording could be reported as losing video.

## Resolution
- Recorders of copied video start without `nobuffer`; `Pipe.restart_decoder` leaves the recorder alone; a higher frame rate must last 10 minutes to become the usual one.

---

# Debug Session: PAGES-CANNOT-BE-REFRESHED (2026-12-24)

## Symptom
- Refreshing a page below the first level shows a blank page, and `/live` answers 400.

## Causes
- `frontend/vite.config.ts` uses `base: "./"`, so the scripts are looked for below the current path.
- `(r"/live$", LiveStreamProxyHandler)` in `components/webserver/__init__.py` also catches normal page requests.

## Resolution (2026-12-28)
- See PAGES-FOLDERS-AND-LEFTOVERS.

---

# Debug Session: LIVE-TILES-RETRY-LOOP-ON-H265-MAINSTREAMS (2026-12-23)

## Symptoms
- All 16 NVR channels online, but some live tiles cycle "retrying" forever; host load average 20-47 on 6 vCPU.

## Evidence
1. ffprobe: ch1/3/6/7/9/10 mainstream H.265, all substreams H.264.
2. go2rtc WS reply `codecs not matched: video:H265 => video:H264`; ch10 main MSE session reconnecting every 0-5 s.
3. Hang dump 13:14: loop thread importing httpx/h11 in `system.py` `_fetch_go2rtc_streams`; per-client SSL context 80-140 ms.
4. API test run left `front_view_only` streams in the live go2rtc.

## Resolution
- Codec mismatch / early decode failure is permanent per src; tile falls back to SD; go2rtc httpx clients skip TLS setup; pytest isolated via env dirs + free go2rtc port. See `CHANGELOG_ARCHIVE.md`.
- **Verification:** frontend 51 passed, `dist/` rebuilt; backend see `CHANGELOG_ARCHIVE.md`.

---

# Debug Session: PLACEHOLDER-CAMERAS-AND-NVR-CHANNELS-SKIPPED (2026-12-23)

## Symptoms
- After adding a CP-VNR-3216 via Add NVR on a fresh Linux install: 2 cameras shown offline although NVR credentials are correct; channels 4 and 6 never added.

## Evidence
1. `/api/v1/cameras/failed`: `camera_1`, `camera_2` — `port: Got '<port the camera listens on>'`; config.yaml still held the first-run walkthrough with NVR channels merged under it.
2. `probe_onvif_profiles`: 38 profiles, 16 channels incl. ch4 `PASSAGE ENTRY1` and ch6; ffprobe c4/c6 s0+s1 OK with the same credentials.
3. `probe_nvr_channels` 16 ch x3: random 1-3 `Connection timed out` per run (3.0 s cap); single ffprobe 1.0-3.1 s.

## Resolution
- Comments-only `DEFAULT_CONFIG`, untouched legacy template auto-upgraded; NVR probe retries timeouts once at full timeout. See `CHANGELOG_ARCHIVE.md`.
- **Verification:** 128 tests passed; live: placeholders removed (backup kept), ch4/ch6 added via `/api/v1/nvr/bulk` → 16/16 connected, 0 failed.

---

# Debug Session: ONVIF-AUTO-SCAN-MISSES-CAMERAS-BEHIND-NAT (2026-12-23)

## Symptoms
- Linux (Ubuntu 26.04, VirtualBox NAT guest `10.0.2.15`): **Scan LAN (ONVIF)** with blank Target Subnet lists 4 IP speakers, later 0 devices; no cameras/NVRs.

## Evidence
1. Raw multicast run: 11 responders on `192.168.10.x` (4 NVT speakers, 7 printers/PCs correctly filtered); minutes later the same probe got 0 replies (NAT multicast relay intermittent).
2. Auto CIDRs were only `10.0.2.0/24` (NIC) — the ARP table held only incomplete VM-internal entries.
3. Explicit `192.168.11.0/24` through the same NAT found all 18 cameras/NVRs via unicast 3702 + HTTP fallback.

## Resolution
- Multicast-responder `/24`s get a unicast/HTTP sweep; `/24`s of found devices persist in `<CONFIG_DIR>/onvif_discovery_subnets.json` and join later auto scans. See `CHANGELOG_ARCHIVE.md`.
- **Verification:** onvif discovery 25 passed, onvif API 8 passed; live: blank scan after one explicit scan returns the 18 devices.

---

# Debug Session: MOVE-TO-DIRECT-HIDES-CAMERA-ADDRESSES (2026-12-23)

## Symptom
- Move to direct left the address empty for 10 of 16 channels that were playing through the recorder.

## Cause
- `find_reachable_hosts` tried each port once for 0.35 s, and the dialog discarded the recorder's address of any camera that missed it. The slow answers are inferred from the log (a camera on the same LAN took over 2 s to answer ONVIF); the individual connection times were not measured.

## Resolution
- Second check with 2 s; addresses in this PC's network are always filled in, others are shown as text.

---

# Debug Session: PASSWORDS-IN-LOG-ON-INVALID-REQUEST (2026-12-23)

## Cause
- When a JSON body failed its schema, `BaseAPIHandler` logged the raw body and returned it in the error text. For any route that takes a login, the password ended up in `tns.log`.

## Resolution
- `_redact_secrets` masks every field whose name contains password, secret, token or setup_code; unreadable JSON is not echoed at all. Test: `test_invalid_body_does_not_echo_password`.

---

# Debug Session: GO2RTC-RESTARTS-ON-EVERY-CAMERA-CHANGE (2026-12-23)

## Symptoms
- Adding or changing one camera logged `Live go2rtc stream sync failed (400 Client Error)` and restarted go2rtc, so live view dropped on every camera for a moment.

## Cause
- `sync_streams_live` writes `go2rtc.yaml` and then PUTs the stream. go2rtc 1.9.15 patches that file itself; when the stream is already in it and its list items are not indented (ruamel's default layout), the patch gives invalid YAML and it answers `400 yaml: did not find expected key`. Reproduced: existing stream + unindented = 400; existing + indented = 200; new stream = 200 either way.

## Resolution
- `Go2RTC._create_config` writes with `yaml.indent(mapping=2, sequence=4, offset=2)`. Regression test `test_config_layout_can_be_edited_by_go2rtc`. On an isolated copy, add / move / remove keep the same go2rtc process and log no fallback.

---

# Debug Session: CAMERA-WRONG-PASSWORD-SENT-TWICE (2026-12-23)

## Cause
- ONVIF probe routes answer 401 with `onvif_auth_failed` when the *camera* refuses the login. The browser's 401 recovery (`AuthContext`) took it for an expired TNS session, refreshed the token and repeated the request, so the camera saw every wrong password twice.

## Resolution
- `AuthContext` does not refresh or retry a 401 whose error is `onvif_auth_failed`.

---

# Debug Session: SNAPSHOT-CACHE-401-WITH-AUTH (2026-12-23)

## Symptoms
- After the 13:12 restart: 43 × `401 POST /api/v1/camera/<id>/snapshot/cache` plus `Request with failed authentication` warnings in 3 minutes; the live-tile poster cache never updated.

## Cause
- `uploadCachedSnapshot` used raw `fetch` (cookies + XSRF only, no `Authorization`). Browser requests rebuild the JWT from the `Authorization` header plus `signature_cookie`; with no header there is nothing to rebuild, so the request is always 401. It was hidden while login defaulted to off; Phase 5.11 (A0) made login always on.

## Resolution
- Post through `viseronAPI` (auth header, XSRF header, 401 recovery). `LivePlayer.test.tsx` 15 passed; `tsc`/eslint clean; `dist/` rebuilt. Other raw `fetch` callers use camera-token URLs and are fine.

---

# Debug Session: SESSION-DROPS-AFTER-TOKEN-REFRESH (2026-12-23)

## Symptoms
- After a TNS restart the browser showed errors and then the login page; `tns.log` had `Access token not valid` on every request and no `/auth/token` call at all.

## Evidence
1. The second run's log shows the same thing **within one process**: at 12:01:55, two refreshes succeeded back to back (two auth-store writes each, R1→R2→R3), two more got `400 Invalid grant` (reuse grace), and the 401s continued until 12:02:03. So the token was rejected by the process that issued it; the restart was not the cause. The login was at 11:32:04, so 12:01:55 is exactly the 30 min − 10 s client refresh point.
2. The auth store holds only R3 (`used_at` 12:01:55.785). The store writes synchronously (temp file + `os.replace`) and `cookie_secret` is persisted, so server state and signing were consistent.
3. `lib/tokens.ts`: `isFetchingTokens` is never reset when a refresh throws, and the websocket called `authToken` on its own. With other tabs that makes up to three independent rotations. The client refreshes only on its stored expiry and had no 401 handling, so a dead `header.payload` + `signature_cookie` pairing persisted until the next expiry.

## Resolution
- `refreshTokens()` is single-flight, Web-Locks serialised and re-checks after waiting; a 401 forces one refresh + one retry; the websocket shares the path and retries once.
- **Verification:** 12 new vitest cases (tokens 7, AuthContext 2, websocket 3) plus the related suites pass; `tsc` and eslint clean; `dist/` rebuilt. On-site check: keep two tabs and the live grid open across a 30-minute boundary and a TNS restart; neither should log out.

---

# Debug Session: WINDOWS-UI-STALLS-GO2RTC-ON-LOOP (2026-12-23)

## Symptoms
- On Windows every page and API call could take 1.5–12 s; the same build on Linux felt instant.

## Evidence
1. curl `/api/v1/auth/enabled`: connect about 1 ms, first byte 8 ms typically but 1.3–7.5 s in stalls, so the delay was server-side.
2. py-spy dumps of the `Tornado Webserver` thread: `get_cameras_endpoint → camera.as_dict → live_stream_available → Go2RTC.configured_cameras → requests.get` (`urllib3 create_connection`, `http.client _read_status`). A 20 s profile put about 60 of 247 loop samples there; nothing else from TNS was close.
3. go2rtc `/api/streams` itself answers in about 3 ms. The cost came from 16–32 blocking calls per request in a process with about 500 threads competing for the GIL.

## Resolution
- Cached stream list with off-loop single-flight refresh (2 s), refreshed on go2rtc ready and after live stream sync; failures keep the last list.
- **Verification:** go2rtc suite 56 passed; live box `/api/v1/auth/enabled` median 8 ms / max 99 ms; `index.html` ≤ 10 ms.
- Not fixed here: on one restart, TNS died about 30 s into startup with no log or crash event, right as OpenCV logged `OpenCL: Can't initialize OpenCL context` while YOLO loaded the OpenVINO model (likely native, iGPU). It did not recur on the next start (run with `PYTHONFAULTHANDLER=1` to capture it if it does).

---

# Debug Session: ROLE-PERMISSION-LEAKS (2026-12-23)

## Symptoms
- A "Live View + Playback" (write) user could Delete All, delete single or continuous recordings, reset the people counter, start manual recording and open folders on the server.
- A "Live View Only" (read) user could reach recordings through the websocket (`subscribe_timespans`, `export_*`, `render_timelapse`) and `/files`/`/file` URLs, and could see `cameras/devices` (NVR host details).
- With no `webserver.auth` key (every fresh install, and this machine), login was off and anyone on the LAN had Super Admin rights.
- An empty camera assignment meant "no cameras" in some backend checks but "all cameras" in the UI.
- Users page: creating a user returned 500.

## Evidence
1. Mixed routes were `[ADMIN, WRITE]`; routes with no `requires_role` fell back to `METHOD_ALLOWED_ROLES` (GET open to every logged-in user).
2. Websocket commands and the static/file-key handlers checked camera assignment only, never role.
3. `WebserverConfig.auth` defaulted to `None`; `DEFAULT_CONFIG` had no `webserver:` block.
4. `auth_create` called `run_in_executor(..., assigned_cameras=..., permission_overrides=...)`, but `run_in_executor` accepts only positional args (`TypeError`).

## Resolution
- `permissions.py` + `requires_permission` + websocket `require_permission`; `/files` needs `playback.view` (fresh `tw_*` snapshot: `live.alerts`); bare camera tokens refused for gated content; guard test over every route.
- Login on by default; first-run Super Admin limited to the local socket or the setup code; `reset-admin` for offline recovery.
- `assigned_cameras` empty → `None` on store and load. `functools.partial` for `add_user`.
- **Verification:** `tests/components/webserver` 644 passed (incl. `test_permissions.py`, `TestFirstRunSetup`, `test_reset_admin.py`). See WINDOWS_GUIDE §7.

---

# Debug Session: LIVE-GRID-PRESETS-CROP (2026-12-23)

## Symptoms
- On the 8/32/128/512 matrices and the custom layouts (`3plus1`, `lshape`, `square_center`, `2plus1`), live tiles showed only the middle of each picture.

## Evidence
1. `video-rtc.js` `oninit` hardcoded `this.video.style.objectFit = "cover"`. The host/wrapper `objectFit` styles never reach the inner `<video>`.
2. On a 16:9 screen a 4x2 tile is about 0.89:1. A 16:9 camera under `cover` loses about 50% of its width. 8x6 loses about 25%; the 2x2/4x4/8x8 tiers lose about 0%.

## Resolution
- `chooseObjectFit` (cover only when it trims ≤ 8%, otherwise contain), re-checked on metadata/resize/ResizeObserver; `fit` attribute override; same rule for MJPEG (`useAdaptiveObjectFit`); black bars.
- **Verification:** `videoFit.test.ts`, player suite 63 passed.

---

# Debug Session: DOWNLOAD-ALWAYS-MP4 (2026-12-23)

## Symptoms
- Any option in the continuous-recording Download menu produced a `.mp4` file.

## Evidence
1. The built bundle sends `format`; the backend schema accepts it; FFmpeg has libx264/libx265, so codecs were really re-encoded.
2. `prepare_continuous_download` hardcoded `-f mp4`, `_sanitize_download_filename` forced `.mp4`, and the API hardcoded `Content-Type: video/mp4`. The options were codecs only, so the container could never change.
3. The instant path used `requested_format in ("copy", stored_format)`, where `stored_format` comes from the camera's current config. Stored footage on site is mixed per channel (HEVC: ch1/3/6/7/9/10; H.264: the rest), so the config is not a reliable description of a file.

## Resolution
- Container registry + `container` arg; instant path decided by ffprobe; HEVC-in-AVI → 400. See WINDOWS_GUIDE §7.
- **Verification:** backend + frontend tests; real-footage export of ch1 (HEVC) and ch11 (H.264) in every codec × container, checked with ffprobe and SSIM/PSNR against the original.

---

# Debug Session: TRIPWIRE-PHANTOM-IN-FROM-REVEALED-LEGS (2026-12-22)

## Symptoms
- ch14, 3 people walking out together: 1 IN + 3 OUT. The IN snapshot boxes one man's upper body only (legs hidden), at the doorway, away from the line.

## Evidence
1. Offline replay (yolov8n, 1280x720, 5 fps, all 5 sampling phases, with and without the occlusion hold): exactly 3 OUT, timed with the 3 live OUTs.
2. Replay trace: a confirmed far-side track with an upper-body box (h 0.22) was lost for 5 frames while its gate grew to ~0.5; the nearest near-side walker (h 0.49, 0.22 away) was refused only by the 2.0 height ratio (2.2).
3. The snapshot frame is the track's observation nearest the line, i.e. the old upper-body box, matching the live IN image.

## Resolution
- Box suddenly taller than usual/0.8 → `feet_revealed`: re-anchor side, no count, snap height EMA. See WINDOWS_GUIDE §7.
- **Verification:** object_detector 133 passed (2 new tests fail without the fix); live: watch group walk-throughs on ch14 after the next restart.

---

# Debug Session: LIVE-HD-GRID-LOADING-AND-TAB-SWITCH-SMOOTHING (2026-12-22)

## Symptoms
- Stream: HD in a 16-grid: 8 tiles play, 8 stuck on Loading; playing tiles freeze after 3-4 s; returning from another app plays smoothly for 3-4 s then freezes; switching tabs repeatedly makes it smooth on every switch.

## Evidence
1. go2rtc: every browser consumer on mainstreams (no `__sub`); `/api/v1/cameras` reports `live_substream_available: true` for all 16.
2. Loading vs playing tiles were not split by codec (4 of 8 playing were H.265), so it was decoder capacity, not codec support.
3. `video-rtc.js` watchdog: `pageActive` required `document.hasFocus()`, so recovery was off whenever another app had focus.
4. ch13 `cabac_init_idc` errors: 22 lines in one burst at stream start (18:15), none afterwards.

## Resolution
- HD decoder budget (4 tiles), watchdog gated on `document.hidden` only, startup decoder noise demoted to DEBUG for 15 s. See WINDOWS_GUIDE §7.
- **Verification:** frontend 73/73 (player + LiveGrid), ffmpeg tests 116 passed; on-site: 16-grid with HD selected should show all tiles live in SD, fullscreen tile in HD.

---

# Debug Session: TRIPWIRE-DOUBLE-COUNT-OCCLUDED-FEET (2026-12-22)

## Symptoms
- ch14: the same person counted IN twice 0.7 s apart (two snapshots of her at the line). At 1 fps: OUT/IN pairs on one walker.

## Evidence
1. Offline replay of the recorded chunks (YOLO yolov8n, 1280x720, 5 fps, ch14's tripwire config) reproduced 6/7 live crossings; the extra live IN coincided with a man passing in front of her while her feet were at the band edge (d -0.014 → -0.038, band 0.028).
2. 1 fps pairs: same frame/box in both snapshots, emitted in one update → two tracks swapped detections (gate ~3 body heights at dt=1 s).

## Resolution
- Hold side state while the box is >20% shorter than the track's usual height (feet hidden); 1 s per-track recount cooldown; run detection ≥5 fps. See WINDOWS_GUIDE §7.
- **Verification:** object_detector tests 130 passed (2 new, proven to fail without the fix); live: watch ch14 IN/OUT vs walk-throughs after the next restart.

---

# Debug Session: SCANNER-FPS-RAISE-IGNORED-ON-HOT-RELOAD (2026-12-22)

## Symptoms
- ch14 YOLO saved at 5 fps (config 18:09:43) but detection kept running at 1 fps.

## Evidence
1. Log 18:09:52: `FPS for object_detector is too high, highest possible FPS is 1.0`, then `Analysis decode ... (1.0 fps)`.
2. `FrameIntervalCalculator` clamps `scan_fps` to `camera.output_fps`; `calculate_output_fps` later sets output_fps = max(scan_fps) → circular, stale after reload.

## Resolution
- Cap at `camera.source_fps` (source stream fps) via `NVR._scanner_fps_ceiling()`. See WINDOWS_GUIDE §7.
- **Verification:** `TestNVRScannerFpsCeiling` 3/3; on-site after restart: ch14 analysis decode logs 5.0 fps and no "too high" warning.

---

# Debug Session: DELETE-ALL-FREEZES-SERVER (2026-12-22)

## Symptoms
- After Delete All every camera showed offline; Tornado stopped answering, `tns.log` stopped at 17:45:02, no recording files written; process alive at ~0 CPU.

## Evidence
1. Log: purge paused all 16 cameras at 17:43:12, 12 resumed by 17:45:02, then silence (ch2/4/1/9 never resumed).
2. `py-spy dump`: `LogPipe` thread in `StreamHandler.flush` <- `FileHandler.emit` (tns.log) holding the handler lock; 7 threads in `Handler.acquire`; 2 `tns_fragmenter_*` threads in `psutil Process.open_files` via `_get_open_files`; 3 native-only threads.
3. The purge sweep had deleted `<temp>/segments/<cam>/index.m3u8`, forcing the psutil fallback in `_get_mp4_files_to_fragment`.

## Resolution
- Fragmenter no longer uses psutil (playlist, else mtime quiet-period). Purges never stop camera pipelines and never touch the live writer folder. Hang watchdog writes thread dumps to `<config>/hang_dumps`. See WINDOWS_GUIDE §7.
- On-site re-test (18:24): all 16 cameras kept recording through Delete All (no gap); one ch14 chunk held by a reader (WinError 32) stayed as an orphan -> locked files are now queued and retried after the purge.
- **Verification:** new tests 17/17 + affected suites; on-site: Delete All with live grid open, cameras must stay online and recording.

---

# Debug Session: PEOPLE-COUNTER-STALE-AFTER-DELETE-ALL (2026-12-22)

## Symptoms
- After Delete All, the ch14 People counter still showed 733.

## Evidence
1. Log: purge paused writers 17:43:14, resumed 17:44:24, no failure logged; `delete_all_recordings` → `_purge_detection_rows` deletes `tripwire_events` (covered by `test_delete_all_recordings_resets_only_target_camera_people_counter`).
2. `useDeleteAllRecordings` refreshes at 0/2/8/20/45 s; the endpoint is fire-and-forget, so every refresh landed before the rows were deleted.

## Resolution
- Backend `{camera}/recordings/purged` + `{camera}/tripwire/crossing` events; counter/snapshot/recordings queries invalidate on them. See WINDOWS_GUIDE §7.
- **Verification:** 146 backend + 180 frontend tests green; on-site: Delete All → counter drops to 0 when the purge ends; a crossing bumps it live.

---

# Debug Session: TRIPWIRE-SNAPSHOTS-WRONG-PERSON-TIME-AND-MISSED (2026-12-22)

## Symptoms
- Trespass snapshots boxed seated people far from the line; OUT snapshots boxed people who came IN (and vice versa).
- Snapshot time did not match the crossing; some real crossings had no snapshot or count.

## Evidence
1. `_point_side` sign flip against the infinite line: the ch14 line, extended, crosses the office desks, so box jitter there counted as crossings.
2. Ungated greedy leftover association + 0.85-frame fallback + ghost inferred crossings → track IDs swapped between people; the snapshot frame came from a 16-frame ring buffer searched by that ID.
3. Snapshots/event rows were only written inside `recorder.start()`/promote → recording off or a pending start dropped/overwrote them; OD/NVR threads raced on `pending_crossing_captures` extend/clear.
4. UI time = JPEG mtime (async write time); ch14 YOLO 1 fps on CPU (4-20 s infer spikes). The camera OSD itself runs ~53 s behind the PC.

## Resolution
- Rewritten tracker (Hungarian + scale gate, tentative/confirmed, lost TTL, two-stage confidence), segment-intersection + hysteresis rule, `line_mode` / `jitter_sensitivity`; `tripwire_capture.py` writes `tw_<ms>_<seq>_<dir>.jpg` + the DB row at the crossing, independent of recording; NVR only links clips via a `SimpleQueue`. OpenVINO best-device YOLO (Iris Xe 18.8 ms/frame). See WINDOWS_GUIDE §7.
- **Verification:** backend tripwire/capture/NVR/recorder/API/config suites green; frontend vitest green; on-site: walk across the line both ways (also with recording trigger off), compare snapshot count with the people-counter delta.

---

# Debug Session: LIVE-GRID-MAINSTREAM-AFTER-WEBRTC-ERROR (2026-12-22)

## Symptoms
- After a reload every live grid tile was pulling the HD mainstream (`cp_vnr_3216_chN`, no `__sub`) instead of the substream; one H.264 tile was on MSE.

## Evidence
1. go2rtc `/api/streams`: 14 WebRTC + 2 MSE consumers, all on mainstream names.
2. `video-stream.ts` `onmessage.stream` called `localError` for every `error` message, before/independent of `video-rtc.js`'s non-fatal WebRTC handling.
3. `LivePlayer.tsx`: `activeTier === "sub" && hasError` marks the substream failed (`failedSubKey`) → tile switches to `main` and stays there.

## Resolution
- `video-stream.ts` no longer reports `error` messages; `video-rtc.js` treats WebRTC errors as non-fatal whenever MSE carries the stream. See WINDOWS_GUIDE §7.
- **Verification:** player tests 55/55 (+3 regression); on-site: reload grid, go2rtc consumers should be on `__sub` streams.

---

# Debug Session: LIVE-EDGE-FIGHTING-LOGIC + WEBRTC-REBIND (2026-12-22)

## Symptoms
- MSE tiles sped up/slowed down to catch up instead of skipping; a moved tile stalled right after reattach.
- 7 of 16 tiles fell back to MSE on the first WebRTC-first cut; abandoned WebRTC consumers lingered in go2rtc.
- After a wifi reconnect the host IP changed (192.168.11.91 → 192.168.10.46); go2rtc kept WebRTC UDP bound to the startup IPs.

## Evidence
1. `computeLiveMsePlaybackAction`: 1.06x for 1.0–1.5 s lag; 1.2x branch unreachable (>1.5 s already jumped); explicit snap used a different 1.0 s gate.
2. `connectedCallback` set `currentTime = seekable.end` (zero cushion) → immediate `waiting` stall.
3. All 16 substreams H.264 (go2rtc producer medias) → fallback was the 5 s single budget, not codec.
4. go2rtc v1.9.15 source: consumer removed only on PeerConnection `closed`; pre-ICE abandon waits for pion `failed` (~30 s); `newUDPMux` binds per `filters.NetIPs()` once at startup when listen host is empty.

## Resolution
- Skip-only live edge (no rate changes), one skip function, cushioned reattach; two-stage WebRTC budget (8 s connect / 12 s first frame); 3 s `disconnected` grace; go2rtc host-address watcher restarts go2rtc after a persistent IPv4 change. See WINDOWS_GUIDE §7 `Live view` follow-up.
- **Verification:** frontend player tests 52/52, go2rtc + reload + cross-platform backend tests 67/67. On-site: reload grid and confirm 16 WebRTC consumers; IP-change rebind needs a server restart to load the watcher.

---

# Debug Session: LIVE-GRID-FREEZE-MSE-ROOT-CAUSE (2026-12-22)

## Symptoms
- **Expected:** 16-tile live grid plays smoothly like the NVR's own screen / vendor VMS.
- **Actual:** tiles freeze/buffer, fall behind live, and reconnect; needed skip-to-live workarounds.

## Evidence
1. `streamUtils.resolveLiveStreamMode` forced `"mse,hls"` for grids > 4 tiles; only ≤4 tiles / fullscreen tried WebRTC.
2. MSE plays from a buffer on its own clock: a late chunk → `waiting` freeze, then permanent lag (VOD semantics).
3. Every MSE byte is relayed by `live_proxy_handler.py` inside the Tornado process (same GIL as YOLO, frame readers, API). Soak: Python ≈1.7 cores avg, ch14 YOLO infer up to 14 s.
4. 16 substreams pulled directly from go2rtc for ~22 min: no frame gaps > ~1 s, so source (NVR) and go2rtc deliver steadily; the stall is downstream (relay + MSE).
5. Source GOP already 2–3.3 s (earlier LAPI/ffprobe probe), not the cause.
6. One all-channel event at 15:40 (motion timeouts, then all 16 frame readers `-138` within ~2 s) — host-wide or NVR-wide pause; per-stream data for it was lost when the soak was stopped early.

## Resolution
- **Root cause:** live grid used the browser's VOD buffer (MSE) via a Python relay instead of a real-time path.
- **Fix:** WebRTC-first at every grid size with MSE fallback on the same socket (see WINDOWS_GUIDE §7 2026-12-22 `Live view`). WebRTC media bypasses Python.
- **Verification:** unit tests (WebRTC-first, fallbacks, sticky, frozen-feed); on-site confirmation pending: reload the live grid and check go2rtc consumers show `webrtc` per substream, then a soak.

---

# Debug Session: WINDOWS-BACKEND-SUITE-54-FAILURES (2026-12-22)

## Symptoms
- **Expected:** the backend pytest suite passes (or correctly skips) on Windows, as on Linux.
- **Actual:** 54 failed + 2 errors on Windows (2549 passed).

## Evidence
1. POSIX-only mechanics: `forkserver` context / `os.getsid` / `/proc/self/fd` / `pass_fds` / `signal.SIGHUP`; legacy `ChildProcessWorker` pickles itself (`threading.Lock`) under `spawn`.
2. Path asserts hard-coded `/` where product uses `os.path.join`; `NamedTemporaryFile` unlinked while open (WinError 32); NTFS can't create a `"`/CR/LF filename.
3. Windows clock: 99.98% of back-to-back `datetime.now()` calls are identical → `Filter` first-store tie and `time.time()` vs µs-truncated `utcnow().timestamp()` bracket failure.
4. `datetime.fromtimestamp(1e11, tz=utc)` → `OSError: [Errno 22]` on Windows only (events API 500).
5. `SNAPSHOT_REFERENCE_MODELS[...]` `KeyError` for analytics snapshot subcategories reproduced via a new two-tier move test.
6. `TieredFileHandler` joins a URL path (`/`) onto a native root → mixed separators; `relpath()` is native → DB lookup in `search_file` never matched on Windows.
7. Components API: compute-pref injection did `_sanitize_yaml_with_secrets` → `_restore_secret_tags` for every component, discarding ruamel comments.
8. `test_setup_core_default` bound the real `:8888` held by a running dev instance (WinError 10048).

## Resolution
- **Root cause:** mix of POSIX-only tests without skips, non-portable test asserts, stale expectations after intended product changes, and five genuine product bugs (Windows timestamp range, analytics tier-move KeyError, mixed-separator DB lookup, YAML comment loss, clock-resolution first-store).
- **Fix:** see WINDOWS_GUIDE §7 2026-12-22 `Test hygiene`. New helper `tns.helpers.utc_from_timestamp`; guarded `_follow_move`; `normpath` in `search_file`; injection only rebuilds the section when it changed; `Filter._last_stored=None` sentinel.
- **Verification:** all previously failing tests pass or are skipped with a reason on win32; new tests for `utc_from_timestamp`, analytics snapshot moves, reload removed-component skip; full suite on Windows: **2612 passed, 12 skipped, 0 failed**; the only 2 errors are collection errors for optional packages absent from this venv (`hailort` → `test_hailo_process.py`, `pytest-alembic` → `test_migrations.py`).

---

# Debug Session: ON-SITE-NVR-PROBE-CORRECTS-GOP-DIAGNOSIS + TEST-ISOLATION (2026-12-22)

## Symptoms
- **Expected:** "Optimize All Substreams" reaches the site NVR through its native API; the backend and frontend test suites pass on any machine.
- **Actual:** The native path returned "unsupported" for the site NVR. Two `test_cameras_add.py` tests, `test_onvif_api.py::test_discover_endpoint_returns_devices_and_validates_input` and a `RecordingSettings.test.tsx` per-camera test failed on this dev box.

## Evidence
1. Read-only probe of the NVR: every Dahua CGI (`/cgi-bin/*`) and Hikvision ISAPI path returns 404; `/LAPI/V1.0/System/DeviceInfo` answers (`CP-VNR-3216`, Uniview serial format). The recorder is a **Uniview OEM**, not Dahua — CP Plus ships both. Its RTSP paths (`/unicast/c<N>/s0/live`) are Uniview's format too.
2. `resolve_adapter()` returned the Dahua adapter for brand hint "CPPLUS" **without probing**, so on this NVR every read would have failed and Uniview could never be tried.
3. LAPI `GET /LAPI/V1.0/Channels/<ch>/Media/Video/Streams` reports substream (StreamType 1) GOP of 2.0–3.3 s on all 16 channels; `ffprobe` on the live substreams confirms keyframes every 2.0 s (ch1) / 3.33 s (ch4, ch11) with the **first keyframe ≤0.1 s** after connect. The earlier "9–20 s substream GOP" diagnosis does not hold for this site any more.
4. `_add_camera_to_config` applies saved recording defaults from the `.tns` store; tests did not isolate `STORAGE_PATH`, so they read (and wrote camera-source metadata into) the developer machine's real store. The discover handler merges hosts from the real `CONFIG_PATH` into `hint_hosts`.
5. The per-camera mode presets became a "Recording Mode Preset" select; the test still clicked a removed button and looked for removed "Camera 1: <mode>" text.

## Resolution
- **Root cause:** wrong-dialect assumption plus a brand hint trusted without probing; test leakage into machine state; a stale UI test.
- **Fix:** new `tns/helpers/camera_control/uniview.py` (LAPI read/write, recorder channels or standalone channel 0, PUT mirrors the read body with only substream fields changed, LAPI `StatusCode` checked); `resolve_adapter` now only *orders* probes by brand hint. Global autouse `isolate_storage_path` fixture in `tests/conftest.py` (reuses `patch_storage_path`); `test_onvif_api.py` points `onvif.CONFIG_PATH` at a temp path; `RecordingSettings.test.tsx` drives the preset select and asserts the camera selector's mode label. `ClipsSnapshotsToggle.test.tsx` aligned with the intentional strict IN/OUT direction filter.
- **Not done (deliberate):** no GOP was written to the site NVR — measured GOP is already 2–3.3 s with an immediate first keyframe, so a write would buy little at a higher bitrate. Remaining live-view slowness here points at host load (CPU YOLO, concurrent pulls), not the source GOP.
- **Verification:** real-device read-only check selects `uniview` with hint "CPPLUS" and reads all 16 channels matching ffprobe; 5 new/updated synthetic adapter tests; previously failing tests pass.

---

# Debug Session: LIVE-VIEW-STILL-FREEZES-AFTER-5.15 (2026-12-22)

## Symptoms
- **Expected:** Live view behaves like a vendor VMS — never sits buffering; on a hiccup or window switch it resumes at *now*; tiles open in about a second.
- **Actual:** Tiles still froze/buffered after Phase 5.15; on a stall the tile visibly reloaded ("cameras start coming again"); the box slowed down progressively.

## Evidence
1. Live `config.yaml`: all 16 cameras are channels of one NVR (one host, channel-templated paths), every channel `continuous_recording: true`, `yolo` `scan_on_motion_only: false` → ~16 mainstream + 16 substream RTSP pulls from one NVR plus always-on 16-ch CPU YOLO.
2. `video-rtc.js`: lag of 1–4 s crawled back via `playbackRate` 1.06–1.2x (`MSE_LIVE_JUMP_GAP_SEC = 4.0`), which reads as buffering; a ≥4 s stall called `_recoverStream("stalled")` → full WS teardown + reconnect (the visible reload) instead of a snap to live.
3. Removed tiles kept their WS (and therefore their go2rtc consumer + NVR substream pull) for `DISCONNECT_TIMEOUT = 30000` ms; layout flips stacked abandoned pulls on the NVR.
4. NVR substream GOP is 9–20 s and the NVR rejects ONVIF encoder writes (read-only), so the source-side fix needed the vendor's native HTTP API.
5. Phase 5.15 budgets bind only subscribers that declare one; none do in production, so 5.15 alone could not change live behaviour.

## Resolution
- **Root cause:** client recovery reconnected instead of skipping to live; abandoned tiles held NVR pulls for 30 s; long-GOP substreams with an ONVIF-read-only NVR; analytics running on every frame.
- **Fix (Step L):** jump-first stall handling with one-shot escalation; lower jump gap; 2 s release grace; motion-gated default for the custom fallback; native Dahua/CP-Plus CGI + Hikvision ISAPI short-GOP writer (GOP-only, skip-if-optimal, read-back verified) behind the existing one-click optimizer with automatic ONVIF→native fallback; topology tag on devices.
- **Verification:** synthetic tests (watchdog jump/escalate/guard-reset/dead-feed; detach vs DOM move; 23 adapter/topology cases incl. read-only, not-persisted, unknown fps, per-channel isolation); frontend tsc/eslint clean; `dist/` rebuilt. **Pending on-site:** run "Optimize All Substreams" against the real NVR and confirm first frame ≈1 s and a 30-min grid without buffering.

---

# Debug Session: STARTUP-DEADLOCK-AND-DOUBLE-LAUNCH-COLLISION (2026-12-21)

## Symptoms
- **Expected:** `localhost:8888` loads; TNS finishes startup and serves the UI.
- **Actual (two distinct failures):**
  1. **Startup deadlock:** process alive, port 8888 LISTENING, but every HTTP request timed out (HTTP 000). The worker burned only 0.1s CPU over 4s (idle-blocked, not overloaded) and the log froze for ~3 min mid-startup after "Analysis decode … uses software" + "Resuming recording writers after purge" for several cameras. `initialized_event` was never set.
  2. **Double-launch collision:** after a restart, a second `npm run dev` was started on top of the first. The two instances fought over the internal `multiprocessing` manager socket → `OSError [WinError 10048]` crash loop in `storage_subprocess` / `queue_manager` (`thread_watchdog` logged "Thread … is dead, restarting" repeatedly). The Tornado server still returned HTTP 200, so the page "loaded" but storage/cameras were dead underneath.

## Evidence
1. `netstat` showed 8888 listening; `curl` timed out (HTTP 000, 8s). Worker CPU delta ≈ 0.1s/4s → blocked, not spinning. Disk had 97 GB free (not a full-disk stall). Log `LastWriteTime` was ~3 min stale at camera ch8.
2. Process enumeration showed **two** `dev.mjs` trees (PIDs 3028 & 16824) and two npm wrappers → two concurrent instances. The bg-task log carried the repeating `WinError 10048` traceback from `subprocess_worker.start_server` → `managers.get_server` → `SocketListener` → `bind`.
3. Static review: `ffmpeg/camera.py` `pause_recording_writers` and `resume_recording_writers` both hold `_frame_reader_lock` (an `RLock`) while stopping/starting pipeline threads and the fragmenter; thread joins there carry timeouts, so the hang is more likely a cross-thread lock-ordering issue between a purge-executor pause and the startup resume than an unbounded join.

## Resolution
- **Double-launch (fixed):** `scripts/dev.mjs` now probes `127.0.0.1:<TNS_PORT|8888>` (short `node:net` TCP connect) before spawning and exits 1 with a clear message if an instance already answers (`--force` to override). Skipped for the in-process supervisor restart path (`_supervise()` relaunches `python -m tns` directly). Verified: second launch refused, running instance untouched.
- **Startup deadlock (instrumented, root cause not yet confirmed):** the hang is intermittent and could not be reproduced on demand, and no thread dump existed from the frozen run. Added `_arm_startup_stall_watchdog()` + `_dump_all_thread_stacks()` in `tns/__init__.py` (armed at the top of `setup_tns`): a daemon thread dumps every live thread's stack to `tns.log` if `initialized_event` is not set within `TNS_STARTUP_STALL_DUMP_SEC` (90s), re-dumping up to 3×. Next time the deadlock occurs, the dump will pinpoint the exact wedged frames (hypothesis: `_frame_reader_lock` under purge). Operational recovery meanwhile: fully kill all TNS processes (both instances) and start exactly one.
- **Verification:** `py_compile` clean; `_dump_all_thread_stacks` self-test logged the MainThread stack; dev.mjs guard exits 1 against a live instance; single clean instance came up HTTP 200 with 16 cameras.

---

# Debug Session: LIVE-VIEW-FALSE-RECONNECTS-AND-LONG-GOP-NO-SHOW (2026-12-21)

## Symptoms
- **Expected:** Live view streams seamlessly like a commercial VMS — tiles show quickly and keep playing when the user switches browser windows/apps.
- **Actual:** (1) Tiles "buffer a lot" and some cameras never show up (stuck on Loading). (2) Every time the user switched windows, the tiles visibly reconnected ("the cameras start coming" again).

## Evidence
1. `liveplayer/video-rtc.js` `_startWatchdog` paused stall/feed recovery only on `document.hidden` (tab switch). An Alt-Tab / window switch keeps the tab `visible` (`document.hidden === false`), but the OS throttles the backgrounded window's `<video>` decode, so `currentTime` stops advancing; after `LIVE_STALL_RECOVERY_MS` (4s) the watchdog fired `_recoverStream("stalled")` for every tile → "Reconnecting" on return.
2. The no-frame branch recovered a stream at `LIVE_FEED_TIMEOUT_MS` (8s) whenever `readyState < 2`. NVR substreams on this box have a 9–20s keyframe interval (documented in CLAUDE.md gotchas), so a fresh tile was torn down and restarted before its first keyframe ever arrived — an infinite reconnect loop that never painted a frame.
3. `visibilityCheck` was already `false` (set in `video-stream.ts` before `super.oninit()`), so the tab-hidden teardown path was NOT the cause — the watchdog was.

## Resolution
- **Root Cause:** Watchdog recovery timing. It treated OS-throttled background decode as a stall (false reconnect on window switch) and treated long-GOP first-keyframe latency as a dead feed (cameras never show).
- **Fix (`viseron/frontend/src/components/player/liveplayer/video-rtc.js`):**
  1. Broadened the watchdog's inactive-page guard from `document.hidden` to `pageActive = !document.hidden && document.hasFocus()`. While inactive: stay connected, skip recovery, refresh `_lastVideoProgressTS`/`_lastMediaTS`; on the first active tick after returning, snap to live via `_mseJumpToLive()` (tracked by new `_lastPageActive` flag).
  2. Added `LIVE_FIRST_FRAME_TIMEOUT_MS = 25000`; the no-frame branch now waits this first-frame budget (while packets flow, `readyState < 2`) before recovering. The 8s feed-timeout still catches a genuinely dead feed (WS open, no packets).
  3. `video-rtc.d.ts` exports the new const. No camera fps/GOP auto-bump (policy unchanged — real fix is the future Camera Control Plane).
- **Verification:** `node --check` clean; LivePlayer tests 15/15 (`--pool=forks`); `dist/` rebuilt. OS guides Item 91.

---

# Debug Session: WINERROR-32-LOG-ROLLOVER

## Symptoms
- **Expected:** `npm run dev` rotates `tns.log` cleanly and starts TNS Surveillance on `http://localhost:8888/`.
- **Actual:** `python -m tns` crashes immediately inside `enable_logging()` -> `_setup_logging()` -> `file_handler.doRollover()` -> `os.rename(...)` with `PermissionError: [WinError 32]`.
- **Errors:** `PermissionError: [WinError 32] The process cannot access the file because it is being used by another process: 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log' -> 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log.1'`

## Evidence
1. `Get-CimInstance Win32_Process` showed 33 orphaned processes whose `ParentProcessId = 22628` (plus 6 earlier orphaned `ffmpeg.EXE` processes writing to `%TEMP%\tns\segments\...`): 17+ `multiprocessing.spawn` Python workers, their `ffmpeg.exe` children, and `go2rtc.exe` — while `Get-Process -Id 22628` confirmed parent PID `22628` was dead and port `8888` was not listening.
2. Each `multiprocessing.spawn` worker calls `enable_child_logging()`, holding an open Windows file handle on `tns.log`.
3. `scripts/dev.mjs` called `child.kill("SIGINT")` on `Ctrl+C`, which on Windows invokes `TerminateProcess` (hard-killing only the parent Python process without letting `tns.shutdown()` stop its child tree).
4. `viseron/tns/helpers/logs.py` called `file_handler.doRollover()` unconditionally with no `PermissionError` guard.
5. `viseron/tns/__main__.py` ran `enable_logging()` before `kill_zombie_processes()`, and `kill_zombie_processes()` in `viseron/tns/helpers/__init__.py` only matched POSIX `setproctitle` prefixes (`tns_`, `ffmpeg_`), missing Windows `--multiprocessing-fork` orphans and `ffmpeg.exe` orphans.

## Resolution
- **Root Cause:** On Windows, `scripts/dev.mjs` calling `child.kill("SIGINT")` invoked `TerminateProcess`, leaving `multiprocessing.spawn` workers, `ffmpeg.exe`, and `go2rtc.exe` orphaned holding `tns.log`. On next start, `enable_logging()` crashed with `WinError 32` before `kill_zombie_processes()` ran, and `kill_zombie_processes()` did not detect Windows orphans.
- **Fix:**
  1. `viseron/tns/helpers/logs.py`: Added `SafeRotatingFileHandler(RotatingFileHandler)` catching `PermissionError` during `doRollover()` (warns on `stderr` and continues logging to `baseFilename` instead of crashing).
  2. `viseron/tns/helpers/platform.py`: Added `attach_windows_job_object()` (`JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_BREAKAWAY_OK`, no-op on non-Windows) so any crash or hard kill on Windows automatically terminates all child workers, `ffmpeg.exe`, and `go2rtc.exe`.
  3. `viseron/tns/helpers/__init__.py`: Extended `kill_zombie_processes()` to detect and clean up orphaned Windows `--multiprocessing-fork` Python workers (dead `parent_pid`, matching `cwd`) with their recursive child trees, plus orphaned `ffmpeg.exe` processes targeting `TEMP_DIR`, waiting up to `2.0s` (`psutil.wait_procs`) for handles to release.
  4. `viseron/tns/__main__.py`: Call `attach_windows_job_object()` and `kill_zombie_processes()` before `enable_logging()` in `main()`.
  5. `scripts/dev.mjs`: On Windows, let the first `Ctrl+C` (`SIGINT`) propagate via native console `CTRL_C_EVENT` for graceful `tns.shutdown()`, and force-kill the process tree (`taskkill /PID <pid> /T /F`) on a second `Ctrl+C` or `SIGTERM`.
  6. `viseron/tests/helpers/test_logs.py`: Added `test_enable_logging_tolerates_locked_log_file_on_rollover`.
- **Verification:** Stopped all 33 orphaned processes from PID `22628`; live `kill_zombie_processes()` caught & stopped 6 older orphaned `ffmpeg.EXE` processes; `attach_windows_job_object()` returned `True`; `node scripts/dev.mjs --check` exited `0`; `ruff check` passed (`0` errors); `pytest tests/helpers/test_logs.py` passed (`17/17`).

---

# Debug Session: GLOBAL-APPLY-ALL-WIPES-TRIPWIRE (2026-12-21)

- **Trigger:** Switching global motion engine `onvif` -> `mog2` with `apply_to_all_cameras: true` wiped `yolo:` and `tripwire:` from `config.yaml` (dropping `cp_vnr_3216_ch14` tripwire line, `trespass`, and `people_counter`).
- **Root Cause:**
  1. `_apply_profile_to_camera_in_data()` (`viseron/tns/helpers/recording_config.py`) unconditionally overwrote every camera's `yolo`, `tripwire`, and `fastalpr` (`lpr`) entries during global `update_recording_settings(..., apply_to_all_cameras=True)` saves, then pruned `yolo:` via `_prune_empty_yolo_root(data)`.
  2. When `recording_settings` store lacked `defaults`, `get_recording_settings()` copied `first_cam["analytics"]` into global defaults, risking cloning one camera's tripwire onto all other cameras.
- **Fix:**
  1. Added `_camera_has_tripwire_analytics()` and `_camera_has_lpr_analytics()` plus `preserve_existing_analytics` flag on `_apply_profile_to_camera_in_data()` (`recording_config.py`); `update_recording_settings()` defaults `preserve_camera_analytics=True` so global apply-to-all preserves per-camera `tripwire` (`trespass` / `people_counter` + line) and `fastalpr` (`lpr`) overrides while still updating `recorder` and `motion_detector` (setting `scan_on_motion_only=False` if `effective_engine == "none"`).
  2. Fixed `get_recording_settings()` to use `_default_analytics()` when `saved_defaults` is absent (never copying `first_cam["analytics"]`).
  3. Added optional `preserve_camera_analytics` to `RECORDING_SETTINGS_SCHEMA` (`api/v1/recording.py`) and updated `RecordingSettings.tsx` warning copy.
  4. Added regression test `test_apply_to_all_motion_switch_preserves_tripwire_and_lpr` (`tests/helpers/test_recording_config.py`) and restored `cp_vnr_3216_ch14` `yolo:` / `tripwire:` in live `%LOCALAPPDATA%\TNS\config\config.yaml`.

---

# Debug Session: TRESPASS-SNAPSHOT-DUPLICATES-AND-MIXED-DIRECTION (2026-12-21)

- **Trigger:** Recordings → Trespassing → "Trespassed Events Only" showed near-duplicate snapshots, crowd shots where nobody was at the tripwire line, and an IN/OUT direction filter that still showed a visual mix of in- and out-steps.
- **Root Cause:**
  1. **Phantom crossings:** `TripwireTracker.update()` (`viseron/tns/domains/object_detector/tripwire.py`) counted a crossing on *any* feet-side sign flip. At sparse YOLO FPS a seated person whose bbox jitters a few pixels across the line flips sign repeatedly → false crossings and false snapshots.
  2. **Duplicate crossings:** debounce was per `track_id` only; a lost + re-acquired track (common at ~1 FPS) re-fired the same physical pass, and the inferred-crossing path could double-fire alongside the real one.
  3. **Unreadable / mixed snapshots:** `_maybe_write_analytics_snapshots()` (`domains/camera/recorder.py`) drew *every* `objects_in_fov` box, never drew the tripwire line, and never marked the crosser — so every snapshot looked like the same crowd and an IN-filtered snapshot still visibly contained OUT-crossers. The saved frame was also picked at the smallest `|signed_side|` (right *on* the line), where the crosser's side is ambiguous.
- **Fix:**
  1. **Margin gate** — a sign flip now counts only when `|perp(prev_side)|` and `|perp(side)|` are both ≥ `CROSS_MARGIN` (0.02 normalized, via precomputed `_line_len`), killing on-line jitter.
  2. **Spatial-temporal de-dup** — `_register_crossing(feet, now, direction)` + `_recent_crossings` suppress a crossing within `CROSS_DEDUP_RADIUS` (0.08) of a prior one inside `CROSS_DEDUP_WINDOW_SEC` (2.0 s), regardless of `track_id`/direction; applied to both the continuous and inferred branches, so `tripwire_events` and the People-counter total are accurate too.
  3. **Direction-correct moment** — `_pick_exact_crossing(..., direction)` prefers the frame where the crosser is on the crossing's destination side (IN → negative, OUT → positive) nearest the line, and returns the crosser bbox; `PendingCrossingCapture` gained `line` + `crosser_bbox`.
  4. **Highlight render** — new `draw_tripwire_line` / `draw_faded_objects` / `draw_crossing_highlight` (`viseron/tns/helpers/__init__.py`); `_maybe_write_analytics_snapshots` draws the line, fades other people, and highlights only the crosser with an IN/OUT label when given a valid `crosser_bbox` (shape-validated via `_valid_crosser_bbox` / `_valid_tripwire_line`; falls back to the prior all-boxes render otherwise). NVR (`components/nvr/nvr.py`) stages `_analytics_trigger_line` / `_analytics_trigger_crosser_bbox` and threads them through the active-recording promoter chain, mirroring `_analytics_trigger_direction`.
  5. Added/updated tripwire tests (`test_exact_crossing_frame_picked_on_destination_side`, `test_jitter_within_margin_emits_no_crossing`, `test_dedup_collapses_rapid_recrossings_at_same_spot`, `test_consecutive_crossings_queue_distinct_shared_frames`) and recorder render tests (`test_maybe_write_highlights_crosser_and_draws_tripwire_line`, `test_maybe_write_ignores_invalid_tripwire_overlay`) — 84 affected tests pass.
- **Note:** Only crossings detected *after* a backend restart use the new logic; snapshots already written and the current counter value do not change retroactively.
