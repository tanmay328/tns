---
status: resolved
trigger: "PermissionError: [WinError 32] The process cannot access the file because it is being used by another process: 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log' -> 'C:\\Users\\ACER\\AppData\\Local\\TNS\\config\\tns.log.1'"
created: 2026-12-09T13:07:36+05:30
updated: 2026-12-09T13:14:00+05:30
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

# Debug Session: PLAYER-STOPS-IN-A-PAUSE (2026-12-25)

## Symptom
- "This recording gets stuck when I skip a bit forward or backward": Direct B, 5:09–6:00 PM. The video stayed at `readyState` 1, `seeking`, with 1000 s "buffered".

## Cause
- The PC slept from 17:47:41 to 17:57:46 while the recorder of this camera stayed connected. With arrival times as timestamps, the last frame before that lasted 605 s, so one HLS fragment had `#EXTINF:605`. Any position inside it has no picture.

## Resolution
- `cut_out_pauses` for new pieces, `_shorten_pauses` for joined files while they are played. Checked in the browser with 18 skips around the pause, all played on.

## Still open
- Downloads of an hour that was joined before this fix still contain the pause as a still picture. A piece of the current hour with a pause of 2–10 s is only corrected once the hour is joined.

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

# Debug Session: MEMORY-CLEAN-UPS-STOP-ALL-THREADS (2026-12-25)

## Symptom
- Five pauses of the whole process in about 80 minutes on the test copy, 1.0–1.5 s, after the fixes of WEB-SERVER-PAUSES. Three of them with one busy thread and 25,000–40,000 page faults, two (00:58:57, 01:42:51) with no CPU time and 7–8 page faults.

## Cause
- Python's garbage collector holds the lock for a whole collection. A full one looks at about 330,000 objects once PyTorch is loaded: 0.16–0.27 s when they are in RAM. TNS had 1.5 GB in use and 0.27 GB in its working set, so most of them had to be brought back first. The thread that happens to trigger it looks guilty, for example one that makes playlists or imports PyTorch; none of the playlist and slicing steps holds the lock for more than 0.04 s.
- The recorder reported "cleaned up its memory for 0.0s" in 6 of 6 tries. The thread that waited gets the lock before the `gc.callbacks` "stop" call runs.

## Resolution
- `keep_clean_ups_short()` after the start (`gc.freeze`), again after a slow full collection, and `gc.unfreeze` when a camera is unloaded. `CleanUpTimer.seconds` includes a collection whose end is not reported yet.

## Still open
- Rare pauses of 0.5–1.4 s without CPU time are not explained (00:58:57, 01:42:51, and 0.7 s at 02:38:52 with the PC 7 % busy). They look like a wait for the drive with the lock held. In the next 14 minutes, with all test suites running next to TNS and `py-spy record --gil` looking for the thread that holds the lock, there was no pause of 0.3 s or more, so there is no proof. If they matter on site, repeat that recording there.

## Lessons
- `faulthandler.dump_traceback_later` with a limit below the poll time of the hang recorder writes the stacks while all threads run, and crashed TNS (exit code 139). Keep it well above.

---

# Debug Session: WEB-SERVER-PAUSES (2026-12-24)

## Symptom
- All live pictures stood still together, for 1–2 s many times a day, and for 14–16 s on 2026-12-23 and on the morning of 2026-12-24.

## Causes
1. **A slow drive stopped all of TNS (Windows).** Python keeps its lock during the last step of `os.listdir` (`FindClose`) and during `os.utime` (`SetFileTime`, `CloseHandle`). File access on this PC hangs for up to 2 s now and then, for all programs at once, at any priority. Every recorder lists its folder all the time, so it was only a matter of time until one of them hung at the wrong moment.
2. Files were fingerprinted and opened on the event loop. A virus scanner checks a new file when it is opened for the first time.
3. `requests` loaded the certificate store again for each call to the local go2rtc, about 1 s of CPU time, every 2 s while Settings → Health was open.
4. Windows can leave the thread that holds Python's lock without a processor: under bursts of load up to 1.3 s at normal priority, 0.09 s with one step more.

## How cause 1 was found
- Small programs that only wait, only compute, or only use files ran side by side at three priorities. Only the last kind hung, all at the same second.
- One process per file call, with a second thread that only ticks: of about 25 calls that were hit by a hang, the tick stopped only for `os.utime` and `shutil.copystat`. `os.listdir` passed that test, because the hangs hit its first step.
- `py-spy record --gil --format chrometrace` on the running TNS: during a standstill of 1.1 s the lock was held by a recorder thread in `os.listdir`. Python 3.12's `posixmodule.c` shows that `FindClose` is not wrapped in `Py_BEGIN_ALLOW_THREADS` there, but is in `os.scandir`.

## Resolution
- `list_names`, `set_file_time`, `move_file` in `helpers/platform.py`, `os.walk` in `_get_mp4_files_to_fragment`; a test fails if the recorder uses the old calls again. Afterwards the drive hung 39 times for 1–2 s in ten minutes of tests without a single standstill; before, there were six under a similar load.
- `send_file` and `NonBlockingFileHandler` read files on their own threads; calls to the local go2rtc do not load certificates; `prefer_python_threads` (Windows).

## Still open
- The 14–16 s freezes were not seen again. Cause 1 fits them (one of the five recordings shows a recorder at that very line), but the lists of threads were cut off, so it cannot be proven afterwards. If it happens again, look in `<config>/hang_dumps`: "All of TNS stood still" with a busy thread names the culprit; with little CPU time, look for a file call.
- Why file access hangs on this PC is not known: the drive is 91 % full, a virus scanner runs, and it happened most while databases were writing. Recordings lost nothing meanwhile (8100 of 8100 frames per camera in five minutes with several hangs), because FFmpeg writes them itself.
- On this PC Intel's `esrv_svc` ("Energy Server Service queencreek", from the Intel Computing Improvement Program) runs at high priority (base 13) and permanently uses about two of the fast cores. TNS does not need it.
- `realpath` on the event loop took 0.2–0.47 s in rare cases.

## Lessons
- `faulthandler` lists only the 100 newest threads. The event loop and the main thread are the oldest, so they are missing on a real system.
- A test that needs a quiet process must start its own: other tests leave threads behind.

---

# Debug Session: JOINING-AND-EXPORTS-LOSE-VIDEO (2026-12-24)

## Symptom
- Joined hours, downloads and clips were shorter than the recording, showed frozen pictures, or had wrong times.

## Causes (all reproduced with real FFmpeg)
- A piece saved after its hour was joined replaced the finished file: 20 s became 5 s, and the originals were deleted.
- The format changed within an hour: only the part that fits the first header was kept, 80 s became 40 s.
- FFmpeg removes pauses over 10 s (`-dts_delta_threshold`) and shifts sound and picture against each other.
- With every start the clock of a recorder begins at zero. FFmpeg marks frames that go back in time as "discard", and players hide them.
- The concat demuxer took the clock of a piece for its length: 100 s became 625 s with a picture that stands still.
- FFmpeg drops everything after a damaged piece.
- Exports of older events and time spans contained the whole joined hour.
- A recorder empties `init.mp4` when it starts. A piece that the recorder before had left behind was then saved without a header, was unreadable, and its part of the hour was never joined.

## Resolution
- `domains/camera/joining.py`: every run of the recorder is joined by itself with its own header; two formats are only mixed by encoding; damaged pieces are left out. `_holds_everything` counts the frames before any piece is deleted. `FragmenterWork._header_of` takes the saved header if the current one is newer than the piece, and joining uses the header beside the pieces for those without one.

## Still open
- Parts that earlier versions lost cannot be restored. On this PC, the files of 2026-12-24 10:00 hold 61–101 % of the length in the database.
- Pieces of the running hour from before a change of format may not play until the hour is joined.

---

# Debug Session: RECORDING-TIMES-OFF (2026-12-24)

## Symptom
- The time shown was up to 3 s too early, on a slow network up to 48 s.

## Causes
- FFmpeg notes when it opens its first file and adds up lengths from there. The first picture can be seconds older or newer.
- With sound, a piece is finished only when the sound is there too, which can be seconds later on a slow network.
- After a gap FFmpeg writes the first frame of a piece directly behind the piece before. So the clock of that one frame is wrong by the length of the gap; all other frames are right.
- When joining, FFmpeg sometimes hides sound that begins before the first picture (edit list), and sometimes does not.

## Resolution
- `FragmenterWork._start_time` / `_correct_start_error` (three pieces over 15 s must agree), `hourly_compactor._seconds_late` (the start that most of the settled pieces show; neither the last nor the earliest one is safe, because the recorder's clock can run ahead for a while after a slow phase), `mp4_fmp4._partition_segments` (counts from the first picture). Checked against a clock inside the picture: 0.2–0.5 s.

## Still open
- In the first 15–25 s after a recorder start on a slow network, the times in the running hour can be off by a few seconds until enough pieces agree. The joined hour is right.

---

# Debug Session: PLAYBACK-STOPS-AT-DAMAGED-PICTURES (2026-12-24)

## Symptom
- A recording stopped for good at some point; clicking further along helped.

## Cause
- `MEDIA_ERR_DECODE` (`video.error.code === 3`) ends playback in Chrome and Edge. hls.js emits nothing.

## Resolution
- `setupDamageRecovery` attaches the video again at the next fragment. Found while testing: (1) browsers round positions, so "the next fragment" must begin at least 0.1 s later, or the player loops at the same place for ever; (2) `hls.currentLevel` is −1 while a player waits, so the timeline uses `latestLevelDetails`.

## Still open
- A piece of the running hour that was cut off by a crash makes the browser stop while it loads ahead, so up to about 25 s are skipped.

---

# Debug Session: RECORDER-STARTS-AND-DECODER-LOSE-VIDEO (2026-12-24)

## Causes
- `-fflags nobuffer` threw away what FFmpeg received while it analysed the stream: 2–4 s with every recorder start.
- A problem of the decoder also stopped the recorder, although that was fine.
- After a slow phase the expected frame rate was too high, so a complete recording could be reported as losing video.

## Resolution
- Recorders of copied video start without `nobuffer`; `Pipe.restart_decoder` leaves the recorder alone; a higher frame rate must last 10 minutes to become the usual one.

## Still open
- Converted recordings still lose the first seconds.
- `TNS_TEMP_DIR` with forward slashes breaks recording on Windows.
- `%TEMP%\tns\segments` can keep unfinished pieces of recorders that were killed; nothing cleans them up.
- Turning the sound of a camera on or off stops playback at that moment.

---

# Debug Session: PAGES-CANNOT-BE-REFRESHED (2026-12-24)

## Symptom
- Refreshing a page below the first level shows a blank page, and `/live` answers 400.

## Causes (found by reading and trying, not fixed yet)
- `frontend/vite.config.ts` uses `base: "./"`, so the scripts are looked for below the current path.
- `(r"/live$", LiveStreamProxyHandler)` in `components/webserver/__init__.py` also catches normal page requests.

## Until then
- Open the start page and press Ctrl+F5 there.

---

# Debug Session: RECORDINGS-FREEZE-AND-LOSE-VIDEO (2026-12-24)

## Symptom
- Downloaded recordings and live view froze often; CPU at 100 %, about 600 MB RAM free.

## Causes
- Copied recordings: wall-clock timestamps plus bursty delivery gave bunched frames and long pauses.
- From 10:24, `h265_plus` on 17 cameras: 16 libx265 encoders used about 38 % of the PC and could not keep up. At one moment only 5 of 17 main streams had a recorder attached.
- `relay_frame is dead, restarting` during a config reload: the watchdog called `start_camera` on a camera that was being unloaded, so Pantry had three recorders.

## Resolution
- `setts` smoothing, copy when source codec equals the chosen format, watchdog unregister before stop, `unloading` guard.

## Still open
- ~~Recorded frame rate was about half of the camera's between 10:14 and 10:24 with stream copy.~~ Explained: that Wi-Fi carries about 18 Mbps, 16 main streams need about 27, and its connections drop 20 times as often as on the other network. TNS now reports this (Phase 5.21).
- Startup took over 150 s at 10:01 (startup-stall dump in `tns.log`).
- Nothing protects the recording disk when it is almost full; age limits alone do not.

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

# Master Resolved Debug Index (Windows -> Cross-Platform / Linux Parity)

> Consolidated reference of every runtime, packaging, ONVIF, NVR, reload, and UI bug diagnosed during Windows native development (`2026-12-03` through `2026-12-10`, commits `298a7f35` -> `b90270b`), so Linux runs (`git pull origin win`) inherit every fix and diagnostic signal. See also `.gsd/LINUX_GUIDE.md` Section 7 and `.gsd/NVR_DVR_TROUBLESHOOTING.md`.

| Incident / Symptom | Root Cause | Exact Fix & Files | Linux Note |
|---|---|---|---|
| Host PostgreSQL `5432` collision (`fe_sendauth` / `KeyError: 'storage'`) | Existing PostgreSQL on `5432` intercepted TNS managed DB connections. | `DEFAULT_PG_PORT = 55432` in `tns/components/storage/const.py` (`POSTGRES_DATABASE_URL` without port still defaults to `5432`). | Stop host PG on `55432` before running `pytest` on Linux (`.gsd/LINUX_VERIFICATION.md`). |
| Tornado `/files` regex crash (`re.error: incomplete escape \U`) & broken `/filesC:\...` URLs | Unescaped `\` Windows paths passed to Tornado URL regexes and raw path concatenation. | `_normalize_file_handler_pattern()` (`storage/tier_handler.py`), redirect normalization (`tiered_file_handler.py`), `to_files_url()` (`helpers/platform.py`), tier rollback (`storage/__init__.py`). | Safe on both POSIX `/` and Windows `\`. |
| FFmpeg `Unrecognized option 'vsync'` (FFmpeg 8/9+) | Upstream `-vsync 0` flag removed in newer FFmpeg. | Removed `-vsync` from `CAMERA_INPUT_ARGS` (`tns/const.py`, `ffmpeg/const.py`). | Compatible with Ubuntu 22.04 (`4.4`), 24.04 (`6.1`), and `8.1+`. |
| Linux HLS `Failed to open segment '/tmp/tns/segments/<cam>/init.mp4': ENOENT` | FFmpeg on POSIX prepends `dirname(index.m3u8)` to `-hls_fmp4_init_filename`, doubling the path; on Windows full path is needed so it doesn't write to CWD. | Relative `"init.mp4"` on POSIX (`not is_windows()`), full `<temp_segments_folder>/init.mp4` on Windows (`ffmpeg/stream.py`). | Empirically verified on Ubuntu FFmpeg `8.1.2` (`EXIT=0`). |
| ~55s Windows event clip fragmentation stall | `psutil.Process.open_files()` stalled inspecting Windows FFmpeg pipe handles. | `index.m3u8` membership fast path in `domains/camera/fragmenter_process.py`. | Eliminates unnecessary `psutil` FD scans on Linux too. |
| `Live View` spins forever after credential fix & stale `go2rtc` on `:1984` | `go2rtc.streams` kept old typo or unencoded `@`, or crashed run left `go2rtc` listening on `:1984`. | `sync_go2rtc_streams()` (`helpers/go2rtc_streams.py`, `config.py`) auto-derives percent-encoded URLs from `ffmpeg.camera`; `_terminate_stale_go2rtc_processes()` (`go2rtc/__init__.py`) + `sync_streams_live()`. | Requires native Linux `go2rtc` binary (`~/.config/tns/bin/go2rtc` or `PATH`). |
| Missing `CONFIG_DIR` startup crash + `LoggerRoot` safe-mode `Field required` | Fresh host lacked `CONFIG_DIR`, failing log rollover & YAML creation before `activate_safe_mode()` hit missing `logger`. | Auto-create dirs in `_setup_logging()` (`helpers/logs.py`) & `load_config()` (`config.py`); `LoggerRoot.logger` `default_factory=LoggerConfig` (`components/logger/__init__.py`). | First-boot Linux safe without pre-creating `~/.config/tns`. |
| Blank white production UI (`ReactSharedInternals.H === null`) | Vite 8 Rolldown split React 19 internals across 3 chunks. | Pinned `react`, `react-dom`, `scheduler` in single `react-vendor` chunk + `resolve.dedupe` (`viseron/frontend/vite.config.ts`). | Rebuild `viseron/frontend/dist/` on Linux with `npm ci && npm run build`. |
| Unclickable **Add Camera / Add NVR** on empty state | `NoCamerasConfigured` used `position: absolute; top: -20%` covering top-right buttons. | Replaced with normal-flow layout (`minHeight: "65vh"`) in `NoCamerasConfigured.tsx` and raised empty-state toolbar `zIndex: 1` (`Cameras.tsx`). | Fixed in `viseron/frontend/dist/` build. |
| Optional detector failure (`deepstack`/`darknet`) blocking `nvr` startup | `_wait_for_dependencies()` treated optional detector futures as required for `nvr`. | Split `required_futures` vs `optional_futures` (`domains/__init__.py`); default configs use `yolo` (`yolov8n.pt`). | Do not enable `darknet` without weights or external AI servers unless running. |
| Safe Mode on restart from `!secret` templates + `KeyError: 'storage'` | Enabling component starter templates wrote `!secret ...` without `secrets.yaml`, and Safe Mode loaded `webserver` before `storage`. | `_find_unresolved_secrets()` HTTP `400` guard (`api/v1/components.py`), literal starter templates (`registry.py`), `storage` before `webserver` in `activate_safe_mode()` (`components/__init__.py`). | Clean existing `~/.config/tns/config.yaml` of unresolved `!secret` tags before pulling. |
| 17-channel NVR CPU/RAM/PG/RTSP overload (`Fragmenter` + `frame_reader` + `ffprobe` storm) | Per-camera `RestartableProcess` workers (148 MB each), eager `10/90` DB pools per worker, simultaneous `ffprobe`s, eager `background_subtractor`, and card snapshot polling. | Phase 5.9 Option C: lazy `get_engine()` & bounded `get_worker_engine()` (`storage/const.py`), in-process `FragmenterThreadPoolWorker` (`fragmenter.py`) & `run_frame_reader_thread` (`frame_reader.py`), `acquire_host_slot(3)` (`rtsp_throttle.py`), shared `ONVIFClient` + WSDL cache (`onvif/__init__.py`), `view_first_idle` & `Stream(..., lazy_probe=True)` (`<1s` 17-ch boot), browser `<canvas>` cache (`POST /snapshot/cache`). | Same in-process resource architecture runs on Linux; switch existing Dec 8 cameras via **Settings → Recording → Off (Live View Only)**. |
| ONVIF NVR phantom ch17, inverted `SubStream`, `0x0` `SubStream2` timeout, missing OSD names | NVRs exposed `video_source_token=None`, `SubStream1` (`352x288`) outranked `MainStream` (`0x0`), disabled `SubStream2` (`0x0/0fps`) beat `SubStream1`, and `GetOSDs` echoed `osd.token` into `VideoSourceConfigurationToken`. | Exclude null-VSC profiles, group & sort numerically, rank `Main` > `Sub` hints (`_stream_role_score`), skip `0x0/0fps/0kbps` slots (`_profile_is_configured`), accept non-foreign scoped `GetOSDs` text (`onvif_discovery.py`). | Allow UDP `3702` multicast (`239.255.255.250`) & replies on Linux LAN. |
| Reload stale config, cascaded `Got None` `Setup Errors`, `TierHandler` `.tmp` crash, non-PTZ spam | Reload committed `set_config()` after setup; `_handle_removed_components()` left cascaded domains in `plan.domain_components`; watchdog crashed on `.tmp.<pid>.<tid>`; fixed ONVIF channels hit `PTZConfiguration=None`. | Commit `set_config` first & strip removed components from `plan` (`reload.py`); ignore `*.tmp` / `*.tmp.<pid>.<tid>` & catch `FileNotFoundError` (`tier_handler.py`); `PTZNotSupportedError` (`onvif/ptz.py`, `onvif/__init__.py`). | Active on both Windows and Linux. |
| Stuck on `"Waiting for cameras to register"` after removing all cameras | `unload_component()` didn't emit `EVENT_COMPONENT_SETUP_STATUS`, and `ViseronContext.tsx` ignored `domain/unregistered/*`. | Emit `status="unloaded"` in `unload_component()` (`tns/components/__init__.py`) and subscribe to `domain/unregistered/*` + `statusSeqRef` (`ViseronContext.tsx`). | Rebuild `viseron/frontend/dist/` on Linux. |
| Add Dialog reopens blank after empty->populated add; `FFprobe` `FPS: 0` failure | Separate dialog mounts unmounted before hook `onSuccess` -> caller `onSuccess`; IP streams reported `avg_frame_rate="0/1"` alongside `r_frame_rate="25/1"`. | Single dialog mount in `Cameras.tsx` + `await mutateAsync(...)` (`AddCameraDialog.tsx`, `AddNvrDialog.tsx`); `r_frame_rate` fallback in `FFprobe.stream_information()` (`ffmpeg/stream.py`). | Rebuild `viseron/frontend/dist/` on Linux. |
| Legacy Viseron cards (`RECORDINGS`/`EDIT CONFIG` buttons, centered titles) on failed/low cameras | `FailedCameraCard.tsx` kept legacy Viseron layout (`CardActionButtonLink`, `<CardContent>`), and `CameraCard`/`CameraUptime` defaulted `compact=false`. | Deleted legacy `compact=false` fallbacks & `CardActionButton.tsx`; unified `FailedCameraCard.tsx`, `CameraCard.tsx`, and `CameraUptime.tsx` onto compact TNS dark UI everywhere (`Cameras.tsx`). | Rebuild `viseron/frontend/dist/` and hard-refresh browser (`Ctrl+Shift+R`). |
| **Scan LAN (ONVIF)** returns only 1 device (or misses cameras/NVRs on another routed subnet/VLAN like `192.168.11.75`) | `onvif-python` `ONVIFDiscovery` sent single `tds:Device` multicast on 1 NIC; multicast `239.255.255.250:3702` cannot cross L3 routers, and dual-IP NVRs reply from only their primary XAddr IP. | Multi-probe multicast across active UP NICs (`_discover_ws_devices`) plus cross-subnet unicast UDP `3702` + bounded HTTP `GetSystemDateAndTime` fallback over local/configured/ARP/hinted/explicit `subnets`, plus **Target Subnet / IP (optional)** UI (`AddNvrDialog`, `AddCameraDialog`). | Verified live on Linux LAN (`22` ONVIF devices across `192.168.10.0/24` + `192.168.11.0/24`, including `.75`); rebuild `viseron/frontend/dist/`. |
| `[Errno 24] inotify instance limit reached` + `32 setup errors` on 16+ NVR/multi-camera setup | Each camera allocated `8` separate `watchdog` `Observer()`s (`152` `inotify` instances for `19` cameras), exceeding Linux's default `fs.inotify.max_user_instances = 128`. | `TierObserverManager` (`tier_handler.py`, `storage/__init__.py`) shares `1` `Observer` per parent subcategory dir (`os.path.dirname(self._path)`, `<=8` total `inotify` fds), falls back to `PollingObserverVFS` on `EMFILE`/`ENOSPC`, and rolls back partial handlers via `stop_tier_handlers()`. | Works out of the box on stock Ubuntu `128` limit; optionally configure `fs.inotify.max_user_instances=1024` for multi-tier headroom. |
| Recording `tns.log` flooded with `[ERROR]` (`SEI type 5 size 277 truncated`, `PPS id out of range: 0`, `Missing reference picture`, `failed to rename file index.m3u8.tmp ... Operation not permitted`) | FFmpeg `LogPipe` logs stderr at `ERROR` unless matched by `UnhelpfullLogFilter`, and `fragmenter_process.py` `_read_m3u8()` left `open()` unclosed without `with`, racing with Windows HLS `index.m3u8.tmp` rename. | Added `"SEI type 5 size"`, `"PPS id out of range"`, `"Missing reference picture"`, `"reference picture missing during reorder"`, and `"failed to rename file"` to `DEFAULT_FFMPEG_RECOVERABLE_ERRORS` (`ffmpeg/const.py`); wrapped `_read_m3u8()` & `_read_m3u8_mp4box()` in `with open(...)` (`fragmenter_process.py`). | Also suppresses benign RTSP stream-join / SEI decoder noise on Linux. |
| `404 GET /files/.../tns%20recordings/.../2026-12-11_15-00.mp4` + startup `Failed to get extinf for *.m4s` | `_normalize_file_handler_pattern()` called `re.escape()` on spaces (`\ `), which didn't match browser `%20` in Tornado's `RuleRouter`; empty `index.m3u8` on FFmpeg restart fell back to `psutil` and fed stale prior-run `.m4s` files into `_handle_m4s()`. | Added `_escape_url_path_prefix()` (`storage/tier_handler.py`) matching both raw and percent-encoded chars (`(?: \|%20)`); kept `.m4s` selection inside `index.m3u8` path and downgraded absent-from-`m3u8` stale `.m4s` cleanup to `DEBUG` (`fragmenter_process.py`). | Fixes spaces/special characters in any Linux or Windows tier folder path too. |
| Frequent RTSP `-138` (`ETIMEDOUT`) & `RTP: bad cseq` restarts on 16-ch continuous recording | Even with motion/AI disabled, `Camera` spawned 16 unused `frame_reader` (`s1/live`) FFmpeg decoders alongside 16 `segments` recorders (`32` total RTSP streams to one NVR) with a tight `5s` `-timeout`. | Auto-enabled `_start_recording_only()` via `Camera.is_recording_only` / `camera_requires_frame_reader()` (`ffmpeg/camera.py`, halving RTSP streams `32 → 16`), added cached-snapshot fallback for recording-only cameras (`api/v1/camera.py`), and bumped RTSP `-timeout` to `15s` (`ffmpeg/const.py`). | Cuts NVR RTSP sessions & CPU decode load in half on Linux too. |
| `PermissionError: [Errno 13]` reading `index.m3u8` drops `.m4s` segment + `bad cseq` stderr spam | Windows FFmpeg `index.m3u8.tmp` → `index.m3u8` swap briefly raised `PermissionError`, hitting `_handle_m4s()` `finally: os.remove(file)` and deleting valid segments; `bad cseq` wasn't filtered. | Added `_read_text_with_retry()` and deferred `.m4s` deletion on lock contention (`fragmenter_process.py`); added `"bad cseq"` to `DEFAULT_FFMPEG_RECOVERABLE_ERRORS` (`ffmpeg/const.py`). | Protects against transient `FileNotFoundError` during playlist swap on Linux too. |
| Hundreds of 5s `.mp4` chunks cluttering `segments/<cam>/` in File Explorer alongside 1h recordings | Live-hour 5-second segments and `init.mp4` were written directly into `segments/<cam>/` before hourly compaction. | Stored live 5s chunks & `init.mp4` inside `segments/<cam>/.chunks/` (`fragmenter_process.py`, hidden on Windows via `hide_path()` and natively via `.chunks` dotdir on Linux); updated `fragmenter.py` and `hourly_compactor.py` so compacted `YYYY-MM-DD_HH-00.mp4` files stay at `segments/<cam>/`. | Dot-prefix `.chunks` hides raw chunks by default in Ubuntu file managers too. |
| `tornado.application` `KeyError: 'storage'` in `TNSRequestHandler.initialize()` during startup | `setup_components()` iterated unordered `DEFAULT_COMPONENTS` (`set`), starting `webserver` (`:8888`) before `storage` finished launching PostgreSQL (~9s), so reconnecting browser WebSockets hit `vis.data["storage"]` early. | Extracted `_order_default_components()` (`tns/components/__init__.py`) to always initialize `storage` before `webserver` on normal & safe-mode startup, and changed `TNSRequestHandler.initialize()` (`request_handler.py`) to `vis.data.get(STORAGE_COMPONENT)`. | Same `PYTHONHASHSEED` set-order race existed on Linux too. |
| Legacy 5s `.mp4` chunks still visible at top level when "Show hidden items" is enabled; `hls.py` init lookup | Pre-`17:36` chunks had only been marked `Hidden` in place rather than moved into `.chunks/`, and `hls.py` `_get_init_file()` still checked `segments_folder/init.mp4` first. | Added `migrate_legacy_chunks_to_hidden_dir()` (`hourly_compactor.py`) called in `SegmentsTierHandler.initialize()` (`tier_handler.py`) to move legacy chunks into `.chunks/` with DB path sync; updated `_get_init_file()` (`api/v1/hls.py`). | Keeps top-level `segments/<cam>/` strictly to compacted hourly `.mp4`s on both OSes. |
| Timeline `/events?tab=timeline` fails with `"Attempting to append to the audio SourceBuffer, but it does not exist"` on compacted hours | Compacted hourly recordings (`YYYY-MM-DD_HH-00.mp4`, progressive `+faststart` MP4s lacking `moof` boxes) were emitted verbatim in HLS `#EXT-X-MAP` playlists; `hls.js` `MP4Demuxer.probe()` returned `false` and fell back to `MP3Demuxer`/`AACDemuxer` on raw H.264 bytes, trying to append to a missing `audio` SourceBuffer. Separately, `get_recording_fragments()` passed aware UTC `now` into untyped PostgreSQL `coalesce(end_time, now)`, shifting upper bounds by local TZ on non-UTC hosts. | Added pure-Python ISO BMFF `moov`-indexer & GOP-aligned virtual fMP4 synthesizer (`domains/camera/mp4_fmp4.py`), per-fragment `#EXT-X-MAP` + `#EXT-X-DISCONTINUITY` emission (`fragmenter.py`), `/api/v1/hls/<cam>/compact/<file_key>/init.mp4` + `/<segment_index>.m4s` endpoints (`api/v1/hls.py`), and `literal(..., type_=UTCDateTime(timezone=False))` in `get_recording_fragments()` (`components/storage/queries.py`). | Works seamlessly on all existing progressive hourly `.mp4`s on disk across Linux & Windows and eliminates local-TZ skew in ongoing-recording queries. |
| 24/7 Live View grid speeds up/slows down erratically and freezes permanently after ~1 minute | `VideoRTC.onmse()` set `playbackRate = gap > 0.1 ? gap : 0.1` (`0.1x`–`5x+` speed swings + A/V desync), ran `sb.remove(start0, end - 5)` on every frame (~480 ops/s across 16 channels), buffered incoming WS chunks in a fixed `2 MB` `Uint8Array` whose `RangeError`/append errors were silently caught (corrupting the fMP4 stream into a permanent zombie `SourceBuffer`), and had no stall/feed-timeout watchdog. | Replaced rate control with `computeLiveMsePlaybackAction()` deadband (`1.0x` normal, `1.06x`/`1.2x` catch-up, live jump `>4s`), throttled eviction via `computeMseTrimRange()` (`>=3s` & `>10s` buffer), replaced the `2 MB` array with an `8 MB`-capped whole-chunk queue + `QuotaExceededError` eviction/recovery, and added `_startWatchdog`/`_recoverStream` + listener teardown (`video-rtc.js`). | Rebuild `viseron/frontend/dist/` on Linux; keeps 16–64 channel 24/7 Live View smooth without freezing. |
| Hardware decode errors / long-GOP `-skip_frame nokey` stall / 16-ch CPU thrash on motion+AI | Unprobed/per-camera hwaccel crashed or retried in backoff loops; long-GOP (>2.8s) streams starved `nokey` readers; pixel motion + full-res `1080p` frames + synchronous `cv2.imwrite` inside DB transactions + fragmented continuous events saturated CPU/DB/WS. | Phase 5.10: single global probe + all-camera CPU circuit breaker (`hwaccel_probe.py`, `frame_reader.py`), dynamic `>2.8s` GOP `nokey` hot-swap + `scale=640:-2` detection cap (`stream.py`), shared per-host ONVIF `PullMessages` motion (`onvif/events.py`, `mog2` auto-fallback) + demand-gated `frame_reader` (`camera.py`, `nvr.py`), 2-worker off-transaction `<=640px` async thumbnails (`recorder.py`), `20s`/`15s` continuous event coalescing (`nvr.py`), `2s` WS throttling (`sensor.py`, `entity/image.py`), and `motion_ai_hybrid` `scan_on_motion_only=True` (`recording_config.py`). | Runs identically on Linux (`vaapi` `/dev/dri/renderD128` -> `cpu` fallback, `TNS_HWACCEL_BACKEND`, `TNS_MODELS_DIR`). |
| Compacted hourly `.mp4` deleted while mid-hour events remain active; sub-hour continuous download returns whole hour or fails concat | `check_tier.py` checked only `orig_ctime` instead of `[orig_ctime, orig_ctime + duration]`; `prepare_continuous_download()` matched only `orig_ctime >= req_start` and skipped `-ss`/`-t` trimming; `Fragmenter.concatenate_fragments()` lacked progressive hourly sub-clipping & `-f concat` fallback; `/recordings/continuous/<cam>/download` route was registered twice. | Interval overlap + `protected_file_ids` retention in `check_tier.py`; `req_start - 2h` lookback + exact overlap + `-ss`/`-t` sub-range trimming across all 4 formats in `hourly_compactor.py`; `-ss`/`-t` sub-clipping & `-f hls` -> `-f concat -safe 0` fallback in `fragmenter.py`; deduplicated `/download` route in `recordings.py`. | Tested with real FFmpeg & PostgreSQL across `copy`, `mp4`, `h265`, and `h265_plus`. |
| `WinError 10048` on webserver listen + `queue_manager.server` bind; TNS drops into safe mode after “save/restart” | Second (or zombie) `npm run dev` / `python -m tns` still held `:8888` and multiprocessing manager ports; log rotate `WinError 32` often co-occurs. | Kill all matching `dev.mjs` / `-m tns` processes; start **one** `npm run dev`; confirm single `LISTENING` on `:8888`. Not a compute-schema bug. | Same multi-instance bind failure on Linux (`EADDRINUSE`). |
| Tripwire / idle snapshot shows YOLO `Person XX%` boxes | HD/`latest_snapshot` fallback used object-detector annotated JPEGs. | `?hd=1` + `get_cached_snapshot_path()` use clean mainstream/cache/memory only (`api/v1/camera.py`, `domains/camera/__init__.py`); annotated stills stay in analytics Snapshots UI (`DECISION-014`). | Rebuild frontend if serving `dist/`. |
| `ONVIF GetStreamUri` HTTP read timeout (10s) while Live still works | NVR ONVIF SOAP on `:80` slow/overloaded; RTSP `:554` / go2rtc path independent. | Treat as non-fatal noise if camera already restreams via go2rtc; reboot/reduce ONVIF fan-out if extras break. | Same classification on Linux. |
| Compute save appears to “break” config / invents `tns.components.compute` | Top-level YAML `compute:` treated as a component module. | Store prefs under recording settings store; migrate/strip legacy YAML root (`DECISION-013`, `compute_config.py`, `config.py`). | Identical on Linux XDG config. |
| Event-clip playback requires 2 clicks or hangs at `0:00` with `404 GET /files/.../event_clips/.../*.mp4` | `EventClipTierHandler.initialize()` matched `{self._camera.identifier}$` instead of `\.{extension}$` and omitted `event_clips/{trespass,people_counter,license_plate}/<cam>` routes/watchers; `HlsVodPlayer` set `video.src = directMp4` inside `"play"` (resetting the media element and aborting the 1st `play()` without re-calling `video.play()` or falling back on `<video>` `error`). | Registered `\.{extension}$` `/files` handlers + `TierObserverManager` watch paths for standard & all 3 `ANALYTICS_EVENT_CLIP_KINDS` dirs, fixed `_update_clip_path` (`tier_handler.py`), re-invoked `video.play()` after `video.src = directMp4` for 1-click play, and added `recording.hls_url` fallback on error (`HlsVodPlayer.tsx`). | Applies identically on Linux; rebuild `viseron/frontend/dist/` after pull. |
| Event thumbnails & analytics snapshots show misaligned YOLO bounding boxes or pre-event lookback frames | `AbstractRecorder.start()` called `grab_mainstream_still()` before `shared_frame` and drew YOLO `objects_in_fov` onto the out-of-sync mainstream frame (omitting analytics snapshots on `shared_frame` fallback); `_refresh_thumbnail_from_clip()` also overwrote `<recording_id>.jpg` with an `-ss 1` pre-event lookback frame stamped with `recording.objects`. | Option A (`domains/camera/recorder.py`): `start()` prefers `get_decoded_frame_rgb(shared_frame).copy()` for both `create_thumbnail()` and `_maybe_write_analytics_snapshots()`, calling `grab_mainstream_still()` only when `shared_frame is None` (passing `objects=[]`, keeping `get_cached_snapshot_path()` fallback); `_prepare_thumbnail_frame()` copies unresized frames before drawing; `_refresh_thumbnail_from_clip()` skips existing `<recording_id>.jpg` and seeks near `max(0.0, lookback + CAMERA_SEGMENT_DURATION)` clamped below `ffprobe` clip duration with `objects=[]`. | Identical cross-platform FFprobe/FFmpeg behavior on Linux. |
| Recording thumbnails (every type) are low-res SD (e.g. `352x288`) instead of HD like the recording | Phase 5.12 drew thumbnails on the analyzed `shared_frame` (SD detection substream) for box alignment, and `THUMBNAIL_MAX_WIDTH=640` capped any HD source; the HD fallbacks never worked on FFmpeg 8/9 because `-vcodec mjpeg` to `image2pipe` refuses limited-range YUV ("Non full-range YUV is non-standard"), so `grab_mainstream_still()` and the clip thumbnail returned nothing; 24/7 cards used the live `/camera/<id>/snapshot` (not the recorded frame). | `domains/camera/recorder.py`: `THUMBNAIL_MAX_WIDTH=1920`; `Recording.thumbnail_capture_time`/`thumbnail_objects` remember the SD frame's wall-clock time + boxes; `_refresh_thumbnail_from_clip()` re-renders from the HD event clip at `capture_time - first_fragment.orig_ctime` (program-date-time), redraws the relative-coord boxes, only when wider, and updates `latest_thumbnail.jpg` only if still the newest; new `get_continuous_thumbnail()` + `GET /api/v1/recordings/continuous/<cam>/thumbnail?timestamp=` (HD first frame of the block's recorded segment, cached in `<TEMP_DIR>/continuous_thumbnails`, falls back to the live snapshot). `-strict -1` added to the mjpeg pipe encodes in `recorder.py` and `domains/camera/__init__.py::_ffmpeg_still_from_source`. Tests: `tests/domains/camera/test_hd_thumbnails.py`. | Identical on Linux (same FFmpeg 8/9 encoder behaviour, `TEMP_DIR` from `get_default_temp_dir()`). |
| Trespassing / tripwire thumbnails still show an empty box (`Person XX%`) after an earlier recording | While `camera.is_recording` was `True`, `NVR.process_object_event()` returned before draining `pending_analytics_triggers` and `TripwireTracker` retained `last_trigger_objects` without its `shared_frame`; when the prior recording ended seconds later on an empty frame, NVR consumed the stale trigger and drew old boxes onto the new empty frame (`process_motion_event()` also lacked `not self._start_recorder`). | Saved `last_trigger_shared_frame` on `TripwireTracker` (`tripwire.py`, `object_detector/__init__.py`); added `AbstractRecorder.promote_active_recording_analytics()` (`recorder.py`) to promote active `None`/`MOTION`/`OBJECT` recordings in-place with the crossing `shared_frame`, thumbnail, and analytics snapshots; drained `pending_analytics_triggers` / cleared `last_trigger_*` inside `NVR.process_object_event()` while recording, guarded `process_motion_event()` with `not self._start_recorder`, and passed `_analytics_trigger_frame` to `start_recorder()` (`nvr.py`). | Identical cross-platform behavior on Linux. |
| HLS / in-progress / Motion-section clips still require 2 clicks or fail autoplay; Motion-started clips lack bounding boxes | In `HlsVodPlayer.tsx`, `loadHlsFallback()` called `attachMedia(video)` a second time inside `"play"` (resetting `video.src` and aborting `play()` without resuming on `MANIFEST_PARSED`), `directMp4` ran `detachMedia()` mid-`play()`, unstable `recording` refs re-ran effects, `!hasStarted` only clicked the small center FAB, and `ContinuousRecordingCard` `<video autoPlay>` lacked `muted`. Also `NVR.process_object_event()` exited on `is_recording` before updating `MOTION` clips that initially had `objects=[]`. | Pre-bound `directMp4` cleanly (`preload="none"`), kept HLS attached once ahead of click with `wantPlayRef` + `MANIFEST_PARSED`/`canplay` auto-resume and primitive deps (`HlsVodPlayer.tsx`), made `!hasStarted` overlay clickable (`CustomControls.tsx`), added `muted` (`ContinuousRecordingCard.tsx`), and added `AbstractRecorder.update_active_recording_objects_thumbnail()` + NVR hook (`recorder.py`, `nvr.py`). | Identical cross-platform behavior on Linux; rebuild `viseron/frontend/dist/`. |
| Trespassing `SNAPSHOTS` tab shows `Could not load analytics snapshots (500)` | `RecordingsAPIHandler.get_analytics_snapshots()` passed a `list` (`[]` or `[dict, ...]`) to `BaseAPIHandler.response_success()`, which only JSON-encoded `dict` and passed `list` straight into Tornado `self.finish()` -> `TypeError: Lists not accepted for security reasons`. | Serialize `isinstance(response, (dict, list))` via `JSONEncoder` with `Content-Type: application/json` in `BaseAPIHandler.response_success()` (`components/webserver/api/handlers.py`). | Identical Tornado behavior on Linux. |
| Only 1 snapshot exists per clip when multiple people cross the tripwire during an active recording | `_maybe_write_analytics_snapshots()` named files `<recording_id>_<start_time>.jpg` (so subsequent crossings overwrote the first file), `promote_active_recording_analytics()` unconditionally overwrote `<recording_id>.jpg`, `TripwireTracker` held only 1 scalar `last_trigger_*` frame, and `_ANALYTICS_SNAPSHOT_FILENAME_RE` only matched `<id>_HH-MM-SS.jpg`. | Queued per-frame `PendingCrossingCapture`s (`tripwire.py`, `object_detector/__init__.py`); preserved `<id>.jpg` once an analytics clip has objects while writing unique `<id>_<HH-MM-SS>_<ms>_<seq>.jpg` snapshots per crossing (`recorder.py`); flushed all captures in `NVR` (`nvr.py`); relaxed `_ANALYTICS_SNAPSHOT_FILENAME_RE` (`recordings.py`); added capture-time labels in `AnalyticsSnapshotGrid.tsx`. | Identical cross-platform behavior on Linux; rebuild `viseron/frontend/dist/`. |
| Startup `[ERROR] Failed to retrieve result for object_detector` (`cp_vnr_3216_ch10`) or NVR 5s stall / multi-camera YOLO load | `ObjectDetector.__init__()` loaded `YOLO` weights without a warmup pass (`first_predict ~6.55s` on CPU vs `5s` `SCANNER_RESULT_RETRIES`), each camera loaded separate unshared/unlocked models, `AbstractObjectDetector` dropped `max_frame_age`/`None`/exception frames without notifying `EVENT_OBJECT_DETECTOR_RESULT`, and `FrameIntervalCalculator` did not drain overdue results after `scan_error` timeouts. | Added refcounted `vis.data["yolo"]["_model_pool"]` (`yolo/object_detector.py`, `yolo/__init__.py`) with 1-shot warmup, configurable `inference_concurrency` (`1` serialized default) and `cpu_threads` (`"auto"`), immediate `POST /recording/yolo/warmup` + UI `"Warming up model..."` badge (`RecordingSettings.tsx`, `ComputeAcceleratorsPanel.tsx`), non-blocking `EVENT_OBJECT_DETECTOR_RESULT` emission in `AbstractObjectDetector` (`domains/object_detector/__init__.py`), and `scan_error` queue draining in `FrameIntervalCalculator` (`nvr.py`). | Identical cross-platform behavior on Linux (CPU, OpenVINO, or CUDA); rebuild `viseron/frontend/dist/`. |
| Analytics Snapshots shown in one flat un-dated grid; co-occurring `license_plate` trigger cleared by tripwire crossings | `AnalyticsSnapshotGrid.tsx` rendered all analytics snapshots in one flat grid ignoring `Start Date`/`End Date` and date headers; `NVR.process_object_event()` cleared `camera.pending_analytics_triggers` inside `if pending_crossings_od:` without merging `"license_plate"`. | Grouped snapshots by local `YYYY-MM-DD` newest-first matching Clips headers + wired `Start Date`/`End Date` (`AnalyticsSnapshotGrid.tsx`, `CameraRecordings.tsx`); raised `ANALYTICS_SNAPSHOT_LIMIT` (`500`/`2000`) + `?date=` filter (`recordings.py`); merged `cam_triggers` cleanly in `NVR.process_object_event()` (`nvr.py`). | Works identically for all 3 analytics (`trespass`, `people_counter`, `license_plate`) on any camera/NVR/DVR; rebuild `viseron/frontend/dist/`. |
| Mid-run `[ERROR] Failed to retrieve result for object_detector` after warmup (`Stopping recorder` / 16-camera bursts) | Even after YOLO startup warmup, `AbstractObjectDetector._detect()` still ran `_insert_objects()` (JPEG-100 snapshots, `LatestSnapshotImage`, synchronous PostgreSQL `Objects` commit) before `_dispatch_scanner_result()`, `YoloObjectDetector.return_objects()` blocked unconditionally on `entry.slots.get()`, `SCANNER_RESULT_RETRIES` was `5s` with zero stage/queue diagnostics during 16-camera decode/concat bursts. | Moved `_dispatch_scanner_result()` ahead of `_insert_objects()` (`domains/object_detector/__init__.py`), added `_active_frame_deadline` timeout on `entry.slots.get()` (`yolo/object_detector.py`), raised `SCANNER_RESULT_RETRIES` to `8` (`nvr/const.py`), and added per-stage timing + `scan_diagnostics()` (`nvr/nvr.py`, `domains/object_detector/__init__.py`). | Identical cross-platform NVR/ObjectDetector pipeline behavior on Linux. |
| `Trespassed Events Only` toggle shows 0 clips/snapshots and `All Detection Events` under Trespassing omits subsequent YOLO `OBJECT` clips/snapshots | With `person.trigger_event_recording = True`, Frame 1 starts `OBJECT` (`initial_trigger_type="object"`) before Frame 2+ crosses the tripwire (`trigger_type="trespass"` via promotion), so requiring `initial_trigger_type === "trespass"` filtered out real crossings; meanwhile `All Detection Events` filtered strictly on `trespass` instead of `trespass + object` and omitted `snapshots_object_folder`. | Fixed `matchesEventRecordingType()` & `matchesAnalyticsSnapshotScope()` (`RecordingTypeFilterStore.ts`) so **Trespassed Events Only** keeps all `trigger_type == "trespass"` clips (including promoted ones) and `snapshots/trespass/` stills, while **All Detection Events** shows `trespass + AI object` clips and merges `snapshots_object_folder` (`include_all_detections=true` on `recordings.py`, excluding `latest_snapshot.jpg`). | Identical behavior on Linux; rebuild `viseron/frontend/dist/`. |
| `Ctrl+C` shutdown floods `tns.log` with `-10054` RTSP resets, `Did not receive a frame`, Tornado `/websocket` `CancelledError`, and cuts off mid-shutdown without `"Shutdown complete"` | `Go2RTC.stop()` and `shutdown_thumbnail_executor(wait=False)` ran at `TNS_SIGNAL_SHUTDOWN` in parallel with `NVR`/`Camera`; `NVR.stop()` & `AbstractCamera.stop_camera()` stopped FFmpeg/fragmenter *before* stopping active recordings; Windows `FFmpegPipe` inherited console `CTRL_C_EVENT`; `DataStream` / fragmenter / `asyncio` `ThreadPoolExecutor` threads (`daemon=False`) stalled `wait_for_threads_and_processes_to_exit()` 5s per stage; `WebSocketHandler.on_message()` didn't suppress `CancelledError`; `scripts/dev.mjs` force-killed after 5s. | Ordered `NVR.stop()` & `AbstractCamera.stop_camera()` to stop NVR loop & active recordings *first* before FFmpeg/fragmenter; moved `Go2RTC.stop()`, thumbnail drain/shutdown, `shutdown_fragmenter_executor(wait=True)`, and timelapse stop to `TNS_SIGNAL_LAST_WRITE`; tagged `DataStream` pool threads (`__stage__ = None`) + `Dispatcher.shutdown(wait=True)` + `shutdown_default_executor()`; isolated Windows `FFmpegPipe`/`FFprobe` (`CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`) & added fast pipe close; suppressed shutdown `CancelledError` in `WebSocketHandler.on_message()` & copied `WEBSOCKET_CONNECTIONS`; raised `dev.mjs` `FORCE_KILL_GRACE_MS` to `25000`. | Same staged shutdown order & executor cleanup run cleanly on Linux `SIGINT`/`SIGTERM`. |
| After clicking **Delete All Recordings**, all UI tabs spin forever (`CLOSE_WAIT` on `:8888`, `495` threads, static `/` and `/robots.txt` time out) | `TNSRequestHandler.prepare()` ran `self.get_cookie("user")` in Python's shared 20-thread default `ThreadPoolExecutor` — the same pool running the 68s `delete_all_recordings` purge and camera snapshot polls, starving all HTTP routes. Simultaneously, `pause_recording_writers()` stopped threads without setting `stopped`, guarding `start_camera()`, closing `_active_frame_pipe` in `_stop_frame_reader()`, or unregistering watchdog-cloned threads (`ch13` restarted 5× mid-purge), and `_end_recording_purge()` restarted all 16 cameras in `0.65s` (12–25s keyframe stampede). | Made `self.get_cookie("user")` synchronous in `request_handler.py`; isolated `_run_recording_purge()` onto dedicated single-worker `_PURGE_EXECUTOR` with `0.2s` resume stagger for `>4` cameras (`api/v1/recordings.py`); guarded `AbstractCamera.start_camera()` against `_recording_writers_paused` (`domains/camera/__init__.py`); closed `_active_frame_pipe` in `_stop_frame_reader()` and unregistered matching `ThreadWatchDog` entries inside `pause_recording_writers()` (`ffmpeg/camera.py`). | Applies identically on Linux multi-camera deployments. |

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
