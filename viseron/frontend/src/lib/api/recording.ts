import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

export type RecordingModeId =
  | "off"
  | "motion_only"
  | "continuous_only"
  | "continuous_motion"
  | "ai_yolo"
  | "continuous_ai"
  | "motion_ai_hybrid"
  | "custom";

export interface RecordingModeOption {
  id: RecordingModeId;
  label: string;
  description: string;
  continuous_recording: boolean;
  motion_trigger: boolean;
  yolo_enabled: boolean;
}

export type RecordingFormat = "copy" | "mp4" | "h265" | "h265_plus";

export interface RecordingFormatOption {
  id: RecordingFormat;
  label: string;
  description: string;
  codec: string | null;
}

export interface BrowseNativeDirectoryPayload {
  initial_dir?: string;
}

export interface BrowseNativeDirectoryResponse {
  supported: boolean;
  cancelled: boolean;
  path: string | null;
  writable?: boolean;
  disk?: DiskMetrics | null;
  error?: string;
}

export interface OpenNativeDirectoryPayload {
  camera_identifier?: string;
  path?: string;
}

export interface OpenNativeDirectoryResponse {
  supported: boolean;
  opened: boolean;
  path: string;
  error?: string;
}

export interface DiskMetrics {
  total_gb: number;
  used_gb: number;
  free_gb: number;
  percent: number;
}

export interface DirectoryEntry {
  name: string;
  path: string;
}

export interface QuickPathEntry {
  label: string;
  path: string;
  browse_path: string;
  exists: boolean;
  writable: boolean;
}

export interface RootLocationEntry extends DiskMetrics {
  name: string;
  path: string;
  writable: boolean;
}

export interface BrowseDirectoriesResponse {
  is_root: boolean;
  current_path: string;
  parent_path: string | null;
  writable: boolean;
  is_reserved: boolean;
  disk: DiskMetrics | null;
  directories: DirectoryEntry[];
  quick_paths: QuickPathEntry[];
  roots: RootLocationEntry[];
}

export interface CreateDirectoryPayload {
  parent_path: string;
  folder_name: string;
}

export interface CreateDirectoryResponse {
  created: boolean;
  name: string;
  path: string;
  writable: boolean;
  disk: DiskMetrics;
}

export interface StorageContinuousRetentionConfig {
  enabled: boolean;
  max_age_days: number;
  max_age_hours: number;
  max_size_gb: number;
}

export interface StorageEventsRetentionConfig {
  max_age_days: number;
  max_age_hours: number;
  max_size_gb: number;
}

export interface StorageSnapshotsRetentionConfig {
  max_age_days: number;
  max_size_gb: number;
}

export interface StorageRetentionConfig {
  recorder_path: string;
  snapshots_path: string;
  sync_snapshots_path: boolean;
  snapshots_same_as_recorder?: boolean;
  continuous: StorageContinuousRetentionConfig;
  events: StorageEventsRetentionConfig;
  snapshots: StorageSnapshotsRetentionConfig;
  tier_count: number;
  exists: boolean;
  writable: boolean;
  disk: DiskMetrics;
}

export type MotionDetectorEngine =
  "onvif" | "mog2" | "background_subtractor" | "none";

export interface MotionDetectorConfig {
  engine: MotionDetectorEngine;
  fps: number;
  area: number;
  trigger_event_recording: boolean;
  recorder_keepalive: boolean;
  max_recorder_keepalive: number;
  fallback_to_mog2?: boolean;
}

export type DetectionSource = "camera_first" | "camera_only" | "tns";

const TNS_MOTION_ENGINES: MotionDetectorEngine[] = [
  "mog2",
  "background_subtractor",
];

export function deriveDetectionSource(
  motion: Pick<MotionDetectorConfig, "engine" | "fallback_to_mog2">,
): DetectionSource | null {
  if (motion.engine === "onvif") {
    return motion.fallback_to_mog2 === false ? "camera_only" : "camera_first";
  }
  return TNS_MOTION_ENGINES.includes(motion.engine) ? "tns" : null;
}

export function applyDetectionSource(
  motion: MotionDetectorConfig,
  source: DetectionSource,
): MotionDetectorConfig {
  if (source === "tns") {
    return TNS_MOTION_ENGINES.includes(motion.engine)
      ? motion
      : { ...motion, engine: "mog2" };
  }
  return {
    ...motion,
    engine: "onvif",
    fallback_to_mog2: source === "camera_first",
  };
}

export interface YoloLabelConfig {
  label: string;
  confidence: number;
  trigger_event_recording: boolean;
  require_motion: boolean;
  store: boolean;
}

export interface YoloConfig {
  enabled: boolean;
  model_path: string;
  min_confidence: number;
  iou: number;
  device: string | null;
  inference_concurrency?: number;
  cpu_threads?: number | "auto";
  fps: number;
  /** What the AI looks at: the main stream (HD) or the sub stream. */
  stream?: "main" | "sub";
  scan_on_motion_only: boolean;
  labels: YoloLabelConfig[];
}

/** An AI model, and what this PC can do with it. */
export interface AiModel {
  id: string;
  title: string;
  summary: string;
  accuracy: string;
  speed: string;
  /** Its file is on this PC. */
  installed: boolean;
  /** Needs a licence that TNS does not have. */
  locked: boolean;
  suggested: boolean;
  /** Time for one picture, null if nobody knows it for this PC. */
  ms: number | null;
  /** Cameras at 5 pictures per second, which is enough to count people. */
  cameras_counting: number | null;
  cameras_smooth: number | null;
}

export interface AiModels {
  models: AiModel[];
  /** What the AI runs on. */
  chip: string;
  chip_untested: boolean;
  /** The numbers were measured here, and are not only estimates. */
  measured: boolean;
  measuring: boolean;
  in_use: string | null;
}

export type YoloWarmupState = "idle" | "warming_up" | "ready" | "failed";

export interface YoloActiveModelStatus {
  model_path: string;
  accelerator_tier: string;
  device: string;
  half_precision: boolean;
  status: YoloWarmupState;
  error?: string | null;
  holders: number;
  concurrency: number;
  ready_at?: number | null;
}

export interface YoloWarmupStatus {
  status: YoloWarmupState;
  model_path: string | null;
  device: string | null;
  accelerator_tier?: string | null;
  half_precision?: boolean;
  error?: string | null;
  started_at?: number | null;
  ready_at?: number | null;
  active_models?: YoloActiveModelStatus[];
}

export interface TriggerYoloWarmupPayload {
  model_path?: string | null;
  device?: string | null;
}

export interface TripwirePoint {
  x: number;
  y: number;
}

export type TripwireDirection = "both" | "in" | "out";

/** "segment" = only the drawn line counts; "extended" = carried to frame edges. */
export type TripwireLineMode = "segment" | "extended";

export const TRIPWIRE_JITTER_MIN = 1;
export const TRIPWIRE_JITTER_MAX = 100;
export const TRIPWIRE_JITTER_DEFAULT = 50;

export interface TrespassAnalyticsConfig {
  enabled: boolean;
  line: TripwirePoint[];
  label: string;
  direction: TripwireDirection;
  trigger_event_recording: boolean;
  line_mode?: TripwireLineMode;
  /** 1 (ignore hovering on the line) … 100 (catch brief/fast crossings). */
  jitter_sensitivity?: number;
}

export interface PeopleCounterAnalyticsConfig {
  enabled: boolean;
  trigger_event_recording: boolean;
}

export interface LprAnalyticsConfig {
  enabled: boolean;
  trigger_event_recording: boolean;
}

export interface AnalyticsConfig {
  trespass: TrespassAnalyticsConfig;
  people_counter: PeopleCounterAnalyticsConfig;
  lpr: LprAnalyticsConfig;
}

export const DEFAULT_ANALYTICS_CONFIG: AnalyticsConfig = {
  trespass: {
    enabled: false,
    line: [],
    label: "person",
    direction: "both",
    trigger_event_recording: true,
    line_mode: "segment",
    jitter_sensitivity: TRIPWIRE_JITTER_DEFAULT,
  },
  people_counter: {
    enabled: false,
    trigger_event_recording: true,
  },
  lpr: {
    enabled: false,
    trigger_event_recording: true,
  },
};

export interface ScheduleEntry {
  start: string;
  end: string;
}

export interface RecordingScheduleConfig {
  enabled: boolean;
  timezone: string | null;
  events: ScheduleEntry[];
  continuous: ScheduleEntry[];
}

export interface RecorderSettingsConfig {
  recording_format?: RecordingFormat;
  continuous_recording: boolean;
  lookback: number;
  idle_timeout: number;
  max_recording_time: number;
  create_event_clip: boolean;
  save_thumbnail: boolean;
}

export interface CameraRecordingConfig {
  identifier: string;
  name: string;
  mode: RecordingModeId;
  mode_label: string;
  recording_format?: RecordingFormat;
  continuous_recording: boolean;
  effective_continuous_recording: boolean;
  source_type?: "camera" | "nvr";
  /** What detects motion right now, "none" if nothing does. */
  motion_in_use?: string;
  lookback: number;
  idle_timeout: number;
  max_recording_time: number;
  create_event_clip: boolean;
  save_thumbnail: boolean;
  nvr_enabled: boolean;
  detection_source?: DetectionSource | null;
  detection_source_available?: boolean;
  effective_detection_source?: DetectionSource | null;
  motion_detector: MotionDetectorConfig;
  yolo: YoloConfig;
  analytics?: AnalyticsConfig;
  schedule: RecordingScheduleConfig;
}

export type PlaybackTab = "events" | "timeline";
export type PlaybackSpeed = 0.5 | 1 | 2 | 5 | 10;

export interface PlaybackSettings {
  default_tab: PlaybackTab;
  default_playback_speed: PlaybackSpeed;
  lookback_adjust: boolean;
  group_cameras: boolean;
  show_mode_banner: boolean;
  max_analytics_snapshots?: number;
}

export interface PlaybackCameraModeSummary {
  name: string;
  mode: RecordingModeId;
  mode_label: string;
  continuous_recording: boolean;
}

export interface PlaybackSummary {
  mode: RecordingModeId;
  mode_label: string;
  continuous_enabled: boolean;
  events_enabled: boolean;
  events_retention_days: number;
  events_retention_label: string;
  continuous_retention_days: number;
  continuous_retention_label: string;
  camera_count: number;
  camera_modes: Record<string, PlaybackCameraModeSummary>;
}

export interface RecordingPlaybackResponse {
  playback: PlaybackSettings;
  summary: PlaybackSummary;
}

export interface UpdatePlaybackSettingsResponse extends RecordingPlaybackResponse {
  success: boolean;
  restart_required: boolean;
}

export type ComputeBadge =
  "on" | "starting" | "failed" | "missing_deps" | "off_needs_config" | "remote";

export interface ComputeDeviceOption {
  value: string;
  label: string;
}

export interface ComputeComponentPrefs {
  device?: string;
  model?: string;
  hwaccel?: string;
  dnn_backend?: string;
  dnn_target?: string;
  [key: string]: string | undefined;
}

export interface ComputePrefs {
  global_ai_device: string;
  ffmpeg_hwaccel: string;
  components: Record<string, ComputeComponentPrefs>;
}

export interface ComputeInventoryRow {
  name: string;
  title: string;
  remote: boolean;
  badge: ComputeBadge;
  features: string[];
  domains: string[];
  runtime: string | null;
  warning: string | null;
  configured: boolean;
  state?: string | null;
  raw_state?: string | null;
  device_key: string | null;
  extra_keys: string[];
  current_device: string | null;
  prefs: ComputeComponentPrefs;
  options: ComputeDeviceOption[];
  configure_path: string;
}

export interface ComputeSummary {
  on: number;
  starting: number;
  failed: number;
  missing_deps: number;
  off_needs_config: number;
  remote: number;
  needs_attention: number;
}

export interface ComputeHardwareInfo {
  cuda_available: boolean;
  openvino_available?: boolean;
  ai_accelerator?: string;
  hwaccel_backend?: string;
  ffmpeg_hwaccel_candidates?: string[];
  cuda_device_name?: string | null;
  cuda_device_count?: number | null;
}

export interface ComputeInventory {
  prefs: ComputePrefs;
  rows: ComputeInventoryRow[];
  summary: ComputeSummary;
  recommended?: ComputePrefs;
  hardware?: ComputeHardwareInfo;
  catalog?: Array<{
    name: string;
    title: string;
    remote: boolean;
    domains: string[];
    device_key: string | null;
    extra_keys: string[];
  }>;
}

export interface RecordingSettingsResponse {
  modes: RecordingModeOption[];
  mode: RecordingModeId;
  mode_label: string;
  recording_format?: RecordingFormat;
  recording_formats?: RecordingFormatOption[];
  storage: StorageRetentionConfig;
  recorder: RecorderSettingsConfig;
  motion_detector: MotionDetectorConfig;
  detection_source?: DetectionSource | null;
  detection_sources?: DetectionSource[];
  default_detection_source?: DetectionSource;
  detection_source_available?: boolean;
  yolo: YoloConfig;
  analytics?: AnalyticsConfig;
  schedule: RecordingScheduleConfig;
  playback: PlaybackSettings;
  cameras: Record<string, CameraRecordingConfig>;
  compute?: ComputeInventory;
  yolo_status?: YoloWarmupStatus;
}

export type SlowNetworkAction = "warn" | "sub_stream";

export interface SlowNetworkSettings {
  action: SlowNetworkAction;
  /** Cameras that keep recording their main stream whatever happens. */
  full_quality: string[];
}

export interface SlowNetworkResponse extends SlowNetworkSettings {
  /** Cameras that have nothing else to record than their main stream. */
  without_sub_stream: string[];
}

export interface UpdateStoragePayload {
  recorder_path?: string;
  snapshots_path?: string;
  sync_snapshots_path?: boolean;
  snapshots_same_as_recorder?: boolean;
  continuous?: Partial<StorageContinuousRetentionConfig>;
  events?: Partial<StorageEventsRetentionConfig>;
  snapshots?: Partial<StorageSnapshotsRetentionConfig>;
}

export interface CommonRecordingProfilePayload {
  mode?: RecordingModeId | null;
  mode_label?: string | null;
  recording_format?: RecordingFormat | null;
  recorder?: Partial<RecorderSettingsConfig>;
  continuous_recording?: boolean | null;
  lookback?: number | null;
  idle_timeout?: number | null;
  max_recording_time?: number | null;
  create_event_clip?: boolean | null;
  save_thumbnail?: boolean | null;
  motion_detector?: Partial<MotionDetectorConfig>;
  yolo?: Partial<YoloConfig>;
  analytics?: Partial<AnalyticsConfig>;
  schedule?: Partial<RecordingScheduleConfig>;
}

export interface UpdateComputePayload {
  apply_recommended?: boolean;
  prefs?: Partial<ComputePrefs>;
  global_ai_device?: string;
  ffmpeg_hwaccel?: string;
  components?: Record<string, ComputeComponentPrefs>;
}

export interface UpdateRecordingSettingsPayload extends CommonRecordingProfilePayload {
  apply_to_all_cameras?: boolean;
  storage?: UpdateStoragePayload;
  recorder_path?: string;
  snapshots_path?: string;
  sync_snapshots_path?: boolean;
  snapshots_same_as_recorder?: boolean;
  playback?: Partial<PlaybackSettings>;
  compute?: UpdateComputePayload;
}

export interface UpdateRecordingSettingsResponse {
  success: boolean;
  restart_required: boolean;
  storage_changed: boolean;
  settings: RecordingSettingsResponse;
  errors: Array<Record<string, unknown>>;
  error?: string;
}

export interface UpdateCameraRecordingPayload extends CommonRecordingProfilePayload {
  reset_to_defaults?: boolean;
}

export interface UpdateCameraRecordingResponse {
  success: boolean;
  camera_identifier: string;
  camera: CameraRecordingConfig;
  restart_required: boolean;
  storage_continuous_enabled: boolean;
  settings: RecordingSettingsResponse;
  errors: Array<Record<string, unknown>>;
  error?: string;
}

function getApiErrorMessage(
  error: types.APIErrorResponse,
  fallbackPrefix: string,
): string {
  const apiError = error.response?.data?.error;
  return apiError
    ? `${fallbackPrefix}: ${apiError}`
    : `${fallbackPrefix}: ${error.message}`;
}

export const useRecordingSettings = (enabled = true) =>
  useQuery<RecordingSettingsResponse, types.APIErrorResponse>({
    queryKey: ["recording", "settings"],
    queryFn: async () => {
      const response = await viseronAPI.get<RecordingSettingsResponse>(
        "/recording/settings",
      );
      return response.data;
    },
    enabled,
  });

/** What an estimate of the space for more 24/7 recordings needs. */
export interface RecordingSpace {
  path: string;
  usable_bytes: number;
  /** Cameras that record 24/7, null for one that was not measured yet. */
  bytes_per_day: Record<string, number | null>;
  typical_bytes_per_day: number | null;
  keep_days: number;
  size_limit_bytes: number | null;
  deletes_oldest: boolean;
}

export const useRecordingSpace = () =>
  useQuery<RecordingSpace, types.APIErrorResponse>({
    queryKey: ["recording", "space"],
    queryFn: async () => {
      const response = await viseronAPI.get<RecordingSpace>("/recording/space");
      return response.data;
    },
  });

export const useRecordingPlayback = (enabled = true) =>
  useQuery<RecordingPlaybackResponse, types.APIErrorResponse>({
    queryKey: ["recording", "playback"],
    queryFn: async () => {
      const response = await viseronAPI.get<RecordingPlaybackResponse>(
        "/recording/playback",
      );
      return response.data;
    },
    enabled,
  });

export const useYoloWarmupStatus = (enabled = true) =>
  useQuery<YoloWarmupStatus, types.APIErrorResponse>({
    queryKey: ["recording", "yolo", "status"],
    queryFn: async () => {
      const response = await viseronAPI.get<YoloWarmupStatus>(
        "/recording/yolo/status",
      );
      return response.data;
    },
    enabled,
    refetchInterval: (query) =>
      query.state.data?.status === "warming_up" ? 1000 : false,
  });

const AI_MODELS_KEY = ["recording", "ai", "models"];

export const useAiModels = () =>
  useQuery<AiModels, types.APIErrorResponse>({
    queryKey: AI_MODELS_KEY,
    queryFn: async () =>
      (await viseronAPI.get<AiModels>("/recording/ai/models")).data,
    refetchInterval: (query) => (query.state.data?.measuring ? 3000 : false),
  });

export const useMeasureAiModels = () => {
  const client = useQueryClient();
  return useMutation<AiModels, types.APIErrorResponse, void>({
    mutationFn: async () =>
      (await viseronAPI.post<AiModels>("/recording/ai/measure", {})).data,
    onSuccess: (data) => client.setQueryData(AI_MODELS_KEY, data),
  });
};

export const useTriggerYoloWarmup = () =>
  useMutation<
    YoloWarmupStatus,
    types.APIErrorResponse,
    TriggerYoloWarmupPayload | undefined
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.post<YoloWarmupStatus>(
        "/recording/yolo/warmup",
        body ?? {},
      );
      return response.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(["recording", "yolo", "status"], data);
    },
  });

export const useBrowseDirectories = (path: string, enabled = true) =>
  useQuery<BrowseDirectoriesResponse, types.APIErrorResponse>({
    queryKey: ["recording", "directories", path],
    queryFn: async () => {
      const response = await viseronAPI.get<BrowseDirectoriesResponse>(
        "/recording/directories",
        {
          params: path ? { path } : undefined,
        },
      );
      return response.data;
    },
    enabled,
  });

export const useBrowseNativeDirectory = () => {
  const toast = useToast();
  return useMutation<
    BrowseNativeDirectoryResponse,
    types.APIErrorResponse,
    BrowseNativeDirectoryPayload | undefined
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.post<BrowseNativeDirectoryResponse>(
        "/recording/directories/browse-native",
        body ?? {},
      );
      return response.data;
    },
    onError: (error) => {
      toast.error(
        getApiErrorMessage(error, "Failed to open native folder browser"),
      );
    },
  });
};

export const useOpenNativeDirectory = () => {
  const toast = useToast();
  return useMutation<
    OpenNativeDirectoryResponse,
    types.APIErrorResponse,
    OpenNativeDirectoryPayload | undefined
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.post<OpenNativeDirectoryResponse>(
        "/recording/directories/open-native",
        body ?? {},
      );
      return response.data;
    },
    onSuccess: (data) => {
      if (!data.opened) {
        toast.warning(
          data.error ||
            `Could not open File Explorer for ${data.path || "recordings folder"}`,
        );
      }
    },
    onError: (error) => {
      toast.error(
        getApiErrorMessage(
          error,
          "Failed to open recordings folder in File Explorer",
        ),
      );
    },
  });
};

export const useCreateDirectory = () => {
  const toast = useToast();
  return useMutation<
    CreateDirectoryResponse,
    types.APIErrorResponse,
    CreateDirectoryPayload
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.post<CreateDirectoryResponse>(
        "/recording/directories/create",
        body,
      );
      return response.data;
    },
    onSuccess: async (data) => {
      toast.success(`Created folder "${data.name}"`);
      await queryClient.invalidateQueries({
        queryKey: ["recording", "directories"],
      });
    },
    onError: (error) => {
      toast.error(getApiErrorMessage(error, "Failed to create folder"));
    },
  });
};

export const useUpdateRecordingSettings = () => {
  const toast = useToast();
  return useMutation<
    UpdateRecordingSettingsResponse,
    types.APIErrorResponse,
    UpdateRecordingSettingsPayload
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<UpdateRecordingSettingsResponse>(
        "/recording/settings",
        body,
      );
      return response.data;
    },
    onSuccess: async (data) => {
      toast.success(
        data.restart_required
          ? "Recording settings saved. Restart TNS to apply storage directory changes."
          : "Recording settings saved",
      );
      // Not awaited: saving must not wait for the list of models
      queryClient.invalidateQueries({ queryKey: AI_MODELS_KEY });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["recording", "settings"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "playback"] }),
        queryClient.invalidateQueries({
          queryKey: ["recording", "yolo", "status"],
        }),
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["config"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        getApiErrorMessage(error, "Failed to update recording settings"),
      );
    },
  });
};

export const useUpdateCameraRecording = (cameraIdentifier: string) => {
  const toast = useToast();
  return useMutation<
    UpdateCameraRecordingResponse,
    types.APIErrorResponse,
    UpdateCameraRecordingPayload
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<UpdateCameraRecordingResponse>(
        `/recording/cameras/${cameraIdentifier}`,
        body,
      );
      return response.data;
    },
    onSuccess: async (data) => {
      toast.success(
        data.restart_required
          ? `Saved recording settings for ${data.camera.name}. Restart required to apply all changes.`
          : `Saved recording settings for ${data.camera.name}`,
      );
      // Not awaited: saving must not wait for the list of models
      queryClient.invalidateQueries({ queryKey: AI_MODELS_KEY });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["recording", "settings"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "playback"] }),
        queryClient.invalidateQueries({
          queryKey: ["recording", "yolo", "status"],
        }),
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        getApiErrorMessage(
          error,
          `Failed to update recording settings for ${cameraIdentifier}`,
        ),
      );
    },
  });
};

const slowNetworkQueryKey = ["recording", "slow_network"];

export const useSlowNetworkSettings = () =>
  useQuery<SlowNetworkResponse, types.APIErrorResponse>({
    queryKey: slowNetworkQueryKey,
    queryFn: async () => {
      const response = await viseronAPI.get<SlowNetworkResponse>(
        "/recording/slow_network",
      );
      return response.data;
    },
  });

export const useUpdateSlowNetworkSettings = () => {
  const toast = useToast();
  return useMutation<
    SlowNetworkResponse,
    types.APIErrorResponse,
    Partial<SlowNetworkSettings>
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<SlowNetworkResponse>(
        "/recording/slow_network",
        body,
      );
      return response.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(slowNetworkQueryKey, data);
      toast.success("Slow network setting saved");
    },
    onError: (error) => {
      toast.error(
        getApiErrorMessage(error, "Failed to save the slow network setting"),
      );
    },
  });
};

export const useUpdatePlaybackSettings = () => {
  const toast = useToast();
  return useMutation<
    UpdatePlaybackSettingsResponse,
    types.APIErrorResponse,
    Partial<PlaybackSettings>
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<UpdatePlaybackSettingsResponse>(
        "/recording/playback",
        body,
      );
      return response.data;
    },
    onSuccess: async () => {
      toast.success("Playback preferences saved");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["recording", "playback"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "settings"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        getApiErrorMessage(error, "Failed to update playback preferences"),
      );
    },
  });
};
