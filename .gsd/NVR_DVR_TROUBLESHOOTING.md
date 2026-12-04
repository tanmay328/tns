---
updated: 2026-12-04T16:41:00+05:30
applies_to: Phase 5.5 (Add NVR / DVR) & Phase 6 (Installers)
source_files:
  - viseron/tns/helpers/nvr_presets.py
  - viseron/tns/components/webserver/api/v1/nvr.py
  - viseron/tns/components/nvr/__init__.py
  - viseron/tns/helpers/go2rtc_streams.py
---

# NVR & DVR Onboarding and Troubleshooting Guide (GSD Reference)

> Read this document whenever debugging a DVR / XVR / NVR connection issue or adding a new vendor preset in TNS Surveillance.

---

## 1. Architecture Note (Native Viseron `nvr` Component)

- TNS Surveillance **uses Viseron's built-in `nvr` component** (`viseron/tns/components/nvr/`) — we do **not** run a separate custom NVR/recording engine.
- Both **IP NVRs** and **Analog / BNC DVRs / XVRs** work identically in TNS:
  - Analog cameras connect via coax/BNC to the DVR box, which encodes every channel to H.264/H.265 and exposes them as RTSP streams on the DVR's LAN IP.
  - **Add NVR / DVR** (`POST /api/v1/nvr/bulk`) simply generates standard `config.yaml` entries under `ffmpeg.camera.<id>`, `nvr.<id>: {}`, `background_subtractor`/`mog2`, optional `yolo`, and `go2rtc.streams.<id>`, then runs Viseron's native `reload_config()`.
  - `go2rtc` streams are kept automatically synced from `ffmpeg.camera` (`viseron/tns/helpers/go2rtc_streams.py`), and `nvr:`/`go2rtc:` reloads are non-disruptive (existing cameras stay online).

---

## 2. Supported NVR / DVR Brand Presets (`nvr_presets.py`)

| Brand / OEM | Main Stream Template | Substream Template | Default Port |
| :--- | :--- | :--- | :---: |
| **CP Plus / Generic RTSP (Video Live)** | `/video/live?channel={ch}&subtype=0` | `/video/live?channel={ch}&subtype=1` | `554` |
| **Hikvision / Turbo HD DVR / HiLook / Prama / Ezviz** | `/Streaming/Channels/{ch}01` | `/Streaming/Channels/{ch}02` | `554` |
| **Dahua / XVR / Lorex / Amcrest** | `/cam/realmonitor?channel={ch}&subtype=0` | `/cam/realmonitor?channel={ch}&subtype=1` | `554` |
| **CP Plus (Dahua OEM) / Godrej / Secureye / Trueview** | `/cam/realmonitor?channel={ch}&subtype=0` | `/cam/realmonitor?channel={ch}&subtype=1` | `554` |
| **Uniview (UNV) / Honeywell (UNV OEM)** | `/unicast/c{ch}/s0/live` | `/unicast/c{ch}/s1/live` | `554` |
| **TVT / Matrix SATATYA / Provision-ISR** | `/chID={ch}&streamType=main` | `/chID={ch}&streamType=sub` | `554` |
| **Reolink NVR (RLN8/16/36)** | `/h264Preview_{ch:02d}_main` | `/h264Preview_{ch:02d}_sub` | `554` |
| **Tiandy** | `/ch{ch}/main/av_stream` | `/ch{ch}/sub/av_stream` | `554` |
| **Hanwha / Samsung Wisenet** | `/Live/Channel/{ch}/Main` | `/Live/Channel/{ch}/Sub` | `554` |
| **Xiongmai / NETIP / Generic AHD DVR** | `/ch{ch:02d}/0` | `/ch{ch:02d}/1` | `554` |
| **TP-Link VIGI** | `/stream1?channel={ch}` | `/stream2?channel={ch}` | `554` |
| **Axis (VAPIX)** | `/axis-media/media.amp?camera={ch}` | `/axis-media/media.amp?camera={ch}&resolution=640x360` | `554` |
| **Bosch DIVAR** | `/rtsp_tunnel?h26x=4&line={ch}&inst=1` | `/rtsp_tunnel?h26x=4&line={ch}&inst=2` | `554` |
| **Custom Template** | Any path using `{ch}` or `{ch:02d}` | Optional | `554` |

---

## 3. Common DVR / NVR Errors & Solutions

### A. `401 Unauthorized` (Auth Failed)
- **Causes:**
  1. Wrong username/password (watch for typos or case sensitivity).
  2. **Temporary IP/account lockout on DVR:** Many Hikvision/Dahua/CP Plus DVRs lock out an IP for **5–30 minutes** after 3–5 failed RTSP logins, returning `401` even *after* fixing the password.
  3. **Digest vs. Basic RTSP Auth / RTSP auth setting:** On Hikvision/HiLook DVRs, check *Configuration → Network → Advanced → Integration Protocol / Security → RTSP Authentication* (`digest/basic`).
  4. **Special characters in password** (`@`, `#`, `%`, `&`): TNS automatically percent-encodes passwords in `go2rtc` URLs (`@` -> `%40`), so enter the raw password in the UI (do **not** manually write `%40` in the password field).
- **Fix:** Use **Edit Credentials** (key icon on camera card) or **Probe Channels** first before bulk-adding. If locked out, wait 5–10 minutes or reboot the DVR.

### B. `404 Not Found` / `No video stream` on All Channels
- **Cause:** Wrong Brand Preset / RTSP path for that DVR firmware (e.g., CP Plus sells both Dahua-OEM `/cam/realmonitor?...`, Video-Live `/video/live?...`, and Hikvision-OEM `/Streaming/Channels/...` DVRs).
- **Fix:** Switch Brand Preset in **Add NVR / DVR** and click **Probe Channels** until Channel 1 reports `Online (WxH codec)`.

### C. `Connection timed out` / `Connection refused` (`WinError 10061` / `Error -138`)
- **Causes:**
  1. **RTSP disabled on DVR:** Many DVRs disable RTSP out of the box. Enable it in DVR *Network → Port / Services → RTSP* (default `554`).
  2. **Non-standard RTSP port:** Some DVRs use `8554`, `10554`, or `5540` instead of `554`.
  3. **Subnet / VLAN / Windows Firewall:** Verify the TNS host can reach `<DVR_IP>:554` (`Test-NetConnection <DVR_IP> -Port 554` in PowerShell).

### D. Older Xiongmai / XMeye / NETIP White-Label DVRs (Path-Embedded Auth)
- **Symptom:** `/ch01/0` returns `404` or `401` even with valid credentials.
- **Cause:** Older XMeye/NETIP DVR firmware expects credentials in the RTSP path rather than standard `rtsp://user:pass@host` headers:
  `/user=admin&password=YOURPASSWORD&channel={ch}&stream=0.sdp?` (main) and `stream=1.sdp?` (sub).
- **Workaround / Future Enhancement:**
  - Today: Select **Custom Template**, leave **Username** and **Password** blank, and put `/user=admin&password=YOURPASSWORD&channel={ch}&stream=0.sdp?` in **Main Stream Path Template**.
  - Future code enhancement if encountered often: Add `{user}` / `{pass}` placeholder support in `render_channel_path()` (`viseron/tns/helpers/nvr_presets.py`) and add an `xiongmai_path_auth` preset.

### E. Lag, Dropped Frames, or DVR Rebooting on 8 / 16 / 32-Channel DVRs
- **Cause:** Budget analog DVRs have limited CPU and 100 Mbps NICs. Pulling 16 full-resolution main streams for both recording and AI/motion decoding saturates the DVR.
- **Fix:** Enable **Use Substream for AI/Motion Detection** (`substream_path_template`) when adding the DVR, and keep motion detector `fps: 1` (default).

### F. Live View Spins / Black Screen on H.265 (HEVC) or Audio Codec Warnings
- **Audio (`pcm_alaw` / `pcm_ulaw`):** Normal on Hikvision/Dahua/CP Plus DVRs. TNS automatically transcodes `pcm_alaw` -> `aac` for MP4 recordings (`tns.log` warning is harmless).
- **Video (H.265 / HEVC):** Browser WebRTC does not universally support H.265; `go2rtc` falls back to MSE (Chrome/Edge) or can transcode (`ffmpeg:rtsp://...#video=h264`), OR set the DVR's channel encoding to **H.264** in DVR *Encode / Video* settings for lowest-latency WebRTC Live View.

### G. Empty BNC Channels on a DVR
- **Symptom:** On an 8-channel DVR with only 4 cameras plugged in, channels 5–8 either fail probe (`offline`) or show a DVR "No Video" blue/black test screen (`online` with static video).
- **Fix:** Run **Probe Channels** in **Add NVR / DVR** and uncheck empty/unused channels before clicking **Add Channels**.

---

## 4. Quick Manual `ffprobe` Diagnostic Command (Windows PowerShell)

When troubleshooting an unfamiliar DVR brand, test one channel directly before changing code:

```powershell
ffprobe -v error -rtsp_transport tcp -show_entries stream=codec_type,codec_name,width,height -of json "rtsp://admin:PASSWORD@DVR_IP:554/PATH"
```

*(Percent-encode `@` as `%40` in the password when running `ffprobe` manually from the shell.)*
