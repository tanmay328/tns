import { AxiosError } from "axios";
import { Dayjs } from "dayjs";

import type { Permission, PermissionOverrides } from "lib/permissions";

export type SystemInformation = {
  version: string;
  git_commit: string;
  safe_mode: boolean;
};

type WebSocketAuthOkResponse = {
  type: "auth_ok";
  message: string;
  system_information: SystemInformation;
};

type WebSocketAuthRequiredResponse = {
  type: "auth_required";
  message: string;
};

type WebSocketAuthNotRequiredResponse = {
  type: "auth_not_required";
  message: string;
  system_information: SystemInformation;
};

type WebSocketAuthInvalidResponse = {
  type: "auth_failed";
  message: string;
};

export type WebSocketAuthResponse =
  | WebSocketAuthOkResponse
  | WebSocketAuthRequiredResponse
  | WebSocketAuthNotRequiredResponse
  | WebSocketAuthInvalidResponse;

type WebSocketPongResponse = {
  command_id: number;
  type: "pong";
};

export type WebSocketSubscriptionResultResponse = {
  command_id: number;
  type: "subscription_result";
  success: true;
  result:
    | Event
    | HlsAvailableTimespans
    | DownloadFileResponse
    | TimelapseRenderStatus;
};

export type WebSocketSubscriptionErrorResponse = {
  command_id: number;
  type: "subscription_result";
  success: false;
  error: {
    code: string;
    message: string;
  };
};

export type WebSocketSubscriptionCancelResponse = {
  command_id: number;
  type: "cancel_subscription";
};

export type WebSocketResultResponse = {
  command_id: number;
  type: "result";
  success: true;
  result: any;
};

export type WebSocketResultErrorResponse = {
  command_id: number;
  type: "result";
  success: false;
  error: {
    code: string;
    message: string;
  };
};

export type WebSocketResponse =
  | WebSocketPongResponse
  | WebSocketSubscriptionResultResponse
  | WebSocketSubscriptionErrorResponse
  | WebSocketSubscriptionCancelResponse
  | WebSocketResultResponse
  | WebSocketResultErrorResponse;

export type APISuccessResponse = {
  success: true;
};

export type APIErrorResponse = AxiosError<{
  status: number;
  error: string;
}>;

export type AuthEnabledResponse = {
  enabled: boolean;
  onboarding_complete: boolean;
  setup_code_required?: boolean;
};

export type AuthTokenResponse = {
  header: string;
  payload: string;
  expiration: number;
  expires_at: string;
  expires_at_timestamp: number;
  session_expires_at: string;
  session_expires_at_timestamp: number;
};

export type StoredTokens = {
  header: string;
  payload: string;
  expiration: number;
  expires_at: Dayjs;
  expires_at_timestamp: number;
  session_expires_at: Dayjs;
  session_expires_at_timestamp: number;
};

export type UserPreferences = {
  timezone?: string | null;
  date_format?: string | null;
  time_format?: "12h" | "24h" | null;
};

export type AuthUserResponse = {
  id: string;
  name: string;
  username: string;
  role: "admin" | "read" | "write";
  assigned_cameras: string[] | null;
  preferences: UserPreferences | null;
  permissions?: Permission[];
  permission_overrides?: PermissionOverrides | null;
};

export type AuthUsersResponse = {
  users: AuthUserResponse[];
};

export type AccessRequest = {
  id: string;
  name: string;
  username: string;
  role: "write" | "read";
  email: string;
  phone: string;
  status: "pending" | "approved" | "rejected";
  created_at: number;
};

export type AccessRequestsResponse = {
  requests: AccessRequest[];
};

export type AuthLoginResponse = AuthTokenResponse;
export type OnboardingResponse = AuthTokenResponse;

export type AccessToken = {
  id: string;
  name: string;
  created_at: number;
  expires_at: number | null;
  last_used_at: number | null;
  last_used_by: string | null;
};

export type AccessTokensResponse = {
  access_tokens: AccessToken[];
};

export type AccessTokenCreateResponse = AccessToken & { token: string };

export interface Recording {
  id: number;
  camera_identifier: string;
  start_time: string;
  start_timestamp: number;
  end_time: string;
  end_timestamp: number;
  trigger_type: string;
  initial_trigger_type?: string | null;
  trigger_direction?: "in" | "out" | "both" | null;
  trigger_id: number | null;
  thumbnail_path: string;
  /** False while the picture is still being recorded. */
  thumbnail_ready?: boolean;
  hls_url: string;
  /** Direct MP4 event clip when available — preferred over HLS segments. */
  video_url?: string | null;
}

export interface RecordingsAll {
  [identifier: string]: {
    [date: string]: {
      [id: string]: Recording;
    };
  };
}

export interface RecordingsCamera {
  [date: string]: {
    [id: string]: Recording;
  };
}

/** The picture of a download: as recorded, or converted to H.264. */
export type DownloadFormatId = "copy" | "mp4";

export type DownloadContainerId = "mp4" | "mkv" | "ts" | "avi" | "tnsv";

export interface ContinuousRecordingBlock {
  id: string;
  camera_identifier: string;
  date: string;
  hour: number;
  start_time: string;
  end_time: string;
  start_timestamp: number;
  end_timestamp: number;
  duration_seconds: number;
  segment_count: number;
  size_bytes: number;
  hls_url: string;
  thumbnail_path: string;
  consolidated?: boolean;
  in_progress?: boolean;
  /** At least a part shows the sub stream, because the network was too slow. */
  has_sub_stream?: boolean;
  video_url?: string | null;
}

/** What a period was recorded in, one part for each file of an original download. */
export interface RecordedFormats {
  parts: Array<{ codec: string | null; sub_stream: boolean }>;
  /** File types that can not hold the original. */
  not_original: DownloadContainerId[];
}

export type ContinuousRecordingsByDate = Record<
  string,
  ContinuousRecordingBlock[]
>;

export type ContinuousRecordingsAll = Record<
  string,
  ContinuousRecordingsByDate
>;

export interface DeleteContinuousRecordingResponse {
  deleted_segments: number;
  deleted_files_on_disk: number;
  locked_cameras?: string[];
}

export interface DeleteAllRecordingsResponse {
  deleted_recordings: number;
  deleted_segments: number;
  deleted_files_on_disk: number;
  deleted_snapshots?: number;
  deleted_motion?: number;
  deleted_objects?: number;
  deleted_post_processor_results?: number;
  wiped_leftover_files?: number;
  /** Cameras of which something stays, because it is locked. */
  locked_cameras?: string[];
}

export type CameraSourceType = "camera" | "nvr";

export interface Camera {
  identifier: string;
  name: string;
  source_type?: CameraSourceType;
  width: number;
  height: number;
  access_token: string;
  mainstream: {
    width: number;
    height: number;
  };
  still_image: {
    refresh_interval: number;
    available: boolean;
    width: number;
    height: number;
  };
  failed: false;
  is_on: boolean;
  connected: boolean;
  connected_since?: number | null;
  view_first_idle?: boolean;
  live_stream_available: boolean;
  live_substream_available?: boolean;
  is_recording: boolean;
  is_manual_recording: boolean;
  ptz_support?: string | null;
  timelapse: boolean;
  notifications_configured: boolean;
  notifications_paused: boolean;
  notifications_paused_until: string | null;
}

export type NotificationsPauseVariables =
  { action: "pause"; duration?: number; until?: string } | { action: "resume" };

export interface Cameras {
  [identifier: string]: Camera;
}

export interface FailedCamera {
  identifier: string;
  name: string;
  source_type?: CameraSourceType;
  width: number;
  height: number;
  mainstream: {
    width: number;
    height: number;
  };
  live_stream_available: boolean;
  live_substream_available?: boolean;
  error: string;
  retrying: boolean;
  failed: true;
}

export interface FailedCameras {
  [identifier: string]: FailedCamera;
}

export interface CamerasOrFailedCameras {
  [identifier: string]: Camera | FailedCamera;
}

export interface OrphanedCamera {
  camera_identifier: string;
  file_count: number;
  size_bytes: number;
  database_rows: number;
  directories: string[];
}

export interface OrphanedCameras {
  cameras: OrphanedCamera[];
}

export interface DetectedObject {
  label: string;
  confidence: number;
  rel_width: number;
  rel_height: number;
  rel_x1: number;
  rel_y1: number;
  rel_x2: number;
  rel_y2: number;
}

export type EventBase = {
  timestamp: number;
};

export type Event = EventBase & {
  name: string;
  data: { [key: string]: any };
};

export type EventCameraRegistered = Event & {
  name: "camera_registered";
  data: Camera;
};

export type EventRecorder = Event & {
  data: {
    camera: Camera;
    recording: Recording & {
      start_time: string;
      start_timestamp: number;
      end_time: string;
      end_timestamp: number;
      objects: [DetectedObject];
    };
  };
};

export type EventRecorderStart = EventRecorder & {
  name: "recorder_start";
};
export type EventRecorderStop = EventRecorder & {
  name: "recorder_stop";
};
export interface EntityAttributes {
  name: string;
  domain: string;
  [key: string]: any;
}

type CameraBaseEvent = {
  camera_identifier: string;
  id: number;
  created_at: string;
  created_at_timestamp: number;
  lookback: number;
};

type CameraBaseTimedEvent = CameraBaseEvent & {
  start_time: string;
  start_timestamp: number;
  end_time: string | null;
  end_timestamp: number | null;
  duration: number | null;
};
export type CameraMotionEvent = CameraBaseTimedEvent & {
  type: "motion";
  snapshot_path: string;
};
export type CameraRecordingEvent = CameraBaseTimedEvent & {
  type: "recording";
  trigger_type: "motion" | "object" | null;
  hls_url: string;
  thumbnail_path: string;
};
export type CameraTimedEvents = CameraMotionEvent | CameraRecordingEvent;

type CameraBaseSnapshotEvent = CameraBaseEvent & {
  time: string;
  timestamp: number;
  snapshot_path: string;
};
export type CameraObjectEvent = CameraBaseSnapshotEvent & {
  type: "object";
  time: string;
  timestamp: number;
  label: string;
  confidence: number;
};
export type CameraFaceRecognitionEvent = CameraBaseSnapshotEvent & {
  type: "face_recognition";
  data: {
    name: string;
    confidence: number;
    [key: string]: any;
  };
};
export type CameraImageClassificationEvent = CameraBaseSnapshotEvent & {
  type: "image_classification";
  data: {
    camera_identifier: string;
    label: string;
    confidence: number;
  };
};
export type CameraLicensePlateRecognitionEvent = CameraBaseSnapshotEvent & {
  type: "license_plate_recognition";
  data: {
    camera_identifier: string;
    known: boolean;
    plate: string;
    confidence: number;
  };
};

export type CameraEvent =
  | CameraMotionEvent
  | CameraObjectEvent
  | CameraRecordingEvent
  | CameraFaceRecognitionEvent
  | CameraImageClassificationEvent
  | CameraLicensePlateRecognitionEvent;

export type CameraEvents = {
  events: CameraEvent[];
};

export type CameraSnapshotEvent =
  | CameraObjectEvent
  | CameraFaceRecognitionEvent
  | CameraImageClassificationEvent
  | CameraLicensePlateRecognitionEvent;
export type CameraSnapshotEvents = Array<CameraSnapshotEvent>;

export type CameraObjectEvents = Array<CameraObjectEvent>;

export type EventsAmount = {
  events_amount: {
    [date: string]: {
      motion?: number;
      object?: number;
      recording?: number;
      face_recognition?: number;
      image_classification?: number;
      license_plate_recognition?: number;
    };
  };
};

export type EventsDatesOfInterest = {
  dates_of_interest: {
    [date: string]: {
      events: number;
      timespan_available: boolean;
    };
  };
};

export interface Entity {
  entity_id: string;
  state: string;
  attributes: EntityAttributes;
}

export interface Entities {
  [index: string]: Entity;
}

export interface State {
  entity_id: string;
  state: string;
  attributes: EntityAttributes;
  timestamp: number;
}

export type StateChangedEvent = EventBase & {
  name: "state_changed";
  data: {
    entity_id: string;
    current_state: State;
    previous_state: State;
  };
};

export type HlsAvailableTimespan = {
  start: number;
  end: number;
  duration: number;
};

export type HlsAvailableTimespans = {
  timespans: HlsAvailableTimespan[];
};

export type DownloadFileResponse = {
  filename: string;
  token: string;
};

export type TimelapseFrame = {
  file_key: number;
  timestamp: number;
  path: string;
};

export type TimelapseStream = {
  fps: number;
  segment_frames: number;
  width: number;
  height: number;
};

export type TimelapseFramesResponse = {
  camera_identifier: string;
  start: number;
  end: number;
  // Seconds between returned frames when downsampled, null if not downsampled
  step: number | null;
  total: number;
  frames: TimelapseFrame[];
  // null when none of the newest frames could be read
  stream: TimelapseStream | null;
};

export type TimelapseCameraSummary = {
  camera_identifier: string;
  count: number;
  first_timestamp: number | null;
  last_timestamp: number | null;
  latest_frame: TimelapseFrame | null;
};

export type TimelapseSummaryResponse = {
  cameras: {
    [identifier: string]: TimelapseCameraSummary;
  };
};

export type TimelapseDatesOfInterest = {
  dates_of_interest: {
    [date: string]: {
      frames: number;
    };
  };
};

export type TimelapseRenderStatus =
  | { status: "queued" }
  | {
      status: "rendering";
      frame: number;
      total_frames: number;
      progress: number;
    }
  | { status: "encoding" }
  | ({ status: "done" } & DownloadFileResponse);

export type SystemDispatchedEvents = {
  events: string[];
};

export type SetupError = {
  source: string;
  message: string;
  timestamp?: number;
  component_name?: string;
  domain?: string;
  identifier?: string;
};

export type DomainStatus = {
  component: string;
  domain: string;
  identifier: string;
  require_domains: { domain: string; identifier: string }[];
  optional_domains: { domain: string; identifier: string }[];
  state: string;
  error: string | null;
};

export type ComponentStatus = {
  name: string;
  state: string;
  errors: SetupError[];
  validation_error: string | null;
  domains: DomainStatus[];
};

export type SetupStatusResponse = {
  components: ComponentStatus[];
};

export type ComponentSetupStatusEvent = Event & {
  data: {
    component: string;
    state: string;
    error: string | null;
    validation_error: string | null;
  };
};

export type DomainSetupStatusEvent = Event & {
  data: {
    component: string;
    domain: string;
    identifier: string;
    state: string;
    error: string | null;
  };
};

export type ComponentStateValue =
  "loaded" | "failed" | "missing_dependency" | "disabled";

export type ComponentDependencies = {
  satisfied: boolean;
  missing_packages: string[];
  missing_binaries: string[];
  platform_supported: boolean;
  notes: string[];
};

export type ComponentInfo = {
  name: string;
  title: string;
  description: string;
  tags: string[];
  category: string | null;
  domains: string[];
  internal: boolean;
  configured: boolean;
  state: ComponentStateValue;
  raw_state: string | null;
  errors: SetupError[];
  validation_error: string | null;
  domain_entries: DomainStatus[];
  dependencies: ComponentDependencies;
  yaml_template: string;
};

export type ComponentsListResponse = {
  components: ComponentInfo[];
};

export type ComponentSchemaNode = {
  name?: string | ComponentSchemaNode;
  type?: string;
  description?: string | null;
  default?: unknown;
  required?: boolean;
  optional?: boolean;
  deprecated?: boolean;
  format?: string;
  valueMin?: number;
  valueMax?: number;
  lengthMin?: number;
  lengthMax?: number;
  value?: ComponentSchemaNode[] | string | number | boolean | null;
  values?: ComponentSchemaNode[];
  options?: ComponentSchemaNode[];
};

export type ComponentDetail = ComponentInfo & {
  schema: ComponentSchemaNode[] | null;
  config: Record<string, any>;
  yaml_snippet: string;
};

export type UpdateComponentPayload = {
  config?: Record<string, any> | null;
  yaml?: string;
  enabled?: boolean;
  reload?: boolean;
};

export type UpdateComponentResponse = {
  success: boolean;
  component?: string;
  enabled?: boolean;
  restart_required: boolean;
  errors: SetupError[];
  error?: string;
  status?: number;
};
