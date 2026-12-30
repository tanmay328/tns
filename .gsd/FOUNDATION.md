# Foundation for 300+ Cameras

> **Draft of 2026-12-30, waits for the user's OK.** The design of what is hard to change once customers have recordings (DECISION-029). How TNS works today: [`ARCHITECTURE.md`](ARCHITECTURE.md). Order of work: [`ROADMAP.md`](ROADMAP.md).
>
> "Sheet" is the comparison sheet, "file 01" a file of the research folder (links in [`CLAUDE.md`](../CLAUDE.md)). Proposals marked **(own judgement)** have no source and must be proven or checked before they are built.

## The parts

```text
 TNS Client (Electron) / browser
      |  HTTPS: login, settings, alarms          |  live and playback, with a ticket
      v                                          v
 TNS Management (Python) --- wanted state ---> TNS Recorder (Go) <--- cameras
      |                  <--- status, events ---     |
      v                                              |  small or HD stream
 PostgreSQL                                          v
      ^------------- events ----------------- TNS AI (Python)
```

Three rules hold for every point below:
1. The recorder goes on with its last settings when any other part is away.
2. There is one connection to a camera per stream. Recording, live view and AI share it.
3. The AI may leave out pictures. Recording may not.

## 1. Recording format and index

**Today, from Viseron:** `CAMERA_SEGMENT_DURATION = 5` in `viseron/tns/const.py`. FFmpeg writes pieces of about 5 seconds. For each piece Python looks into a folder (once a second per camera), puts header and video together, enters a row into `Files`, announces it to the other parts, and joins the pieces of an hour later into one file. Then it deletes the pieces and their rows.

**Why Viseron does it:** the pieces are used for four things at once: the seconds before an event, playback in the browser (HLS), choosing which parts to keep, and losing at most a few seconds in a crash. For some cameras at home that is simple and good enough.

**With 300 cameras (calculated, one stream each):** 60 new files and rows per second, 5.2 million per day, 300 looks into folders per second, and the same video is written three times: by FFmpeg, again with its header, and again when the hour is joined. The 32-bit row number runs out after about 414 days.

**Does it cause pauses in live view?** In part, and proven once. Live video does not come from the pieces or the database: it goes from the camera through go2rtc and the web server to the browser. But the web server shares one Python process with the work on the pieces.
- Proven (WEB-SERVER-PAUSES, 24 December): all live pictures stood still for 1.1 s because a recorder was listing its folder. Repaired.
- Likely (LOOKING-FOR-SPACE-BLOCKS-TNS, 28 December): looking for old pieces to delete held up the process. Repaired, not proven for that day.
- Not proven: that the database itself was the cause. Other causes were the Wi-Fi of the laptop, the AI on the processor and the player.
- So shorter or longer pieces alone are not the cure. The cure is a recorder in its own process, which also needs no pieces.

| Product | Unit on the drive | Source |
|---|---|---|
| Milestone | database of blocks, one hour by default | file 01 |
| Genetec | G64x files; the administrator sets the greatest length in minutes and size | Administrator Guide 5.12, "Freeing up storage space for video files" |
| Nx Witness | files in one folder per camera and hour, and an index | Nx manual, "Configuring media server storages" |
| RapidVMS | containers of its own, later a stream database | sheet, RapidVMS column |
| Frigate | short files, users show 10 s; a cache first, one row per file | Frigate discussions |
| Viseron | 5 s | code |

Short pieces with a row each are the way of the two home products. The seconds before an event come from a ring buffer in memory in professional products (file 05).

**Proposal (own judgement, after the examples above):**
- The recorder writes each camera **continuously into one file of about 10 minutes**. No pieces, no folder that is searched, no joining afterwards. Video is written once.
- The seconds before an event come from memory, or from the file that is being written.
- For playback the recorder cuts what the browser asks for out of the file while it sends it. Nothing is stored for that.
- One index row per file: about 43,000 a day instead of 5.2 million. All numbers have 64 bits. Positions of the key frames are stored next to the file, not in the database.
- The index belongs to the recorder (SQLite) and can be rebuilt from the files.
- The start of each file holds the IDs of server, camera and stream, the start time, the video format and the version of the layout. There is room for signatures from the start, also if they come later. Encryption: point 8.
- Times keep the rules of today: time of day from the server, spacing from the camera.
- Writing to the drive happens about every second, so a power cut costs about that much.

**MKV or MP4:** file 05 prefers MKV for recording, because a normal MP4 cannot be read if its end is missing. That is right for normal MP4. A *fragmented* MP4 has its header at the start and stays readable, and browsers play it without repacking. So the proposal is fragmented MP4, and phase 12 cuts the power on both.

**To prove in phase 12:** 300 cameras at 4 Mbit/s (1.2 Gbit/s), a power cut during writing with MP4 and MKV, a rebuild of the index, and live view that does not notice any of it.

## 2. IDs

**Today:** a camera is known by a name such as `cp_vnr_3216_ch5`, which is also its folder and stream name. Recordings are counted 1, 2, 3 per installation. Two servers would use the same IDs.

**Compared:** Nx moves cameras between servers by drag and drop, and Milestone moves and replaces hardware while settings and recordings stay (sheet row 1). How they build their IDs is not documented there.

**Proposal (own judgement):**
- Server, camera, stream, recording file, event and user get a UUID that never changes. Version 7 sorts by time.
- Folders use the ID of the camera. Its name is only shown.
- A replaced camera keeps its ID, and the new device is noted with a date. That closes the gap "replace a camera and keep its recordings" (sheet row 1).
- Old names stay in a table, so old links and recordings are found.

**Question:** none.

## 3. API between the parts

**Today:** REST and WebSocket under `/api/v1`, made for the own interface. The parts talk inside one process.

**Compared:** Milestone, Genetec and HikCentral separate management and recording (sheet row 10). Nx has REST addresses with version numbers, such as `/rest/v4/` (file 03).

**Proposal (own judgement):**
- `/api/v1` stays for the interface of today. What is new for servers and clients starts as `/api/v2`, described in OpenAPI.
- Management tells a recorder the **wanted state** ("these cameras, these settings, version 57"). The recorder makes it true and reports back. Sending it twice does no harm.
- The client gets a ticket from management for certain cameras and a few minutes, and fetches video directly from the recorder. So roles and assigned cameras hold there too.
- A server works with clients that are one main version older, so not all PCs have to be updated on the same day.
- Events have an ID and are kept until management has confirmed them.

**Other companies:** Milestone offers its MIP SDK and an API over REST, Nx publishes its REST addresses (file 03), and the sheet names an API for RapidVMS. So TNS prepares it too: the addresses are described and have versions from the start, and are published when the first partner asks.

## 4. Windows services, folders, accounts

**Today:** started by hand, runs as the signed-in user, settings under the folder of that user.

**Compared:** the management server of Milestone "runs as a service and is typically installed on a dedicated server" (System Architecture Document 2025 R2).

**Proposal (own judgement):**

| Service | Account | Starts |
|---|---|---|
| TNS Database | own service account | first |
| TNS Recorder | own service account | does not wait for the others |
| TNS Management | own service account | after the database |
| TNS AI | own service account, graphics card | last, may be missing |

- Program under `Program Files`, settings and logs under `ProgramData`, video on the drive the customer chooses.
- Windows restarts a service that ends. A child process never outlives its service.
- Small sites install everything on one PC, large sites only the parts they need.

**Risks to prove in phase 12:**
- AI on the graphics card from a service. Older reports say that DirectX and CUDA were not available there; nothing current was found.
- Recording to network drives. A service does not see the drives a user has connected.

**Network storage, answered by the research:** yes, plan for it, but as the second place.

| Product | Network storage | Source |
|---|---|---|
| Milestone | records to local drives, archives to NAS or SAN; address as `\\server\share`; the service then needs an account with rights on the share | file 01; Hardening Guide; Administrator Manual |
| Genetec | local and network drives | sheet row 4 |
| i2V | hot on local SSD or SAS, cold on NAS or SAN | file 02 |
| Avigilon | first local, then SAN or NAS | file 03 |
| Axis, HikCentral | NAS or SAN | file 04 |

TNS does the same: **new video always goes to a local drive first**, and finished files are moved to the network storage by a schedule. If the network is away, recording goes on and the move is done later. TNS asks for the address and an account for the share, and tests both. Recording directly to a NAS is possible, with a warning.

## 5. Security

**Today:** `:8888` without HTTPS, camera passwords readable in the settings. Both are named as critical gaps in row 6 of the sheet.

**Compared:** Axis uses TLS 1.2 without a way back to HTTP and its own certificate authority. HikCentral has TLS 1.2 or later. Nx checks the certificate of its server. Axis stores device passwords encrypted (all sheet row 6).

**Proposal (own judgement):**
- HTTPS from the first start, TLS 1.2 or later. The installation makes its own certificate; the customer can use another one.
- TNS Client remembers the certificate of its server at the first connection and warns if it changes.
- The parts check each other with certificates.
- Camera passwords are encrypted with a key that Windows protects for this machine. A backup needs a password of its own, or it could not be restored on a new server.
- No password in logs, addresses or messages.

**Question:** none.

## 6. Updates

**Today:** no update function.

**Compared (sheet row 11):** Nx updates servers and clients with one click, also from an offline package, and checks the free space first. Genetec distributes updates with its update service. Avigilon updates servers one after the other. Axis has offline packages.

**Proposal (the target in the sheet, details own judgement):**
- Every update is signed (TUF). TNS refuses others. The key for signing never lies on a PC of a customer or in the project.
- The new version is installed next to the old one. If the services do not run properly within some minutes, TNS returns to the old one by itself.
- Before the database is changed there is a backup. A change of the database first only adds, and removes old parts one version later, so that the way back works.
- The recorder is updated last and as rarely as possible. The gap in the recordings is measured and shown.
- Server, client and AI models are updated separately, online or from a file.

**Certificate for Windows programs:** without it Windows warns at the installation. It should be in the name of the company that sells TNS. The cheap service of Microsoft (Artifact Signing) names the USA, Canada, the EU and the UK for organisations, not India. So it will be a certificate of another provider, for about 300 to 500 USD a year, with the key in hardware or in the cloud of the provider. Certificates are valid for at most 460 days. Sources: Microsoft Learn, "Code signing options" and Artifact Signing FAQ; CA/Browser Forum. It is needed in phase 15, not before.

## 7. Licences for TNS

**Today:** none. The footer still calls TNS itself MIT.

| Product | Model | Source |
|---|---|---|
| Axis | 90-day trial, then licences per device | file 04 |
| HikCentral | base licence plus channels and extras | file 04 |
| i2V | bound to the MAC address; editions with 32, 128 and unlimited cameras | sheet row 1, file 02 |
| Dahua DSS Pro | base licence plus channels | file 04, without a named source |
| Milestone | base licence and one licence per camera, without an end; care plan for updates, 12 to 60 months | IP Security Depot buying guide, Fora Soft |
| Nx Witness | per recorded camera, without an end; newer editions monthly | reseller pages, Nx |

**Proposal, after Milestone, Nx and Axis:**
- **Per camera, without an end.** Updates and support for a time that can be extended. When that ends, TNS goes on in the version it has.
- **Trial:** 90 days with everything, like Axis.
- A signed licence file with the number of cameras, the features and the end of support, checked on the server without the internet.
- Bound to the ID of the server, with a simple way to move to a new one.
- A licence problem warns early and blocks adding cameras. It never stops recording.

Prices are a matter for the user, and can be decided until phase 15.

## 8. Encrypted recordings on the drive

**Today:** recordings lie readable on the drive. Only exports can have a password.

**Compared (sheet row 6):** Milestone encrypts its media database with AES-256, as "Light" or "Strong". Genetec, Nx and i2V can encrypt the archive too. Which cipher i2V uses is not documented.

**Proposal (own judgement):**
- Optional, chosen for each server. AES-256-GCM, for each fragment, so playback can start anywhere and a changed part is noticed.
- Every file has its own key. It is locked with the key of the server, which Windows protects for this machine. So the key of the server can be changed without writing all videos again.
- Switching it on affects new recordings. Older ones stay playable.
- **A recovery key must be saved before it can be switched on.** Without it all video is lost if the server breaks.
- Downloads, AI and live view get the video from the recorder, never from the file, so they need no changes.

**To prove in phase 12:** how much processor time it takes with 300 cameras.
**At a new installation: off, the installer asks.** Milestone has the choices None, Light and Strong, describes the change "from None", and advises at least Light (Hardening Guide; article on cybersecurity). Like there, a lost password cannot be replaced by anybody.

## 9. A second server that takes over (optional)

**One server is the normal case. TNS must be complete with it, and nothing may ask for a second one.** The user has no spare server (30 December), and small customers will not have one either.

**Today:** if the PC fails, nothing records.

**Compared (sheet row 10):** Milestone has hot and cold standby, Genetec up to three archivers for a camera, Nx moves cameras to other servers by itself, Dahua has hot standby or N+M, i2V N+1.

**What protects a single server (own judgement):**
- Services restart by themselves, and the recorder does not need the others (point 4).
- Drives in RAID, so that one broken drive loses nothing. TNS warns when a drive has errors.
- A UPS against power cuts.
- Memory cards in the cameras, fetched afterwards (phase 10).
- A backup of the settings, so that a new server takes over the cameras quickly (phase 15).

**What is built in from the start, so that a second server can come later:**
- Every camera has one owner, and management knows which recorder it is. With one server this is always the same one.
- IDs are unique across servers (point 2), and every file names the recorder that wrote it. The timeline can join files of several recorders.
- Recording twice is allowed, a gap is not. If a recorder only loses its connection to management, it goes on.
- A spare can be any PC with TNS Recorder, also a strong operator PC that takes over only the most important cameras.

**Test without a second server:** two recorders on one PC with different folders and ports; one is ended by force. That proves the logic, not the speed.

**Question:** none now. It is built when a customer wants it (phase 19).

## 10. What came from Viseron and has to change

Viseron has the MIT licence, so its code may be sold; its copyright text stays in the product. The points below are about design and about parts with other licences. File 12 of the research names the same limits.

**Blocks 300 cameras**

| Today | Instead | Phase |
|---|---|---|
| 5-second pieces, one row each, joined every hour | one continuous file, one row | 13 |
| Everything in one Python process | services | 13, 14 |
| One or two FFmpeg processes per camera | one recorder for all cameras | 13 |
| Looking into folders and watching them for changes to learn what was recorded | the recorder knows what it wrote | 13 |
| All live video through one thread of the web server | live video directly from the recorder | 13 |
| Up to 100 connections to the database from one process, with standard settings of PostgreSQL | few connections, settings for the size of the server | 14 |
| Settings in `config.yaml`, with passwords in it | database, passwords encrypted | 14, 15 |

**To solve before the first sale**

| Part | Reason | Instead |
|---|---|---|
| `yolo` (Ultralytics) | AGPL-3.0, locked today | remove, `detr` stays |
| `codeprojectai` | SSPL | remove |
| `dlib` | one face model excludes commercial use | models of file 08 and 12, after a check of their licence |
| `fastalpr` | models without a stated licence, plate model from GPL code | own plate detection with PARSeq (file 12) |
| Text in the footer "licensed under the MIT License" | says TNS itself is free for all | licence of TNS, and a page with the licences of others |

**Parts for home use stay (user, 30 December)**

All components stay, as a source of ideas and because they may be used later: also `darknet`, `deepstack`, `compreface`, `edgetpu`, `hailo`, `gstreamer`, `background_subtractor`, `discord` and `gotify`. Licences are looked at before the first sale (table above). With the new recorder, `gstreamer` only works for cameras on the old one.

Removed on 30 December: the pages for editing YAML and templates, and the files for Docker and the website of Viseron.

**Stays:** web interface, users and rights, camera adapters, tripwire, evidence, alerts, TNS Player, PostgreSQL.

## 11. Doors and access control

**Today:** nothing.

**Compared:** Milestone connects systems of other makers with a paid add-on (XProtect Access). Axis has its own (Secure Entry). Genetec has it in the same platform (file 01). For HikCentral and Dahua the search gave no source.

**Proposal:** TNS builds no door system. Like Milestone it connects existing ones: a door event shows its camera and is saved with the video. The API (point 3) gets events from outside for this from the start; the connection itself comes when a customer asks (phase 20). It is also needed for tail-gating (sheet VA-06).

## What the user still decides

1. This design as a whole.
2. Until phase 15: the price per camera, and the company name for the certificate.
