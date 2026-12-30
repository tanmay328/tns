# Debug sessions

> Causes of bugs and what fixed them. Newest at the top; search it instead of reading it. `npm run changelog:rotate` keeps the newest 12, every session with open points ("Still open", "not fixed yet") and the index at the end. The rest is in [`DEBUG_ARCHIVE.md`](DEBUG_ARCHIVE.md).
>
> Form: `# Debug Session: SHORT-NAME (YYYY-MM-DD)`, then Symptom, Cause, Resolution, and "Still open" if something is.

# Debug Session: EVERY-PAGE-WAS-BUILT-TWICE (2026-12-31)

## Symptom
- In the self-test the new button "Reload Settings" got its answer from the server, but the page never showed it. With half a second of waiting before the click it worked.

## Cause
- `PrivateLayout.tsx` fades the old page out and then the new one in, but had an `<Outlet />` inside. That always shows the page of the current address, so the new page was built inside the old frame, thrown away 0.2 s later, and built again. What a page had asked or remembered in that time was lost, and every page asked the server twice.

## Resolution
- `useOutlet()` keeps the old page until it has faded out. `tests/layouts/PrivateLayout.test.tsx` fails with the old way.

## Lessons
- Unit tests of a page do not see its layout. The self-test clicks right after a change of page on purpose.

---

# Debug Session: DATABASE-CUT-OFF-AT-SHUTDOWN (2026-12-30)

## Symptom
- After Ctrl+C the log ended with "Storage._shutdown did not exit in time" and `RuntimeError: can't create new thread at interpreter shutdown`. `postmaster.pid` stayed behind, and the next start said "not properly shut down". `postgres.log` had 108 such starts, 25 clean ones and none of these after 21 December. Without cameras the close was clean.

## Cause
- Each part gets 5 s per stage. `pg_ctl stop` was the last line of `Storage._shutdown`, behind the file watchers, which were stopped one after another. On Windows telling one to stop already takes up to a second, and three cameras have nine. Python was exiting by the time the database had its turn.
- The two thumbnail threads had no `__stage__`, so the first stage waited 5 s for threads that are told to stop only in the second.

## Resolution
- `TNS.register_last_shutdown_step`: steps after all stages, without a time limit, each one no matter what failed. `Storage.close_database` is the only one.
- `TierObserverManager.stop_all` stops the watchers at the same time; the thumbnail threads carry their stage.
- A program that a shell starts in the background (`&` in Git Bash) ignores Ctrl+C, and its children too. The self-test switches it on again before it starts TNS.

---

# Debug Session: CHIP-REFUSES-PARTS-WITH-DIFFERENT-RATES (2026-12-30)

## Symptom
- While graphics chips replaced `libx264`: one H.264 download of a camera that had changed its format failed with "Function not implemented" (`h264_qsv`) and "Generic error in an external library" (`h264_mf`). Three runs before had worked.

## Cause
- Parts with different frame rates have none together (filter `concat`). FFmpeg then passes the step of the times on as the rate, 1,000,000 pictures per second, and chips refuse more than about 200. HD and SD of a camera normally have different rates. The tests used the same rate for both.
- The Windows encoder uses the same chip, and only two encoders were tried.

## Resolution
- `join_in_one_size` sets a step of 1/150 s (`_TIME_STEP`) and gives the last picture a length. No reordering of pictures (`-bf 0`), because the chip put the first ones up to 0.17 s wrong. All encoders of the PC are tried.
- `test_parts_with_different_frame_rates` compares the time of every picture for each encoder; `selftest -- --formats` changes to half the rate.

---

# Debug Session: MPEG4-CAMERA-IS-NEVER-RECORDED (2026-12-30)

## Symptom
- A camera that sends MPEG-4 Part 2 was added without an error, but no recording was ever saved. Found with a fake camera.

## Cause
- go2rtc does not know this format. It leaves the video out without a word and offers only the sound, so FFmpeg waited for a picture that never came.

## Resolution
- `_restream_url_of` (`ffmpeg/stream.py`) reads such a stream from the camera itself. Live view of MPEG-4 stays impossible in browsers.

---

# Debug Session: FORMAT-CHANGED-WHILE-RECORDING (2026-12-30)

## Symptom
- After a camera was set from H.264 to MJPEG, its recordings did not play in browsers until TNS was started again. With another kind of sound (G.711 in place of AAC) nothing was saved at all.

## Cause
- TNS asked for the format once, when the camera started (`ensure_probed`). The recorder was started again with the command for the old format.

## Resolution
- `RestartablePopen` tells its owner when it started a process again. The camera then asks for the format in a thread of its own (`check_format_again`) and starts only its recorder with a new command. If an encoder fails although the camera answers, the next one is tried.
- `npm run selftest -- --formats` changes a camera while it is recorded: right again after 52 s, of which 40 s are the time go2rtc waits for a late camera. The pieces in between are saved as the camera sent them, and the other cameras lose nothing.

---

# Debug Session: SOUND-BEFORE-THE-PICTURE-WITH-FFMPEG-9.1 (2026-12-30)

## Symptom
- `test_sound_that_begins_before_the_picture` failed with FFmpeg 9.1, and it looked as if recordings started 1 to 1.5 s wrong.

## Cause
- No wrong time. FFmpeg 9.1 hides sound that comes before the first picture, so the file begins with the picture; up to 9.0 it begins with the sound. TNS reads the start from the file and is right in both cases. Only the test expected the old way.

## Resolution
- The test accepts both and checks that the picture is shown at the time it was made. It passes with 9.0 and 9.1.

---

# Debug Session: AI-ON-THE-PROCESSOR-AFTER-A-SAVE (2026-12-30)

## Symptom
- After saving the recording settings for all cameras, the AI ran on the processor instead of the graphics chip. The page showed nothing about it.

## Cause
- The saved defaults of the AI held `device: cpu` from long ago. `get_recording_settings` handed it to the page, the page sent it back, and `_apply_profile_to_camera_in_data` wrote it for the whole PC. A new camera got it as well.

## Resolution
- Both places take the device from `_wanted_ai_device`: what is in `config.yaml`, else what is chosen under Compute & Accelerators.

---

# Debug Session: TNS-PLAYER-CANNOT-SKIP (2026-12-30)

## Symptom
- In TNS Player the video could not be moved forward or back: clicking the time bar did nothing, and the arrow buttons and keys seemed to do nothing.

## Cause
- The time bar only listened to dragging its handle (`sliderMoved`); a click on the bar moves a Qt slider by one page, which was not passed on.
- The arrow buttons and Left/Right moved by one picture (1/15 s on these cameras), which looks like nothing.
- A clicked button or the bar kept the keyboard focus and took the arrow keys and Space itself.
- Not a cause: the video. The FFmpeg backend of Qt seeks in these MKV files (H.264 and H.265) to the millisecond.
- The tests only checked that the video started, never that it can be moved.

## Resolution
- `SeekSlider` in `tns_player/window.py` jumps to the clicked place; buttons -10 s and +10 s; Left/Right skip 10 s, comma and full stop step one picture; keys are window shortcuts and no control takes the focus.
- `test_seeks_skips_and_steps` clicks the bar and the buttons and presses the keys, and checks the position and the picture shown. `--self-test` seeks to the middle and reports it, so a build is checked too.

---

# Debug Session: D-FINE-COUNTS-SOMEBODY-TWICE (2026-12-30)

## Symptom
- D-FINE nano counted 3 crossings too many on the hour of 28 December, D-FINE small 3 on that of 29 December. In the video it was the same person twice, or somebody next to a person who crossed.

## Cause
- YOLO removes several boxes for one object itself. The free models are said not to need that, but D-FINE draws 3 to 6 doubles per picture. A second box became a second person in the crossing logic.

## Resolution
- `without_doubles` in `components/detr/runtime.py`: 70 % the same area, or 90 % inside a surer box. Only the first part was not enough. With RF-DETR it lost real people, so it is off there.
- Not a cause: uneven arrival times, load, the balloons at the door.

## Still open
- Two people of whom one is almost hidden behind the other can count as one: 1 to 3 of 136.
- Real camera, 30 December: one person who was half hidden behind another counted twice, one second apart (12:38:27). Not a double box in one picture, but a person who got a new number.

---

# Debug Session: LABEL-SIZE-LIMITS-LOST (2026-12-29)

## Symptom
- After changing the AI model, `height_min` of a label was gone from `config.yaml`.

## Cause
- `_apply_profile_to_camera_in_data` writes the labels again from what the page sends. It knows five fields; the size limits of the tuning page are not among them. Not new: every save of these settings did it.

## Resolution
- What a saved label has besides those five is kept, except the outdated `trigger_recorder`.

---

# Debug Session: FIRST-CAMERA-DOES-NOT-START (2026-12-29)

## Symptom
- `npm run selftest`: "both record at once" failed. Log: "config reload failed: Requested domain camera has not been registered".

## Cause
- `_restart_cameras_for_other_detectors` (28 December) used `get_all_instances("camera")`. That raises as long as there was never a camera, it does not return an empty dict. The unit test for 0 cameras used a mock that returned `{}`.
- The self-test was not run before that change was pushed.

## Resolution
- `get_loaded` there, `_loaded_instances` in `reload_cameras`. The test uses the real `DomainRegistry`.

---

# Debug Session: CROSSINGS-MISSED-ONLY-LIVE (2026-12-29)

## Symptom
- 12 of 74 crossings of a real hour were not counted. The same video, played through the same logic, counted all of them.

## Cause
- Recorded video has even times. Live, pictures arrive in bunches: usually 20 ms off, in the worst 5 % 65 ms, some only milliseconds apart. `_update_track` divided the movement by that time. The speed went to its upper limit, the next box was expected elsewhere, did not overlap, and a new person began at the line.
- The older logic had the same fault. Load, AI speed (15 ms) and repeated pictures (1 %) were measured and are not the cause.

## Resolution
- `LEAST_STEP_SEC` in `tripwire.py`. Replays have to use real arrival times.

---

# Debug Session: LAPTOP-JUMPS-BETWEEN-ACCESS-POINTS (2026-12-28)

## Symptom
- Real cameras on ceoitbox: from 11:43 to 11:49 all tiles stood still for 16–21 % of the time and recordings lost up to 14 s per camera. Before and after it was perfect. Web server, go2rtc and drive answered quickly all the time; the recorder and three direct cameras answered 3 s late, all at the same moment.

## Cause
- The network has several access points. The laptop changed between them 7 times in 6 minutes (`DOT11_ASSOC_STATUS_ROAMING_BETTER_AP_FOUND` in Windows' `Wifi.etl`), and each change matches a freeze to the second. The network itself is fine.
- On 26 December there was no such change, but about 20 searches for Wi-Fi Direct devices per minute until 15:41:41 (WIFI-DEVICE-SEARCH-STALLS-CAMERAS).

## Measured afterwards (28 December, 12:09 to 12:28, 8 rounds of 60 s, 16 tiles)
- 65 pauses over 1 s, 1.5 % of the time, at worst 7.1 s; three rounds had none. One round fits a scan by Windows (12:12:20 to 12:12:32). At 12:18:44 to 12:18:46 three channels lost about 6 s each during a row of scans.
- In two rounds (12:17:10 and 12:25:06) the recorder and all three direct cameras answered 1.0 to 2.1 s late together, without a scan or a change of access point in the log just before.

## Still open
- **The probable cause of the scans** (28 December, 30 minutes with 16 tiles, 0.9 % pauses): Windows' log names who asks for each scan. All 36 came from `KAPS.exe`, the "Smart AP Selection" of the Killer Wi-Fi software, about every 5 minutes, and pauses follow within seconds (13:37, 13:42, 13:47, 13:52, 14:04). The mode for video streams (`helpers/wifi.py`) does not stop scans that a program asks for. It may also explain the changes of access point. **Proven:** with that software stopped, the same 30 minutes had no scan at all, 0.4 % pauses, at worst 3.1 s instead of 8.0. The service `Killer Network Service` is disabled on this laptop since 28 December (to undo: start type Automatic). The installer will do the same, see phase 6.
- At 13:45:13, 13:50:28 and 13:51:44 nearly all tiles stopped for 1 to 2 s without a scan, while all cameras answered within 0.1 s. So the PC itself was held up. Cause unknown.
- The virtual Wi-Fi Direct adapters are probably not the cause: 6 rounds without them had 5 short pauses, 6 rounds with them had none.
- TNS names one camera that loses video, not the change of access point. `helpers/wifi.py` could read it (BSSID of the connection) and say so.
- Whether the PC was carried around at that time. A network cable avoids both problems.

---

# Debug Session: SHORT-PAUSES-RESTART-LIVE-TILES (2026-12-28)

## Symptom
- Log of the real system: "Live proxy client write timed out; closing slow connection", 9 times within 5 s. The tiles of the open Live page start again then. Just before, "The web server paused 2 times" (1.0 and 2.9 s).

## Cause
- 4 of 16 tiles used MSE, so their video goes through TNS. After 2 s without progress the relay closed the connection. When TNS itself stands still for longer than that, the 2 s are over for all tiles at the same time, although no browser is slow.
- Tiles over WebRTC get their video straight from go2rtc and do not notice. That is why measurements with WebRTC only looked perfect.

## Resolution
- `_reaches_client()` in `live_proxy_handler.py` looks once a second, 10 times. A pause of TNS is one look.

## Still open
- What makes TNS stand still for 1–3 s now and then (`short-stalls.txt`, see MEMORY-CLEAN-UPS-STOP-ALL-THREADS).

---

# Debug Session: LOOKING-FOR-SPACE-BLOCKS-TNS (2026-12-28)

## Symptom
- The user: on 26 December live view froze on all cameras, and became smooth the moment all recordings were deleted. The networks are fine.

## Cause (one found, not proven for that day)
- The drive was below its reserve, set to delete the oldest. `delete_oldest_continuous()` went through all recordings older than an hour and asked the database for each whether an event is played from it (1.2 ms each, most of it holding the GIL), every 30 s, even if nothing could be deleted. Without recordings there was nothing to ask.
- Against it: finished hours are joined, so few files were old enough on that day.

## Resolution
- `_event_without_clip_needs_file()` is part of the one query; `NOTHING_TO_DELETE_SECONDS` in `alert_monitor.py`.
- Recording folders are left out of Windows Search (`leave_out_of_search()` in `helpers/platform.py`); the temporary folder too, because a moved file keeps its mark.

## Still open
- Whether live view gets worse with time or with the number of recordings: measured every 5 minutes on the real cameras. "Delete all" also starts all recorders again, so that may be what helps.
- Defender uses 4–9 % of the processor while 16 cameras record. Leaving the recordings out needs an administrator, so the installer would have to ask (phase 6).

---

# Debug Session: ONVIF-MOTION-EVENTS-IGNORED (2026-12-28)

## Symptom
- Found while trying out stage 4 with a fake recorder that speaks real ONVIF: events arrived, but no camera had motion, and nothing was logged.

## Cause
- The schema of a topic (`TopicExpressionType` in `b-2.xsd`) allows text and elements. zeep keeps only the elements, so `Topic` was empty and `_is_motion_topic` false. `onvif-python` 0.4.7 also delivers the content of a message as a list of XML elements, which nobody expected.
- The tests built their own messages, with the text in the place where TNS looked for it.
- Because messages did arrive, TNS never saw the recorder as silent, and the analysis on this PC did not step in.

## Resolution
- `TopicTextPlugin` (`onvif/events.py`) copies the text into an attribute before zeep reads the answer. Every `ONVIFClient` that reads events needs it.
- `tests/components/onvif/test_real_messages.py` reads a device's answers with the real library.
- A camera counts as heard only after a motion event of its own, so ignored events would now show as "This PC, because the NVR sends no events".

## Still open
- Not seen with a real NVR or camera yet.

---

# Debug Session: WIFI-DEVICE-SEARCH-STALLS-CAMERAS (2026-12-28)

## Symptom
- On 26 December all 16 cameras stalled again and again, and live view froze. In the diary of Windows (`Wifi.etl`), a search for Wi-Fi Direct devices ran without a break until 15:41, 5.6 s each. The router was late in the same rhythm. After the searches ended, everything was complete.

## Cause
- For such a search the Wi-Fi card leaves its channel. Measured at home (2.4 GHz, signal 61 %), in turn, twice each, 22 s: without a search the router answers after 2–3 ms (at worst 99), with it after 77 ms (at worst 389), with it in the mode for video streams after 24–31 ms (at worst 130). A round takes 5.7 s. Windows' own log confirms when the searches ran.
- A measurement under load was not possible at home: the router drops large pings even without a search.
- Programs do not inherit "no power throttling" from TNS, each one needs it.

## Resolution
- `helpers/wifi.py` (`media_streaming_mode`, no background scans, held while cameras record), `helpers/network_path.py`, `with_path()` in `helpers/stream_health.py`, `FullSpeed` in `helpers/power.py`.

## Still open
- Whether this was the cause on ceoitbox, and whether the mode helps there (Section 2 of the plan). Which program searched on 26 December is not known.

---

# Debug Session: GO2RTC-DROPS-LATE-VIDEO (2026-12-28)

## Symptom
- Recordings lost 2–10 s on several cameras at the same moment (26 December, 12:04:41), while the cameras had sent everything.

## Causes (measured with fake cameras behind a relay that holds video back or cuts the connection)
- go2rtc gives up on a camera after 5 s of silence and connects again. A stall of 2 s costs nothing, one of 5, 10 or 20 s costs all of it. Read directly, no frame is missing.
- The name of a piece holds only the second. After a stall FFmpeg finishes several within one, and the later replaces the earlier (2–4 s lost).
- With arrival times, a burst is saved as a gap and then pictures that run too fast: up to 10 s off.
- Converted video was forced to a fixed frame rate, which drops what arrives at once. And it was started with `nobuffer`, because nobody knew when its first picture came: 2 s lost in two of three starts.
- hls.js cannot add or drop a sound track while it plays, and fails as soon as it loads ahead.

## Resolution
- `with_time_limit()` adds `#timeout=15` to RTSP sources on their way to go2rtc; `config.yaml` stays as it is. The recorder waits 20 s, so that both do not connect again.
- `_%%04d` with `second_level_segment_index` in the names of all pieces.
- `_camera_clock()` (FFmpeg expression) keeps the steps of the camera. A step into the future or backwards, for example after the camera restarted (its stamps jump by hours), is replaced by the time that passed. `MediaClock` finds the time of day from the least delayed piece.
- Converted: `-copyts` with `-output_ts_offset` and `frag_discont` write the time of arrival into the first piece; `-fps_mode vfr`.
- `use_own_headers()` gives each piece the header it was recorded with; `setupRestarts()` in the player attaches the video again behind a change of tracks.

## Traps
- After a gap, FFmpeg goes on inside the file where the piece before ended. Only the first piece of a recorder tells a time.
- `force_key_frames` with `n_forced` counts from zero. With real times every picture becomes a keyframe.
- A decoder can return a first picture without a time. With real times that is 1970, and the recorder fails ("pts/dts pair unsupported").
- Right after a gap a test that reads the picture sees damaged pictures until the next keyframe. That is not a wrong time.

## Still open
- If a stall hits the very first piece of a recorder, only that piece can have a wrong time, by a few seconds.
- Converted recordings keep arrival times: an encoder hides how late its pictures are.
- Whether real cameras send usable stamps shows Section 2 of the plan (`STATE.md`).

---

# Debug Session: PLAYER-STOPS-IN-A-PAUSE (2026-12-25)

## Symptom
- "This recording gets stuck when I skip a bit forward or backward": Direct B, 5:09–6:00 PM. The video stayed at `readyState` 1, `seeking`, with 1000 s "buffered".

## Cause
- The PC slept from 17:47:41 to 17:57:46 while the recorder of this camera stayed connected. With arrival times as timestamps, the last frame before that lasted 605 s, so one HLS fragment had `#EXTINF:605`. Any position inside it has no picture.

## Resolution
- `cut_out_pauses` for new pieces, `_shorten_pauses` for joined files while they are played. Checked in the browser with 18 skips around the pause, all played on.

## Still open
- A piece of the current hour with a pause of 2–10 s is only corrected once the hour is joined.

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
- With arrival times: in the first 15–25 s after a recorder start on a slow network, the times in the running hour can be off by a few seconds until enough pieces agree. The joined hour is right. Camera times (GO2RTC-DROPS-LATE-VIDEO) do not have this.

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
- ~~Startup took over 150 s at 10:01 (startup-stall dump in `tns.log`).~~ Probably the same cause as OFFLINE-RECORDER-HOLDS-UP-THE-START; the log of that day is gone.
- Nothing protects the recording disk when it is almost full; age limits alone do not.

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
| Hardware decode errors / long-GOP `-skip_frame nokey` stall / 16-ch CPU thrash on motion+AI | Unprobed/per-camera hwaccel crashed or retried in backoff loops; long-GOP (>2.8s) streams starved `nokey` readers; pixel motion + full-res `1080p` frames + synchronous `cv2.imwrite` inside DB transactions + fragmented continuous events saturated CPU/DB/WS. | Phase 5.10: single global probe, since 28 December with a fallback per camera (`hwaccel_probe.py`, `frame_reader.py`), dynamic `>2.8s` GOP `nokey` hot-swap + `scale=640:-2` detection cap (`stream.py`), shared per-host ONVIF `PullMessages` motion (`onvif/events.py`, `mog2` auto-fallback) + demand-gated `frame_reader` (`camera.py`, `nvr.py`), 2-worker off-transaction `<=640px` async thumbnails (`recorder.py`), `20s`/`15s` continuous event coalescing (`nvr.py`), `2s` WS throttling (`sensor.py`, `entity/image.py`), and `motion_ai_hybrid` `scan_on_motion_only=True` (`recording_config.py`). | Runs identically on Linux (`vaapi` `/dev/dri/renderD128` -> `cpu` fallback, `TNS_HWACCEL_BACKEND`, `TNS_MODELS_DIR`). |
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
