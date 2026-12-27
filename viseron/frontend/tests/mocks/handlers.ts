import { HttpResponse, http } from "msw";
import { getDayjs } from "tests/mocks/clock";
import {
  getMockComponentDetail,
  getMockComponents,
  updateMockComponent,
} from "tests/mocks/helpers/components";
import {
  cameraEventsResponse,
  eventsDatesOfInterestResponse,
} from "tests/mocks/helpers/events";
import {
  type VideoLoader,
  recordingPlaylistResponse,
  timePeriodPlaylistResponse,
} from "tests/mocks/helpers/hls";
import { mockLogs } from "tests/mocks/helpers/logs";
import {
  type TimelapseGap,
  timelapseDatesOfInterestResponse,
  timelapseFramesResponse,
  timelapseSummaryResponse,
} from "tests/mocks/helpers/timelapse";

import type {
  PtzNodesResponse,
  PtzPresetsResponse,
} from "lib/api/actions/onvif/types";
import type { LogsResponse } from "lib/api/logger";
import type {
  OnvifDiscoverResponse,
  OnvifEnableAllResponse,
  OnvifProfilesRequest,
  OnvifProfilesResponse,
} from "lib/api/onvif";
import type {
  BrowseDirectoriesResponse,
  BrowseNativeDirectoryPayload,
  CameraRecordingConfig,
  CreateDirectoryPayload,
  OpenNativeDirectoryPayload,
  PlaybackSettings,
  PlaybackSummary,
  RecordingFormat,
  RecordingFormatOption,
  RecordingModeId,
  RecordingModeOption,
  RecordingSettingsResponse,
  UpdateCameraRecordingPayload,
  UpdateRecordingSettingsPayload,
} from "lib/api/recording";
import * as types from "lib/types";

const MOCK_RECORDING_MODES: RecordingModeOption[] = [
  {
    id: "off",
    label: "Off (Live View Only)",
    description:
      "Live view only; continuous and event-triggered recording are disabled.",
    continuous_recording: false,
    motion_trigger: false,
    yolo_enabled: false,
  },
  {
    id: "motion_only",
    label: "Motion Only",
    description: "Record video clips when pixel motion is detected.",
    continuous_recording: false,
    motion_trigger: true,
    yolo_enabled: false,
  },
  {
    id: "continuous_only",
    label: "24/7 Continuous Only",
    description:
      "Record 24/7 continuous footage without motion or AI event triggers.",
    continuous_recording: true,
    motion_trigger: false,
    yolo_enabled: false,
  },
  {
    id: "continuous_motion",
    label: "24/7 Continuous + Motion Events",
    description: "Record 24/7 footage and mark event clips on motion.",
    continuous_recording: true,
    motion_trigger: true,
    yolo_enabled: false,
  },
  {
    id: "ai_yolo",
    label: "AI Object Detection (YOLO)",
    description:
      "Record events only when tracked AI objects (e.g. person) are detected.",
    continuous_recording: false,
    motion_trigger: false,
    yolo_enabled: true,
  },
  {
    id: "continuous_ai",
    label: "24/7 Continuous + AI (YOLO)",
    description: "Record 24/7 footage and tag AI object events.",
    continuous_recording: true,
    motion_trigger: false,
    yolo_enabled: true,
  },
  {
    id: "motion_ai_hybrid",
    label: "Motion + AI Hybrid",
    description:
      "Trigger recording on either pixel motion or AI object detection.",
    continuous_recording: false,
    motion_trigger: true,
    yolo_enabled: true,
  },
];

const MOCK_RECORDING_FORMATS: RecordingFormatOption[] = [
  {
    id: "copy",
    label: "Stream Copy (Original)",
    description:
      "Recommended: remux the main (HD) camera stream with zero re-encoding. Does not change resolution. Live multi-grid stays on the SD substream.",
    codec: null,
  },
  {
    id: "mp4",
    label: "MP4 (H.264)",
    description:
      "Re-encode the main stream to H.264 MP4 for browser compatibility. Same resolution as the main stream; higher CPU than Stream Copy.",
    codec: "libx264",
  },
  {
    id: "h265",
    label: "H.265 (HEVC)",
    description:
      "Re-encode the main stream to H.265/HEVC for smaller files. Same resolution as the main stream; higher CPU than Stream Copy.",
    codec: "libx265",
  },
  {
    id: "h265_plus",
    label: "H.265+ (High Compression)",
    description:
      "Long-GOP H.265 re-encode of the main stream for maximum storage savings. Same resolution as the main stream; highest CPU cost.",
    codec: "libx265",
  },
];

function createMockRecordingState() {
  const modeById = new Map<RecordingModeId, RecordingModeOption>(
    MOCK_RECORDING_MODES.map((m) => [m.id, m]),
  );

  const inferMode = (
    continuousRecording: boolean,
    motionEngine: string,
    motionTrigger: boolean,
    yoloEnabled: boolean,
  ): { mode: RecordingModeId; mode_label: string } => {
    const effMotion =
      (motionEngine === "onvif" ||
        motionEngine === "background_subtractor" ||
        motionEngine === "mog2") &&
      motionTrigger;
    const matched = MOCK_RECORDING_MODES.find(
      (preset) =>
        preset.continuous_recording === continuousRecording &&
        preset.motion_trigger === effMotion &&
        preset.yolo_enabled === yoloEnabled,
    );
    if (matched) {
      return { mode: matched.id, mode_label: matched.label };
    }
    return { mode: "custom", mode_label: "Custom" };
  };

  const makeDefaultCamera = (
    identifier: string,
    name: string,
  ): CameraRecordingConfig => ({
    identifier,
    name,
    mode: "motion_only",
    mode_label: "Motion Only",
    recording_format: "copy",
    continuous_recording: false,
    effective_continuous_recording: false,
    lookback: 5,
    idle_timeout: 30,
    max_recording_time: 300,
    create_event_clip: true,
    save_thumbnail: true,
    nvr_enabled: true,
    motion_detector: {
      engine: "background_subtractor",
      fps: 1,
      area: 0.08,
      trigger_event_recording: true,
      recorder_keepalive: true,
      max_recorder_keepalive: 30,
    },
    yolo: {
      enabled: false,
      model_path: "yolov8n.pt",
      min_confidence: 0.25,
      iou: 0.7,
      device: null,
      fps: 1,
      scan_on_motion_only: true,
      labels: [
        {
          label: "person",
          confidence: 0.75,
          trigger_event_recording: true,
          require_motion: false,
          store: true,
        },
      ],
    },
    schedule: {
      enabled: false,
      timezone: null,
      events: [],
      continuous: [],
    },
  });

  const settings: RecordingSettingsResponse = {
    modes: MOCK_RECORDING_MODES,
    mode: "motion_only",
    mode_label: "Motion Only",
    recording_format: "copy",
    recording_formats: MOCK_RECORDING_FORMATS,
    storage: {
      recorder_path: "D:\\TNS-Recordings",
      snapshots_path: "D:\\TNS-Recordings",
      sync_snapshots_path: true,
      snapshots_same_as_recorder: true,
      continuous: {
        enabled: false,
        max_age_days: 0,
        max_age_hours: 0,
        max_size_gb: 0,
      },
      events: {
        max_age_days: 7,
        max_age_hours: 0,
        max_size_gb: 0,
      },
      snapshots: {
        max_age_days: 7,
        max_size_gb: 0,
      },
      tier_count: 1,
      exists: true,
      writable: true,
      disk: {
        total_gb: 1000,
        used_gb: 250,
        free_gb: 750,
        percent: 25,
      },
    },
    recorder: {
      recording_format: "copy",
      continuous_recording: false,
      lookback: 5,
      idle_timeout: 30,
      max_recording_time: 300,
      create_event_clip: true,
      save_thumbnail: true,
    },
    motion_detector: {
      engine: "background_subtractor",
      fps: 1,
      area: 0.08,
      trigger_event_recording: true,
      recorder_keepalive: true,
      max_recorder_keepalive: 30,
    },
    yolo: {
      enabled: false,
      model_path: "yolov8n.pt",
      min_confidence: 0.25,
      iou: 0.7,
      device: null,
      fps: 1,
      scan_on_motion_only: true,
      labels: [
        {
          label: "person",
          confidence: 0.75,
          trigger_event_recording: true,
          require_motion: false,
          store: true,
        },
      ],
    },
    schedule: {
      enabled: false,
      timezone: null,
      events: [],
      continuous: [],
    },
    playback: {
      default_tab: "events",
      default_playback_speed: 1,
      lookback_adjust: true,
      group_cameras: false,
      show_mode_banner: true,
    },
    cameras: {
      camera1: makeDefaultCamera("camera1", "Camera 1"),
      camera2: makeDefaultCamera("camera2", "Camera 2"),
      camera3: makeDefaultCamera("camera3", "Camera 3"),
    },
  };

  const directoryTree: Record<string, string[]> = {
    "C:\\": ["ProgramData", "Users"],
    "C:\\ProgramData": ["TNS"],
    "C:\\ProgramData\\TNS": ["data"],
    "C:\\ProgramData\\TNS\\data": [],
    "C:\\Users": [],
    "D:\\": ["TNS-Recordings", "Archives"],
    "D:\\TNS-Recordings": ["camera1", "camera2"],
    "D:\\TNS-Recordings\\camera1": [],
    "D:\\TNS-Recordings\\camera2": [],
    "D:\\Archives": [],
  };

  const normalizeMockPath = (raw: string): string => {
    const trimmed = raw.trim();
    if (/^[A-Za-z]:$/.test(trimmed)) {
      return `${trimmed.toUpperCase()}\\`;
    }
    if (/^[A-Za-z]:\\/.test(trimmed)) {
      const normalized = `${trimmed[0].toUpperCase()}:${trimmed.slice(2).replace(/\//g, "\\")}`;
      return normalized.length > 3
        ? normalized.replace(/\\+$/, "")
        : normalized;
    }
    return trimmed;
  };

  const getParentPath = (path: string): string | null => {
    if (/^[A-Za-z]:\\$/.test(path) || path === "/") return null;
    const sepIndex = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
    if (sepIndex <= 0) return null;
    if (/^[A-Za-z]:\\/.test(path) && sepIndex === 2) {
      return `${path.slice(0, 2)}\\`;
    }
    return path.slice(0, sepIndex);
  };

  const joinMockPath = (parent: string, folderName: string): string =>
    parent.endsWith("\\") || parent.endsWith("/")
      ? `${parent}${folderName}`
      : `${parent}\\${folderName}`;

  const getBaseName = (path: string): string => {
    const idx = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
    return idx >= 0 ? path.slice(idx + 1) : path;
  };

  const buildPlaybackSummary = (): PlaybackSummary => {
    const cams = Object.values(settings.cameras);
    const continuousEnabled = cams.some(
      (cam) => cam.effective_continuous_recording,
    );
    const eventsEnabled = cams.some(
      (cam) =>
        (cam.motion_detector.engine !== "none" &&
          cam.motion_detector.trigger_event_recording) ||
        (cam.yolo.enabled &&
          cam.yolo.labels.some((lbl) => lbl.trigger_event_recording)),
    );
    const formatRetention = (days: number, hours: number, gb: number) => {
      const parts: string[] = [];
      if (days > 0) parts.push(`${days}d`);
      if (hours > 0) parts.push(`${hours}h`);
      if (gb > 0) parts.push(`${gb} GB`);
      return parts.length > 0 ? parts.join(" / ") : "Off";
    };
    return {
      mode: settings.mode,
      mode_label: settings.mode_label,
      continuous_enabled: continuousEnabled,
      events_enabled: eventsEnabled,
      events_retention_days: settings.storage.events.max_age_days,
      events_retention_label: formatRetention(
        settings.storage.events.max_age_days,
        settings.storage.events.max_age_hours,
        settings.storage.events.max_size_gb,
      ),
      continuous_retention_days: settings.storage.continuous.enabled
        ? settings.storage.continuous.max_age_days
        : 0,
      continuous_retention_label: settings.storage.continuous.enabled
        ? formatRetention(
            settings.storage.continuous.max_age_days,
            settings.storage.continuous.max_age_hours,
            settings.storage.continuous.max_size_gb,
          )
        : "Off",
      camera_count: cams.length,
      camera_modes: Object.fromEntries(
        cams.map((cam) => [
          cam.identifier,
          {
            name: cam.name,
            mode: cam.mode,
            mode_label: cam.mode_label,
            continuous_recording: cam.effective_continuous_recording,
          },
        ]),
      ),
    };
  };

  return {
    settings,
    modeById,
    inferMode,
    directoryTree,
    normalizeMockPath,
    getParentPath,
    joinMockPath,
    getBaseName,
    buildPlaybackSummary,
  };
}

export const API_BASE_URL = "/api/v1";

export type SnapshotLoader = (cameraIdentifier: string) => Promise<ArrayBuffer>;

export const timelapseFramesHandler = (gaps: TimelapseGap[] = []) =>
  http.get(
    `${API_BASE_URL}/timelapse/:camera_identifier`,
    ({ params, request }) => {
      const searchParams = new URL(request.url).searchParams;
      return timelapseFramesResponse(
        String(params.camera_identifier),
        Number(searchParams.get("start")),
        Number(searchParams.get("end")),
        Number(searchParams.get("max_frames") ?? 1800),
        gaps,
      );
    },
  );

export const createHandlers = (
  loadSnapshot: SnapshotLoader,
  loadVideo: VideoLoader,
) => {
  const recordingState = createMockRecordingState();
  return [
    http.get(`${API_BASE_URL}/auth/enabled`, () =>
      HttpResponse.json(
        { enabled: true, onboarding_complete: true },
        { status: 200 },
      ),
    ),

    http.post(`${API_BASE_URL}/auth/login`, () =>
      HttpResponse.json(
        {
          header: "testheader",
          payload: "testpayload",
          expiration: 3600,
          expires_at: getDayjs().add(1, "hour").toISOString(),
          expires_at_timestamp: getDayjs().add(1, "hour").unix(),
          session_expires_at: getDayjs().add(1, "hour").toISOString(),
          session_expires_at_timestamp: getDayjs().add(1, "hour").unix(),
        } as types.AuthTokenResponse,
        { status: 200 },
      ),
    ),

    http.get(`${API_BASE_URL}/auth/user/123456789`, () =>
      HttpResponse.json(
        {
          id: "123456789",
          name: "Test User",
          username: "testuser",
          role: "admin",
          assigned_cameras: null,
          preferences: null,
        } as types.AuthUserResponse,
        { status: 200 },
      ),
    ),

    http.get(`${API_BASE_URL}/auth/users`, () =>
      HttpResponse.json(
        {
          users: [
            {
              id: "123456789",
              name: "Test User",
              username: "testuser",
              role: "admin",
              assigned_cameras: null,
              preferences: null,
            },
            {
              id: "223456789",
              name: "Read Only",
              username: "readonly",
              role: "read",
              assigned_cameras: ["camera1"],
              preferences: null,
            },
            {
              id: "323456789",
              name: "Writer",
              username: "writer",
              role: "write",
              assigned_cameras: ["camera2", "camera3"],
              preferences: null,
            },
          ],
        } as types.AuthUsersResponse,
        { status: 200 },
      ),
    ),

    http.post(`${API_BASE_URL}/auth/token`, () => {
      const now = getDayjs().add(7, "day");
      return HttpResponse.json(
        {
          header: "testheader",
          payload: "testpayload",
          expiration: 3600,
          expires_at: now.toISOString(),
          expires_at_timestamp: now.unix(),
          session_expires_at: now.toISOString(),
          session_expires_at_timestamp: now.unix(),
        } as types.AuthTokenResponse,
        { status: 200 },
      );
    }),
    // Cameras
    http.get(`${API_BASE_URL}/cameras`, () => {
      const cameras: types.Cameras = {
        camera1: {
          identifier: "camera1",
          name: "Camera 1",
          width: 1920,
          height: 1080,
          access_token: "testtoken",
          mainstream: {
            width: 1920,
            height: 1080,
          },
          still_image: {
            refresh_interval: 5,
            available: true,
            width: 1920,
            height: 1080,
          },
          failed: false,
          is_on: true,
          live_stream_available: true,
          connected: true,
          is_recording: false,
          is_manual_recording: false,
          timelapse: true,
          notifications_configured: true,
          notifications_paused: false,
          notifications_paused_until: null,
        },
        camera2: {
          identifier: "camera2",
          name: "Camera 2",
          width: 1920,
          height: 1080,
          access_token: "testtoken",
          mainstream: {
            width: 1920,
            height: 1080,
          },
          still_image: {
            refresh_interval: 5,
            available: true,
            width: 1920,
            height: 1080,
          },
          failed: false,
          is_on: true,
          live_stream_available: true,
          connected: true,
          is_recording: true,
          is_manual_recording: false,
          timelapse: true,
          notifications_configured: true,
          notifications_paused: false,
          notifications_paused_until: null,
          ptz_support: "onvif+auto",
        },
        camera3: {
          identifier: "camera3",
          name: "Camera 3",
          width: 1920,
          height: 1080,
          access_token: "testtoken",
          mainstream: {
            width: 1920,
            height: 1080,
          },
          still_image: {
            refresh_interval: 5,
            available: true,
            width: 1920,
            height: 1080,
          },
          failed: false,
          is_on: true,
          live_stream_available: true,
          connected: true,
          is_recording: false,
          is_manual_recording: false,
          timelapse: false,
          notifications_configured: true,
          notifications_paused: false,
          notifications_paused_until: null,
        },
      };
      return HttpResponse.json(cameras, { status: 200 });
    }),
    http.get(`${API_BASE_URL}/cameras/failed`, () =>
      HttpResponse.json({}, { status: 200 }),
    ),
    // Cameras that have stored data but are no longer configured
    http.get(`${API_BASE_URL}/cameras/orphaned`, () => {
      const orphaned: types.OrphanedCameras = {
        cameras: [
          {
            camera_identifier: "camera_3",
            file_count: 12,
            size_bytes: 2621440,
            database_rows: 4,
            directories: ["/segments/camera_3", "/event_clips/camera_3"],
          },
        ],
      };
      return HttpResponse.json(orphaned, { status: 200 });
    }),
    http.delete(
      `${API_BASE_URL}/cameras/orphaned/:camera_identifier`,
      ({ params }) => {
        const orphaned: types.OrphanedCamera = {
          camera_identifier: params.camera_identifier as string,
          file_count: 12,
          size_bytes: 2621440,
          database_rows: 4,
          directories: [],
        };
        return HttpResponse.json(orphaned, { status: 200 });
      },
    ),
    // Single camera info
    http.get(`${API_BASE_URL}/camera/camera1`, () => {
      const camera: types.Camera = {
        identifier: "camera1",
        name: "Camera 1",
        width: 1920,
        height: 1080,
        access_token: "testtoken",
        mainstream: {
          width: 1920,
          height: 1080,
        },
        still_image: {
          refresh_interval: 5,
          available: true,
          width: 1920,
          height: 1080,
        },
        failed: false,
        is_on: true,
        live_stream_available: true,
        connected: true,
        is_recording: false,
        is_manual_recording: false,
        timelapse: true,
        notifications_configured: true,
        notifications_paused: false,
        notifications_paused_until: null,
      };
      return HttpResponse.json(camera, { status: 200 });
    }),
    http.get(`${API_BASE_URL}/camera/camera2`, () => {
      const camera: types.Camera = {
        identifier: "camera2",
        name: "Camera 2",
        width: 1920,
        height: 1080,
        access_token: "testtoken",
        mainstream: {
          width: 1920,
          height: 1080,
        },
        still_image: {
          refresh_interval: 5,
          available: true,
          width: 1920,
          height: 1080,
        },
        failed: false,
        is_on: true,
        live_stream_available: true,
        connected: true,
        is_recording: true,
        is_manual_recording: false,
        timelapse: true,
        notifications_configured: true,
        notifications_paused: false,
        notifications_paused_until: null,
        ptz_support: "onvif+auto",
      };
      return HttpResponse.json(camera, { status: 200 });
    }),
    http.get(`${API_BASE_URL}/camera/camera3`, () => {
      const camera: types.Camera = {
        identifier: "camera3",
        name: "Camera 3",
        width: 1920,
        height: 1080,
        access_token: "testtoken",
        mainstream: {
          width: 1920,
          height: 1080,
        },
        still_image: {
          refresh_interval: 5,
          available: true,
          width: 1920,
          height: 1080,
        },
        failed: false,
        is_on: true,
        live_stream_available: true,
        connected: true,
        is_recording: false,
        is_manual_recording: false,
        timelapse: false,
        notifications_configured: true,
        notifications_paused: false,
        notifications_paused_until: null,
      };
      return HttpResponse.json(camera, { status: 200 });
    }),
    http.get(
      `${API_BASE_URL}/camera/:camera_identifier/snapshot`,
      async ({ params }) => {
        const buffer = await loadSnapshot(String(params.camera_identifier));
        return HttpResponse.arrayBuffer(buffer, {
          status: 200,
          headers: { "Content-Type": "image/jpeg" },
        });
      },
    ),
    http.post(`${API_BASE_URL}/camera/:camera_identifier/snapshot/cache`, () =>
      HttpResponse.json({ success: true, cached: true }, { status: 200 }),
    ),
    http.get(
      `${API_BASE_URL}/cameras/:camera_identifier/credentials`,
      ({ params }) => {
        const identifier = String(params.camera_identifier);
        return HttpResponse.json(
          {
            identifier,
            name: identifier,
            host: "192.168.1.50",
            port: 554,
            path: "/stream1",
            substream_path: "/stream2",
            stream_format: "rtsp",
            username: "admin",
            has_password: true,
          },
          { status: 200 },
        );
      },
    ),
    http.put(
      `${API_BASE_URL}/cameras/:camera_identifier/credentials`,
      ({ params }) => {
        const identifier = String(params.camera_identifier);
        return HttpResponse.json(
          {
            identifier,
            name: identifier,
            message: "Credentials updated",
          },
          { status: 200 },
        );
      },
    ),

    // Continuous recordings & delete handlers
    http.get(`${API_BASE_URL}/locks`, () =>
      HttpResponse.json({ locks: [], size_bytes: 0 }),
    ),
    http.get(`${API_BASE_URL}/recordings/continuous`, () =>
      HttpResponse.json({} as types.ContinuousRecordingsAll, { status: 200 }),
    ),
    http.get(`${API_BASE_URL}/recordings/continuous/:camera_identifier`, () =>
      HttpResponse.json({} as types.ContinuousRecordingsByDate, {
        status: 200,
      }),
    ),
    http.get(
      `${API_BASE_URL}/recordings/continuous/:camera_identifier/:date`,
      () =>
        HttpResponse.json({} as types.ContinuousRecordingsByDate, {
          status: 200,
        }),
    ),
    http.delete(
      `${API_BASE_URL}/recordings/continuous/:camera_identifier`,
      () =>
        HttpResponse.json(
          {
            deleted_segments: 0,
            deleted_files_on_disk: 0,
          } as types.DeleteContinuousRecordingResponse,
          { status: 200 },
        ),
    ),
    http.delete(
      `${API_BASE_URL}/recordings/continuous/:camera_identifier/:date`,
      () =>
        HttpResponse.json(
          {
            deleted_segments: 0,
            deleted_files_on_disk: 0,
          } as types.DeleteContinuousRecordingResponse,
          { status: 200 },
        ),
    ),
    http.delete(`${API_BASE_URL}/recordings`, () =>
      HttpResponse.json(
        {
          deleted_recordings: 0,
          deleted_segments: 0,
          deleted_files_on_disk: 0,
        } as types.DeleteAllRecordingsResponse,
        { status: 200 },
      ),
    ),
    http.delete(`${API_BASE_URL}/recordings/:camera_identifier`, () =>
      HttpResponse.json({ success: true } as types.APISuccessResponse, {
        status: 200,
      }),
    ),
    http.delete(`${API_BASE_URL}/recordings/:camera_identifier/:date`, () =>
      HttpResponse.json({ success: true } as types.APISuccessResponse, {
        status: 200,
      }),
    ),
    http.delete(
      `${API_BASE_URL}/recordings/:camera_identifier/:date/:recording_id`,
      () =>
        HttpResponse.json({ success: true } as types.APISuccessResponse, {
          status: 200,
        }),
    ),

    // Recordings list
    http.get(`${API_BASE_URL}/recordings/camera1`, () => {
      const today = getDayjs().format("YYYY-MM-DD");
      const yesterday = getDayjs().subtract(1, "day").format("YYYY-MM-DD");
      return HttpResponse.json(
        {
          [today]: {
            "2": {
              id: 2,
              camera_identifier: "camera1",
              start_time: getDayjs().subtract(1, "hour").toISOString(),
              start_timestamp: getDayjs().subtract(1, "hour").unix(),
              end_time: getDayjs().subtract(55, "minute").toISOString(),
              end_timestamp: getDayjs().subtract(55, "minute").unix(),
              trigger_type: "object",
              trigger_id: null,
              thumbnail_path: "/files/tier1/thumbnails/camera1/2.jpg",
              hls_url: "/api/v1/hls/camera1/2/index.m3u8",
            },
          },
          [yesterday]: {
            "1": {
              id: 1,
              camera_identifier: "camera1",
              start_time: getDayjs().subtract(1, "day").toISOString(),
              start_timestamp: getDayjs().subtract(1, "day").unix(),
              end_time: getDayjs()
                .subtract(1, "day")
                .add(5, "minute")
                .toISOString(),
              end_timestamp: getDayjs()
                .subtract(1, "day")
                .add(5, "minute")
                .unix(),
              trigger_type: "motion",
              trigger_id: null,
              thumbnail_path: "/files/tier1/thumbnails/camera1/1.jpg",
              hls_url: "/api/v1/hls/camera1/1/index.m3u8",
            },
          },
        } as types.RecordingsCamera,
        { status: 200 },
      );
    }),
    http.get(`${API_BASE_URL}/recordings/camera2`, () => {
      const today = getDayjs().format("YYYY-MM-DD");
      const yesterday = getDayjs().subtract(1, "day").format("YYYY-MM-DD");
      return HttpResponse.json(
        {
          [today]: {
            "4": {
              id: 4,
              camera_identifier: "camera2",
              start_time: getDayjs().subtract(1, "hour").toISOString(),
              start_timestamp: getDayjs().subtract(1, "hour").unix(),
              end_time: getDayjs().subtract(55, "minute").toISOString(),
              end_timestamp: getDayjs().subtract(55, "minute").unix(),
              trigger_type: "object",
              trigger_id: null,
              thumbnail_path: "/files/tier1/thumbnails/camera2/4.jpg",
              hls_url: "/api/v1/hls/camera2/4/index.m3u8",
            },
          },
          [yesterday]: {
            "3": {
              id: 3,
              camera_identifier: "camera2",
              start_time: getDayjs().subtract(1, "day").toISOString(),
              start_timestamp: getDayjs().subtract(1, "day").unix(),
              end_time: getDayjs()
                .subtract(1, "day")
                .add(5, "minute")
                .toISOString(),
              end_timestamp: getDayjs()
                .subtract(1, "day")
                .add(5, "minute")
                .unix(),
              trigger_type: "motion",
              trigger_id: null,
              thumbnail_path: "/files/tier1/thumbnails/camera2/3.jpg",
              hls_url: "/api/v1/hls/camera2/3/index.m3u8",
            },
          },
        } as types.RecordingsCamera,
        { status: 200 },
      );
    }),
    http.get(`${API_BASE_URL}/recordings/camera3`, () =>
      HttpResponse.json({}, { status: 200 }),
    ),

    http.get(
      `${API_BASE_URL}/events/:camera_identifier`,
      ({ params, request }) =>
        cameraEventsResponse(
          String(params.camera_identifier),
          new URL(request.url).searchParams,
        ),
    ),
    http.post(`${API_BASE_URL}/events/dates_of_interest`, async ({ request }) =>
      eventsDatesOfInterestResponse(
        ((await request.json()) as { camera_identifiers: string[] })
          .camera_identifiers,
      ),
    ),

    http.get(
      `${API_BASE_URL}/hls/:camera_identifier/index.m3u8`,
      ({ params, request }) =>
        timePeriodPlaylistResponse(
          loadVideo,
          String(params.camera_identifier),
          Number(new URL(request.url).searchParams.get("start_timestamp")),
        ),
    ),
    http.get(
      `${API_BASE_URL}/hls/:camera_identifier/:recording_id/index.m3u8`,
      ({ params }) =>
        recordingPlaylistResponse(loadVideo, String(params.camera_identifier)),
    ),

    // Recording thumbnails and event snapshots reuse the camera snapshot
    http.get("/files/:tier/:category/:camera/:file", async ({ params }) =>
      HttpResponse.arrayBuffer(await loadSnapshot(String(params.camera)), {
        status: 200,
        headers: { "Content-Type": "image/jpeg" },
      }),
    ),
    http.get("/files/segments/:camera/:file", async ({ params }) =>
      HttpResponse.arrayBuffer(
        await loadVideo.load(`${String(params.camera)}/${String(params.file)}`),
        {
          status: 200,
          headers: { "Content-Type": "video/mp4" },
        },
      ),
    ),

    // Profile
    http.get(`${API_BASE_URL}/profile/available_timezones`, () =>
      HttpResponse.json(
        {
          timezones: ["UTC", "America/New_York", "Europe/London", "Asia/Tokyo"],
        },
        { status: 200 },
      ),
    ),
    http.get(`${API_BASE_URL}/profile/access_tokens`, () =>
      HttpResponse.json(
        {
          access_tokens: [
            {
              id: "1",
              name: "Token 1",
              created_at: getDayjs().unix(),
              expires_at: getDayjs().add(1, "year").unix(),
              last_used_at: getDayjs().add(1234, "minutes").unix(),
              last_used_by: "testuser",
            },
          ],
        } as types.AccessTokensResponse,
        { status: 200 },
      ),
    ),
    http.put(`${API_BASE_URL}/profile/preferences`, () =>
      HttpResponse.json({}, { status: 200 }),
    ),
    http.put(`${API_BASE_URL}/profile/display_name`, () =>
      HttpResponse.json({}, { status: 200 }),
    ),

    // Tune
    http.get(`${API_BASE_URL}/tune`, () => {
      const tuneConfig: Record<string, Record<string, Record<string, any>>> = {
        camera1: {
          camera: {
            ffmpeg: {
              recorder: { idle_timeout: 10 },
            },
          },
          object_detector: {
            darknet: {
              labels: [
                {
                  label: "person",
                  confidence: 0.8,
                  trigger_event_recording: true,
                },
                {
                  label: "car",
                  confidence: 0.7,
                  trigger_event_recording: false,
                },
              ],
              zones: [
                {
                  name: "zone1",
                  coordinates: [
                    { x: 0, y: 0 },
                    { x: 100, y: 0 },
                    { x: 100, y: 100 },
                    { x: 0, y: 100 },
                  ],
                  labels: [{ label: "person", confidence: 0.8 }],
                },
              ],
              mask: [],
              available_labels: ["person", "car", "dog", "cat"],
            },
          },
          motion_detector: {
            mog2: {
              mask: [],
            },
          },
        },
        camera2: {
          camera: {
            ffmpeg: {
              recorder: { idle_timeout: 15 },
            },
          },
          object_detector: {
            darknet: {
              labels: [
                {
                  label: "person",
                  confidence: 0.9,
                  trigger_event_recording: true,
                },
              ],
              zones: [],
              mask: [],
              available_labels: ["person", "car", "dog", "cat"],
            },
          },
          motion_detector: {
            mog2: {
              mask: [],
            },
          },
        },
      };
      return HttpResponse.json(tuneConfig, { status: 200 });
    }),
    http.get(`${API_BASE_URL}/tune/:camera_identifier`, ({ params }) => {
      const tuneConfigs: Record<string, Record<string, Record<string, any>>> = {
        camera1: {
          camera: {
            ffmpeg: {
              recorder: { idle_timeout: 10 },
            },
          },
          object_detector: {
            darknet: {
              labels: [
                {
                  label: "person",
                  confidence: 0.8,
                  trigger_event_recording: true,
                },
                {
                  label: "car",
                  confidence: 0.7,
                  trigger_event_recording: false,
                },
              ],
              zones: [
                {
                  name: "zone1",
                  coordinates: [
                    { x: 0, y: 0 },
                    { x: 100, y: 0 },
                    { x: 100, y: 100 },
                    { x: 0, y: 100 },
                  ],
                  labels: [{ label: "person", confidence: 0.8 }],
                },
              ],
              mask: [],
              available_labels: ["person", "car", "dog", "cat"],
            },
          },
          motion_detector: {
            mog2: {
              mask: [],
            },
          },
        },
        camera2: {
          camera: {
            ffmpeg: {
              recorder: { idle_timeout: 15 },
            },
          },
          object_detector: {
            darknet: {
              labels: [
                {
                  label: "person",
                  confidence: 0.9,
                  trigger_event_recording: true,
                },
              ],
              zones: [],
              mask: [],
              available_labels: ["person", "car", "dog", "cat"],
            },
          },
          motion_detector: {
            mog2: {
              mask: [],
            },
          },
        },
        camera3: {
          camera: {
            ffmpeg: {
              recorder: { idle_timeout: 10 },
            },
          },
        },
      };
      const identifier = params.camera_identifier as string;
      const config = tuneConfigs[identifier];
      if (!config) {
        return HttpResponse.json(
          { error: `Camera '${identifier}' not found.` },
          { status: 404 },
        );
      }
      return HttpResponse.json(config, { status: 200 });
    }),
    http.put(`${API_BASE_URL}/tune/:camera_identifier`, async ({ request }) => {
      const body = (await request.json()) as {
        domain?: string;
        component?: string;
        data?: any;
      };
      if (!body.domain || !body.component) {
        return HttpResponse.json(
          { error: "Missing 'domain' or 'component' in request" },
          { status: 400 },
        );
      }
      return HttpResponse.json({ success: true }, { status: 200 });
    }),

    // Logger
    http.get(`${API_BASE_URL}/logger/logs`, ({ request }) => {
      const url = new URL(request.url);
      const lines = Number(url.searchParams.get("lines") ?? 500);
      const search = url.searchParams.get("search");
      const level = url.searchParams.get("level");

      const logs = mockLogs()
        .filter((entry) => (level ? entry.level === level : true))
        .filter((entry) =>
          search
            ? entry.raw.toLowerCase().includes(search.toLowerCase())
            : true,
        )
        .slice(-lines);

      return HttpResponse.json(
        {
          logs,
          total_lines_returned: logs.length,
          requested_lines: lines,
          file_exists: true,
          file_size: 1048576,
          filters: { search, level },
        } as LogsResponse,
        { status: 200 },
      );
    }),
    http.get(`${API_BASE_URL}/logger/config`, () =>
      HttpResponse.json(
        {
          default_level: "info",
          logs: { "viseron.components.ffmpeg": "debug" },
          cameras: { camera2: "debug" },
        },
        { status: 200 },
      ),
    ),
    // ONVIF PTZ
    http.get(`${API_BASE_URL}/actions/onvif/ptz/:camera_identifier/nodes`, () =>
      HttpResponse.json(
        {
          nodes: [
            {
              token: "PTZNodeToken",
              Name: "PTZNode",
              HomeSupported: true,
              MaximumNumberOfPresets: 255,
              SupportedPTZSpaces: {
                AbsolutePanTiltPositionSpace: [
                  { XRange: { Min: -1, Max: 1 }, YRange: { Min: -1, Max: 1 } },
                ],
                ContinuousPanTiltVelocitySpace: [
                  { XRange: { Min: -1, Max: 1 }, YRange: { Min: -1, Max: 1 } },
                ],
                ContinuousZoomVelocitySpace: [{ XRange: { Min: -1, Max: 1 } }],
                PanTiltSpeedSpace: [{ XRange: { Min: 0, Max: 1 } }],
                ZoomSpeedSpace: [{ XRange: { Min: 0, Max: 1 } }],
              },
            },
          ],
        } as PtzNodesResponse,
        { status: 200 },
      ),
    ),
    http.get(
      `${API_BASE_URL}/actions/onvif/ptz/:camera_identifier/presets`,
      () =>
        HttpResponse.json(
          {
            presets: [
              {
                Name: "Driveway",
                type: "onvif",
                token: "1",
                PTZPosition: { PanTilt: { x: -0.4, y: 0.1 }, Zoom: { x: 0.2 } },
              },
              {
                Name: "Front door",
                type: "onvif",
                token: "2",
                PTZPosition: { PanTilt: { x: 0.35, y: -0.05 }, Zoom: { x: 0 } },
              },
            ],
          } as PtzPresetsResponse,
          { status: 200 },
        ),
    ),
    http.all(
      `${API_BASE_URL}/actions/onvif/ptz/:camera_identifier/:action`,
      () =>
        HttpResponse.json({ success: true } as types.APISuccessResponse, {
          status: 200,
        }),
    ),

    // ONVIF Discovery, Profile Probing & Global Enablement
    http.post(`${API_BASE_URL}/onvif/discover`, () =>
      HttpResponse.json(
        {
          devices: [
            {
              host: "192.168.11.30",
              port: 8899,
              use_https: false,
              hostname: "front-gate-cam",
              name: "Front Gate ONVIF",
              hardware: "IPC-HDW2431T",
              location: null,
              xaddrs: ["http://192.168.11.30:8899/onvif/device_service"],
              scopes: [
                "onvif://www.onvif.org/name/Front%20Gate%20ONVIF",
                "onvif://www.onvif.org/hardware/IPC-HDW2431T",
              ],
              types: ["dn:NetworkVideoTransmitter"],
              services: [],
            },
            {
              host: "192.168.11.75",
              port: 80,
              use_https: false,
              hostname: "nvr-office",
              name: "Office NVR",
              hardware: "DS-7616NI",
              location: null,
              xaddrs: ["http://192.168.11.75:80/onvif/device_service"],
              scopes: [
                "onvif://www.onvif.org/name/Office%20NVR",
                "onvif://www.onvif.org/hardware/DS-7616NI",
              ],
              types: ["dn:NetworkVideoTransmitter"],
              services: [],
            },
          ],
          count: 2,
        } as OnvifDiscoverResponse,
        { status: 200 },
      ),
    ),

    http.post(`${API_BASE_URL}/onvif/profiles`, async ({ request }) => {
      const body = (await request
        .json()
        .catch(() => ({}))) as Partial<OnvifProfilesRequest>;
      const host = body.host?.trim();
      if (!host) {
        return HttpResponse.json(
          { status: 400, error: "Invalid body: required key not provided" },
          { status: 400 },
        );
      }

      let resolvedPort = 8899;
      if (typeof body.port === "number" && body.port > 0) {
        resolvedPort = body.port;
      } else if (
        typeof body.port === "string" &&
        body.port.trim() &&
        body.port.trim().toLowerCase() !== "auto"
      ) {
        const parsed = Number.parseInt(body.port.trim(), 10);
        if (Number.isInteger(parsed) && parsed > 0) {
          resolvedPort = parsed;
        }
      }

      const mainProfile = {
        token: "Profile_Main",
        name: "MainStream",
        video_source_token: "VideoSource_1",
        encoding: "H264",
        width: 1920,
        height: 1080,
        fps: 25,
        bitrate: 4096,
        has_ptz: true,
        rtsp_url: `rtsp://${host}:554/cam/realmonitor?channel=1&subtype=0`,
        rtsp_path: "/cam/realmonitor?channel=1&subtype=0",
        rtsp_port: 554,
      };
      const subProfile = {
        token: "Profile_Sub",
        name: "SubStream",
        video_source_token: "VideoSource_1",
        encoding: "H264",
        width: 640,
        height: 480,
        fps: 15,
        bitrate: 512,
        has_ptz: true,
        rtsp_url: `rtsp://${host}:554/cam/realmonitor?channel=1&subtype=1`,
        rtsp_path: "/cam/realmonitor?channel=1&subtype=1",
        rtsp_port: 554,
      };

      const payload: OnvifProfilesResponse = {
        host,
        resolved_port: resolvedPort,
        use_https: Boolean(body.use_https),
        device_info: {
          manufacturer: "Dahua",
          model: "IPC-HDW2431T",
          firmware_version: "2.820.0",
          serial_number: "SN123456",
        },
        ptz_supported: true,
        profiles: [mainProfile, subProfile],
        channels: [
          {
            video_source_token: "VideoSource_1",
            channel_index: 1,
            channel_name: "Front Gate",
            main_profile: mainProfile.token,
            substream_profile: subProfile.token,
            main_path: mainProfile.rtsp_path,
            substream_path: subProfile.rtsp_path,
            rtsp_port: 554,
            profiles: [mainProfile, subProfile],
          },
        ],
        recommended_main_profile: mainProfile.token,
        recommended_substream_profile: subProfile.token,
        recommended_main_path: mainProfile.rtsp_path,
        recommended_substream_path: subProfile.rtsp_path,
        recommended_rtsp_port: 554,
      };
      return HttpResponse.json(payload, { status: 200 });
    }),

    http.post(`${API_BASE_URL}/onvif/enable-all`, () =>
      HttpResponse.json(
        {
          added: ["camera1", "camera3"],
          skipped: ["camera2"],
          failed: [],
          total_configured: 3,
          reloaded: true,
        } as OnvifEnableAllResponse,
        { status: 200 },
      ),
    ),

    // Timelapse
    http.get(`${API_BASE_URL}/timelapse`, () => timelapseSummaryResponse()),
    timelapseFramesHandler(),
    http.get(
      `${API_BASE_URL}/timelapse/:camera_identifier/dates_of_interest`,
      () => timelapseDatesOfInterestResponse(),
    ),
    http.get("/file/:camera_identifier/:file_key", async ({ params }) => {
      const buffer = await loadSnapshot(String(params.camera_identifier));
      return HttpResponse.arrayBuffer(buffer, {
        status: 200,
        headers: { "Content-Type": "image/jpeg" },
      });
    }),
    // Downloads of exports and rendered timelapses, nothing is actually rendered
    http.get(`${API_BASE_URL}/download`, () =>
      // Not empty, the browser only reports download progress for a body
      HttpResponse.arrayBuffer(new ArrayBuffer(1024), {
        status: 200,
        headers: { "Content-Type": "video/mp4" },
      }),
    ),

    // Components
    http.get(`${API_BASE_URL}/components`, ({ request }) => {
      const includeInternalParam = new URL(request.url).searchParams.get(
        "include_internal",
      );
      const includeInternal =
        includeInternalParam === "true" || includeInternalParam === "1";
      return HttpResponse.json(
        { components: getMockComponents(includeInternal) },
        { status: 200 },
      );
    }),
    http.get(`${API_BASE_URL}/components/:component_name`, ({ params }) => {
      const detail = getMockComponentDetail(String(params.component_name));
      if (!detail) {
        return HttpResponse.json(
          {
            status: 404,
            error: `Unknown component '${String(params.component_name)}'`,
          },
          { status: 404 },
        );
      }
      return HttpResponse.json(detail, { status: 200 });
    }),
    http.put(
      `${API_BASE_URL}/components/:component_name`,
      async ({ params, request }) => {
        const body = (await request.json()) as types.UpdateComponentPayload;
        const result = updateMockComponent(String(params.component_name), body);
        return HttpResponse.json(result.body, { status: result.status });
      },
    ),
    http.post(
      `${API_BASE_URL}/components/:component_name/config`,
      async ({ params, request }) => {
        const body = (await request.json()) as types.UpdateComponentPayload;
        const result = updateMockComponent(String(params.component_name), body);
        return HttpResponse.json(result.body, { status: result.status });
      },
    ),

    // Recording settings, directory browser, camera overrides, playback
    http.get(`${API_BASE_URL}/recording/settings`, () =>
      HttpResponse.json(recordingState.settings, { status: 200 }),
    ),

    http.get(`${API_BASE_URL}/recording/yolo/status`, () =>
      HttpResponse.json(
        {
          status: recordingState.settings.yolo.enabled ? "ready" : "idle",
          model_path: recordingState.settings.yolo.model_path,
          device: recordingState.settings.yolo.device ?? "cpu",
          accelerator_tier: "cpu",
          half_precision: false,
          error: null,
          active_models: [],
        },
        { status: 200 },
      ),
    ),

    http.post(`${API_BASE_URL}/recording/yolo/warmup`, async ({ request }) => {
      const body = (await request.json().catch(() => ({}))) as {
        model_path?: string | null;
        device?: string | null;
      };
      return HttpResponse.json(
        {
          status: "warming_up",
          model_path:
            body?.model_path || recordingState.settings.yolo.model_path,
          device: body?.device || recordingState.settings.yolo.device || "cpu",
          accelerator_tier: "cpu",
          half_precision: false,
          error: null,
          active_models: [],
        },
        { status: 200 },
      );
    }),

    http.put(`${API_BASE_URL}/recording/settings`, async ({ request }) => {
      const body = (await request.json()) as UpdateRecordingSettingsPayload;
      const { settings, modeById, inferMode } = recordingState;

      const prevStorageKey = JSON.stringify({
        recorder_path: settings.storage.recorder_path,
        snapshots_path: settings.storage.snapshots_path,
        continuous: settings.storage.continuous,
        events: settings.storage.events,
        snapshots: settings.storage.snapshots,
      });

      if (body.mode && body.mode !== "custom") {
        const preset = modeById.get(body.mode);
        if (!preset) {
          return HttpResponse.json(
            { status: 400, error: `Unknown recording mode '${body.mode}'` },
            { status: 400 },
          );
        }
        settings.recorder.continuous_recording = preset.continuous_recording;
        settings.motion_detector.trigger_event_recording =
          preset.motion_trigger;
        if (preset.motion_trigger) {
          if (settings.motion_detector.engine === "none") {
            settings.motion_detector.engine = "onvif";
          }
        } else {
          settings.motion_detector.engine = "none";
          settings.yolo.scan_on_motion_only = false;
        }
        settings.yolo.enabled = preset.yolo_enabled;
        if (body.mode === "motion_ai_hybrid") {
          settings.yolo.scan_on_motion_only = true;
        }
      }

      if (body.recorder) {
        Object.assign(settings.recorder, body.recorder);
      }
      const nextFormat =
        body.recording_format ?? body.recorder?.recording_format;
      if (
        nextFormat &&
        ["copy", "mp4", "h265", "h265_plus"].includes(nextFormat)
      ) {
        settings.recording_format = nextFormat as RecordingFormat;
        settings.recorder.recording_format = nextFormat as RecordingFormat;
      }
      if (typeof body.continuous_recording === "boolean") {
        settings.recorder.continuous_recording = body.continuous_recording;
      }
      if (typeof body.lookback === "number") {
        settings.recorder.lookback = body.lookback;
      }
      if (typeof body.idle_timeout === "number") {
        settings.recorder.idle_timeout = body.idle_timeout;
      }
      if (typeof body.max_recording_time === "number") {
        settings.recorder.max_recording_time = body.max_recording_time;
      }
      if (typeof body.create_event_clip === "boolean") {
        settings.recorder.create_event_clip = body.create_event_clip;
      }
      if (typeof body.save_thumbnail === "boolean") {
        settings.recorder.save_thumbnail = body.save_thumbnail;
      }
      if (body.motion_detector) {
        Object.assign(settings.motion_detector, body.motion_detector);
      }
      if (body.yolo) {
        Object.assign(settings.yolo, body.yolo);
      }
      if (body.schedule) {
        Object.assign(settings.schedule, body.schedule);
        settings.schedule.enabled =
          Boolean(settings.schedule.enabled) &&
          (settings.schedule.events.length > 0 ||
            settings.schedule.continuous.length > 0);
      }

      const nextRecorderPath =
        body.storage?.recorder_path ?? body.recorder_path;
      if (nextRecorderPath) {
        settings.storage.recorder_path = nextRecorderPath;
      }
      const nextSnapshotsSame =
        body.storage?.snapshots_same_as_recorder ??
        body.snapshots_same_as_recorder ??
        body.storage?.sync_snapshots_path ??
        body.sync_snapshots_path;
      if (typeof nextSnapshotsSame === "boolean") {
        settings.storage.sync_snapshots_path = nextSnapshotsSame;
        settings.storage.snapshots_same_as_recorder = nextSnapshotsSame;
      } else {
        settings.storage.sync_snapshots_path = true;
        settings.storage.snapshots_same_as_recorder = true;
      }
      if (settings.storage.sync_snapshots_path) {
        settings.storage.snapshots_path = settings.storage.recorder_path;
      } else if (body.storage?.snapshots_path ?? body.snapshots_path) {
        settings.storage.snapshots_path =
          body.storage?.snapshots_path ??
          body.snapshots_path ??
          settings.storage.recorder_path;
      }
      if (body.storage?.continuous) {
        Object.assign(settings.storage.continuous, body.storage.continuous);
      }
      if (settings.recorder.continuous_recording) {
        settings.storage.continuous.enabled = true;
        if (
          settings.storage.continuous.max_age_days === 0 &&
          settings.storage.continuous.max_age_hours === 0 &&
          settings.storage.continuous.max_size_gb === 0
        ) {
          settings.storage.continuous.max_age_days = 7;
        }
      }
      if (body.storage?.events) {
        Object.assign(settings.storage.events, body.storage.events);
      }
      if (body.storage?.snapshots) {
        Object.assign(settings.storage.snapshots, body.storage.snapshots);
      }
      if (body.playback) {
        Object.assign(settings.playback, body.playback);
      }

      const inferred = inferMode(
        settings.recorder.continuous_recording,
        settings.motion_detector.engine,
        settings.motion_detector.trigger_event_recording,
        settings.yolo.enabled,
      );
      settings.mode = inferred.mode;
      settings.mode_label = inferred.mode_label;

      if (body.apply_to_all_cameras !== false) {
        Object.values(settings.cameras).forEach((cam) => {
          cam.mode = settings.mode;
          cam.mode_label = settings.mode_label;
          cam.recording_format = settings.recording_format;
          cam.continuous_recording = settings.recorder.continuous_recording;
          cam.effective_continuous_recording =
            settings.recorder.continuous_recording &&
            settings.storage.continuous.enabled;
          cam.lookback = settings.recorder.lookback;
          cam.idle_timeout = settings.recorder.idle_timeout;
          cam.max_recording_time = settings.recorder.max_recording_time;
          cam.create_event_clip = settings.recorder.create_event_clip;
          cam.save_thumbnail = settings.recorder.save_thumbnail;
          cam.motion_detector = { ...settings.motion_detector };
          cam.yolo = {
            ...settings.yolo,
            labels: settings.yolo.labels.map((lbl) => ({ ...lbl })),
          };
          cam.schedule = {
            ...settings.schedule,
            events: settings.schedule.events.map((ev) => ({ ...ev })),
            continuous: settings.schedule.continuous.map((c) => ({ ...c })),
          };
        });
      }

      const nextStorageKey = JSON.stringify({
        recorder_path: settings.storage.recorder_path,
        snapshots_path: settings.storage.snapshots_path,
        continuous: settings.storage.continuous,
        events: settings.storage.events,
        snapshots: settings.storage.snapshots,
      });
      const storageChanged = prevStorageKey !== nextStorageKey;

      return HttpResponse.json(
        {
          success: true,
          restart_required: storageChanged,
          storage_changed: storageChanged,
          settings,
          errors: [],
        },
        { status: 200 },
      );
    }),

    http.put(
      `${API_BASE_URL}/recording/cameras/:camera_identifier`,
      async ({ params, request }) => {
        const cameraId = String(params.camera_identifier);
        const { settings, modeById, inferMode } = recordingState;
        const cam = settings.cameras[cameraId];
        if (!cam) {
          return HttpResponse.json(
            {
              status: 404,
              error: `Camera '${cameraId}' not found in configuration`,
            },
            { status: 404 },
          );
        }
        const body = (await request.json()) as UpdateCameraRecordingPayload;

        if (body.reset_to_defaults) {
          cam.continuous_recording = settings.recorder.continuous_recording;
          cam.lookback = settings.recorder.lookback;
          cam.idle_timeout = settings.recorder.idle_timeout;
          cam.max_recording_time = settings.recorder.max_recording_time;
          cam.create_event_clip = settings.recorder.create_event_clip;
          cam.save_thumbnail = settings.recorder.save_thumbnail;
          cam.motion_detector = { ...settings.motion_detector };
          cam.yolo = {
            ...settings.yolo,
            labels: settings.yolo.labels.map((lbl) => ({ ...lbl })),
          };
          cam.schedule = {
            ...settings.schedule,
            events: settings.schedule.events.map((ev) => ({ ...ev })),
            continuous: settings.schedule.continuous.map((c) => ({ ...c })),
          };
        } else {
          if (body.mode && body.mode !== "custom") {
            const preset = modeById.get(body.mode);
            if (!preset) {
              return HttpResponse.json(
                { status: 400, error: `Unknown recording mode '${body.mode}'` },
                { status: 400 },
              );
            }
            cam.continuous_recording = preset.continuous_recording;
            cam.motion_detector.trigger_event_recording = preset.motion_trigger;
            if (
              preset.motion_trigger &&
              cam.motion_detector.engine === "none"
            ) {
              cam.motion_detector.engine = "onvif";
            }
            cam.yolo.enabled = preset.yolo_enabled;
          }
          if (typeof body.continuous_recording === "boolean") {
            cam.continuous_recording = body.continuous_recording;
          }
          if (typeof body.lookback === "number") {
            cam.lookback = body.lookback;
          }
          if (typeof body.idle_timeout === "number") {
            cam.idle_timeout = body.idle_timeout;
          }
          if (typeof body.max_recording_time === "number") {
            cam.max_recording_time = body.max_recording_time;
          }
          if (typeof body.create_event_clip === "boolean") {
            cam.create_event_clip = body.create_event_clip;
          }
          if (typeof body.save_thumbnail === "boolean") {
            cam.save_thumbnail = body.save_thumbnail;
          }
          if (body.motion_detector) {
            Object.assign(cam.motion_detector, body.motion_detector);
          }
          if (body.yolo) {
            Object.assign(cam.yolo, body.yolo);
          }
          if (body.schedule) {
            Object.assign(cam.schedule, body.schedule);
          }
        }

        const inferred = inferMode(
          cam.continuous_recording,
          cam.motion_detector.engine,
          cam.motion_detector.trigger_event_recording,
          cam.yolo.enabled,
        );
        cam.mode = inferred.mode;
        cam.mode_label = inferred.mode_label;
        cam.effective_continuous_recording =
          cam.continuous_recording && settings.storage.continuous.enabled;

        return HttpResponse.json(
          {
            success: true,
            camera_identifier: cameraId,
            camera: cam,
            restart_required: false,
            storage_continuous_enabled: settings.storage.continuous.enabled,
            settings,
            errors: [],
          },
          { status: 200 },
        );
      },
    ),

    http.get(`${API_BASE_URL}/recording/directories`, ({ request }) => {
      const rawPath = new URL(request.url).searchParams.get("path") ?? "";
      const {
        settings,
        directoryTree,
        normalizeMockPath,
        getParentPath,
        joinMockPath,
      } = recordingState;

      const quickPaths = [
        {
          label: "Current Storage",
          path: settings.storage.recorder_path,
          browse_path: settings.storage.recorder_path,
          exists: true,
          writable: true,
        },
        {
          label: "Default Data Dir",
          path: "C:\\ProgramData\\TNS\\data",
          browse_path: "C:\\ProgramData\\TNS\\data",
          exists: true,
          writable: true,
        },
      ];

      const roots = [
        {
          name: "C:\\",
          path: "C:\\",
          total_gb: 256,
          used_gb: 128,
          free_gb: 128,
          percent: 50,
          writable: true,
        },
        {
          name: "D:\\",
          path: "D:\\",
          total_gb: 1000,
          used_gb: 250,
          free_gb: 750,
          percent: 25,
          writable: true,
        },
      ];

      if (!rawPath.trim()) {
        const rootPayload: BrowseDirectoriesResponse = {
          is_root: true,
          current_path: "",
          parent_path: null,
          writable: false,
          is_reserved: false,
          disk: null,
          directories: [],
          quick_paths: quickPaths,
          roots,
        };
        return HttpResponse.json(rootPayload, { status: 200 });
      }

      const normalized = normalizeMockPath(rawPath);
      const subNames = directoryTree[normalized];
      if (!subNames && /missing|nonexistent/i.test(normalized)) {
        return HttpResponse.json(
          { status: 404, error: `Directory does not exist: ${normalized}` },
          { status: 404 },
        );
      }

      const dirs = (subNames ?? []).map((name) => ({
        name,
        path: joinMockPath(normalized, name),
      }));

      const folderPayload: BrowseDirectoriesResponse = {
        is_root: false,
        current_path: normalized,
        parent_path: getParentPath(normalized),
        writable: true,
        is_reserved: false,
        disk: normalized.startsWith("C:")
          ? { total_gb: 256, used_gb: 128, free_gb: 128, percent: 50 }
          : { total_gb: 1000, used_gb: 250, free_gb: 750, percent: 25 },
        directories: dirs,
        quick_paths: quickPaths,
        roots,
      };
      return HttpResponse.json(folderPayload, { status: 200 });
    }),

    http.post(
      `${API_BASE_URL}/recording/directories/browse-native`,
      async ({ request }) => {
        const body = (await request
          .json()
          .catch(() => ({}))) as BrowseNativeDirectoryPayload;
        const selectedPath = body.initial_dir?.trim() || "D:\\Archives";
        return HttpResponse.json(
          {
            supported: true,
            cancelled: false,
            path: selectedPath,
            writable: true,
            disk: { total_gb: 1000, used_gb: 250, free_gb: 750, percent: 25 },
          },
          { status: 200 },
        );
      },
    ),

    http.post(
      `${API_BASE_URL}/recording/directories/open-native`,
      async ({ request }) => {
        const body = (await request
          .json()
          .catch(() => ({}))) as OpenNativeDirectoryPayload;
        const basePath = recordingState.settings.storage.recorder_path;
        const targetPath = body.path?.trim()
          ? body.path.trim()
          : body.camera_identifier
            ? recordingState.joinMockPath(basePath, body.camera_identifier)
            : basePath;
        return HttpResponse.json(
          {
            supported: true,
            opened: true,
            path: targetPath,
          },
          { status: 200 },
        );
      },
    ),

    http.post(
      `${API_BASE_URL}/recording/directories/create`,
      async ({ request }) => {
        const body = (await request.json()) as CreateDirectoryPayload;
        const parentRaw = body.parent_path?.trim() ?? "";
        const folderName = body.folder_name?.trim() ?? "";
        if (!parentRaw || !folderName) {
          return HttpResponse.json(
            {
              status: 400,
              error: "Parent directory path and folder name are required",
            },
            { status: 400 },
          );
        }
        if (folderName.includes("..") || /[<>:"/\\|?*]/.test(folderName)) {
          return HttpResponse.json(
            { status: 400, error: "Invalid folder name" },
            { status: 400 },
          );
        }

        const { directoryTree, normalizeMockPath, joinMockPath } =
          recordingState;
        const parentPath = normalizeMockPath(parentRaw);
        const targetPath = joinMockPath(parentPath, folderName);

        if (!directoryTree[parentPath]) {
          directoryTree[parentPath] = [];
        }
        if (!directoryTree[parentPath].includes(folderName)) {
          directoryTree[parentPath].push(folderName);
        }
        if (!directoryTree[targetPath]) {
          directoryTree[targetPath] = [];
        }

        return HttpResponse.json(
          {
            created: true,
            name: folderName,
            path: targetPath,
            writable: true,
            disk: targetPath.startsWith("C:")
              ? { total_gb: 256, used_gb: 128, free_gb: 128, percent: 50 }
              : { total_gb: 1000, used_gb: 250, free_gb: 750, percent: 25 },
          },
          { status: 201 },
        );
      },
    ),

    http.get(`${API_BASE_URL}/recording/playback`, () =>
      HttpResponse.json(
        {
          playback: recordingState.settings.playback,
          summary: recordingState.buildPlaybackSummary(),
        },
        { status: 200 },
      ),
    ),

    http.put(`${API_BASE_URL}/recording/playback`, async ({ request }) => {
      const body = (await request.json()) as Partial<PlaybackSettings>;
      if (
        body.default_tab &&
        body.default_tab !== "events" &&
        body.default_tab !== "timeline"
      ) {
        return HttpResponse.json(
          { status: 400, error: "default_tab must be 'events' or 'timeline'" },
          { status: 400 },
        );
      }
      if (
        body.default_playback_speed !== undefined &&
        ![0.5, 1, 2, 5, 10].includes(body.default_playback_speed)
      ) {
        return HttpResponse.json(
          {
            status: 400,
            error: "default_playback_speed must be one of [0.5, 1, 2, 5, 10]",
          },
          { status: 400 },
        );
      }

      Object.assign(recordingState.settings.playback, body);
      return HttpResponse.json(
        {
          success: true,
          playback: recordingState.settings.playback,
          summary: recordingState.buildPlaybackSummary(),
          restart_required: false,
        },
        { status: 200 },
      );
    }),

    http.get(`${API_BASE_URL}/system/recording_quality`, () =>
      HttpResponse.json({ judged: 0, poor: [], cause: null }, { status: 200 }),
    ),

    http.get(`${API_BASE_URL}/alerts`, () =>
      HttpResponse.json({ alerts: [] }, { status: 200 }),
    ),

    http.get(`${API_BASE_URL}/alerts/settings`, () =>
      HttpResponse.json(
        {
          offline_after_seconds: 60,
          channels: [],
          disk_action: "warn",
          disk_reserve_gb: null,
          available_channels: [],
        },
        { status: 200 },
      ),
    ),

    http.get(`${API_BASE_URL}/recording/slow_network`, () =>
      HttpResponse.json(
        { action: "warn", full_quality: [], without_sub_stream: [] },
        { status: 200 },
      ),
    ),

    http.get(`${API_BASE_URL}/system/health`, () =>
      HttpResponse.json(
        {
          status: "healthy",
          host: {
            cpu_percent: 12.0,
            cpu_count: 8,
            memory: {
              total_gb: 16.0,
              used_gb: 6.0,
              available_gb: 10.0,
              free_gb: 10.0,
              percent: 37.5,
            },
            uptime_seconds: 3600,
            process_uptime_seconds: 300,
          },
          storage: {
            path: "D:\\TNS-Recordings",
            drive: "D:",
            total_gb: 1000,
            used_gb: 250,
            free_gb: 750,
            percent: 25,
            status: "healthy",
          },
          services: {
            webserver: {
              name: "TNS Web Server",
              host: "127.0.0.1",
              port: 8888,
              status: "online",
              online: true,
              configured: true,
              latency_ms: 1.0,
            },
          },
          hardware: {
            hwaccel_backend: "d3d11va",
            global_hwaccel_fallback: false,
            global_hwaccel_fallback_reason: null,
            ai_accelerator: "cpu",
            cuda_available: false,
            openvino_available: false,
            active_frame_readers: 0,
          },
          cameras: [],
          camera_summary: {
            total: 0,
            online: 0,
            offline: 0,
            degraded: 0,
          },
          timestamp: 1733200000,
        },
        { status: 200 },
      ),
    ),
  ];
};
