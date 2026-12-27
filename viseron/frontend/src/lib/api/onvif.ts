import {
  UseMutationOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { AxiosError } from "axios";

import { useToast } from "hooks/UseToast";
import { viseronAPI } from "lib/api/client";
import { namedCameras } from "lib/helpers/cameraNames";
import type * as types from "lib/types";

export interface OnvifDiscoveredDevice {
  host: string;
  port: number;
  use_https: boolean;
  hostname: string | null;
  name: string | null;
  hardware: string | null;
  location?: string | null;
  xaddrs: string[];
  scopes: string[];
  types: string[];
  services?: string[];
  onvif_uuid?: string | null;
  /** False for a host that only has an open RTSP port. */
  onvif_available?: boolean;
}

export interface OnvifDiscoverRequest {
  timeout?: number;
  search?: string;
  interface?: string;
  subnets?: string[];
  hint_hosts?: string[];
  include_rtsp_hosts?: boolean;
}

export interface OnvifDiscoverResponse {
  devices: OnvifDiscoveredDevice[];
  count: number;
}

export interface OnvifProfileInfo {
  token: string;
  name: string;
  video_source_token: string | null;
  encoding: string | null;
  width: number | null;
  height: number | null;
  fps: number | null;
  bitrate: number | null;
  has_ptz: boolean;
  rtsp_url: string;
  rtsp_path: string;
  rtsp_port?: number | null;
}

export interface OnvifChannelProfiles {
  video_source_token: string | null;
  channel_index: number;
  channel_name?: string | null;
  main_profile: string | null;
  substream_profile: string | null;
  main_path: string;
  substream_path: string;
  rtsp_port?: number | null;
  profiles: OnvifProfileInfo[];
}

export interface OnvifProfilesRequest {
  host: string;
  port?: "auto" | number | string;
  username?: string;
  password?: string;
  use_https?: boolean;
  timeout?: number;
}

export interface OnvifDeviceInfo {
  manufacturer?: string | null;
  model?: string | null;
  firmware_version?: string | null;
  serial_number?: string | null;
  hardware_id?: string | null;
}

export interface OnvifProfilesResponse {
  host: string;
  resolved_port: number;
  use_https: boolean;
  device_info: OnvifDeviceInfo;
  mac?: string | null;
  channel_count?: number;
  is_recorder?: boolean;
  ptz_supported: boolean;
  profiles: OnvifProfileInfo[];
  channels: OnvifChannelProfiles[];
  recommended_main_profile?: string | null;
  recommended_substream_profile?: string | null;
  recommended_main_path: string;
  recommended_substream_path: string;
  recommended_rtsp_port?: number | null;
}

export interface OnvifEnableAllRequest {
  probe_ports?: boolean;
}

export interface OnvifEnableAllFailedItem {
  camera_id?: string;
  error?: string;
  identifier?: string;
  reason?: string;
}

export interface OnvifEnableAllResponse {
  added: string[];
  skipped: string[];
  failed: OnvifEnableAllFailedItem[];
  total_configured: number;
  reloaded: boolean;
}

export interface OnvifConfiguredDevice {
  host: string;
  port: number | null;
  use_https: boolean;
  camera_count: number;
  camera_ids: string[];
  camera_names: string[];
  has_credentials: boolean;
  has_onvif_config: boolean;
  /** Detected topology: a host serving several channels is an NVR/DVR. */
  role?: "nvr" | "standalone";
}

export interface OnvifConfiguredDevicesResponse {
  devices: OnvifConfiguredDevice[];
  count: number;
}

export interface OnvifEncoderResolution {
  width: number;
  height: number;
}

export interface OnvifEncoderOptions {
  gov_min?: number | null;
  gov_max?: number | null;
  fps_min?: number | null;
  fps_max?: number | null;
  bitrate_min?: number | null;
  bitrate_max?: number | null;
  resolutions?: OnvifEncoderResolution[];
}

export interface OnvifEncoderTarget {
  gov_length: number;
  bitrate_kbps: number;
  fps: number;
  width: number | null;
  height: number | null;
  changed: boolean;
}

export interface OnvifEncoderRecord {
  profile_token: string;
  profile_name: string;
  encoder_token: string;
  encoder_name: string;
  channel_index: number;
  stream_role: "main" | "sub" | "sub2";
  encoding: string;
  width: number | null;
  height: number | null;
  fps: number | null;
  bitrate_kbps: number | null;
  encoding_interval: number | null;
  gov_length: number | null;
  keyframe_interval_sec: number | null;
  quality: number | null;
  options: OnvifEncoderOptions;
  recommended: OnvifEncoderTarget | null;
  needs_optimization: boolean;
}

export interface OnvifEncodersRequest {
  host: string;
  port?: "auto" | number | string | null;
  username?: string;
  password?: string;
  use_https?: boolean;
  include_options?: boolean;
  timeout?: number;
}

export interface OnvifEncodersResponse {
  host: string;
  resolved_port: number;
  use_https: boolean;
  media_version?: "v1" | "v2";
  device_info: OnvifDeviceInfo;
  encoders: OnvifEncoderRecord[];
  substream_count: number;
  optimizable_count: number;
}

export interface OnvifEncoderUpdateItem {
  encoder_token: string;
  gov_length?: number;
  bitrate_kbps?: number;
  fps?: number;
  width?: number;
  height?: number;
}

export interface OnvifEncoderUpdateRequest {
  host: string;
  port?: "auto" | number | string | null;
  username?: string;
  password?: string;
  use_https?: boolean;
  timeout?: number;
  updates: OnvifEncoderUpdateItem[];
}

export interface OnvifEncoderResultItem {
  encoder_token: string;
  ok: boolean;
  applied?: Record<string, number>;
  error_code?: string;
  error?: string;
}

export interface OnvifEncoderUpdateResponse {
  host: string;
  resolved_port: number;
  updated_count: number;
  failed_count: number;
  aborted?: boolean;
  abort_reason?: string | null;
  results: OnvifEncoderResultItem[];
}

export interface OnvifOptimizeSubstreamsRequest {
  host: string;
  port?: "auto" | number | string | null;
  username?: string;
  password?: string;
  use_https?: boolean;
  timeout?: number;
  target_gop_seconds?: number;
  max_bitrate_kbps?: number;
  max_width?: number;
  encoder_tokens?: string[];
}

export interface OnvifOptimizeSubstreamsResponse {
  host: string;
  resolved_port: number;
  optimized_count: number;
  skipped_count: number;
  failed_count: number;
  aborted?: boolean;
  abort_reason?: string | null;
  results: OnvifEncoderResultItem[];
}

export interface NativeOptimizeSubstreamsRequest {
  host: string;
  /** Omit to cover every channel the device reports. */
  channels?: number[];
  http_port?: number;
  username?: string;
  password?: string;
  use_https?: boolean;
  brand?: string;
  timeout?: number;
  target_gop_seconds?: number;
  include_bitrate?: boolean;
  max_bitrate_kbps?: number;
}

export interface NativeEncoderState {
  gov_length: number | null;
  fps: number | null;
  bitrate_kbps: number | null;
  width: number | null;
  height: number | null;
}

export interface NativeOptimizeResultItem {
  ok: boolean;
  channel: number | null;
  outcome:
    | "applied"
    | "already_optimal"
    | "write_rejected"
    | "not_persisted"
    | "read_failed"
    | "insufficient_state"
    | "error";
  error_code: string | null;
  error: string | null;
  before: NativeEncoderState | null;
  after: NativeEncoderState | null;
  applied: Record<string, number>;
  verified: boolean | null;
}

export interface NativeOptimizeSubstreamsResponse {
  host: string;
  supported: boolean;
  adapter: string | null;
  guidance: string | null;
  updated_count: number;
  skipped_count: number;
  failed_count: number;
  results: NativeOptimizeResultItem[];
}

export type OnvifAPIErrorResponse = AxiosError<{
  status?: number;
  error?: string;
  message?: string;
}>;

export function extractOnvifErrorMessage(
  error: unknown,
  fallback = "ONVIF request failed",
): string {
  if (!error) {
    return fallback;
  }
  const axiosErr = error as OnvifAPIErrorResponse;
  const data = axiosErr.response?.data;
  if (data) {
    if (typeof data.message === "string" && data.message.trim()) {
      return data.message;
    }
    if (typeof data.error === "string" && data.error.trim()) {
      return data.error;
    }
  }
  if (axiosErr.message) {
    return axiosErr.message;
  }
  return fallback;
}

export function buildOnvifDiscoverPayload(
  rawSubnets: string,
  enteredHost = "",
): OnvifDiscoverRequest {
  const payload: OnvifDiscoverRequest = {};
  const subnets = rawSubnets
    .split(/[\s,;]+/)
    .map((item) => item.trim())
    .filter(Boolean);
  if (subnets.length > 0) {
    payload.subnets = subnets;
  }
  const trimmedHost = enteredHost.trim();
  if (trimmedHost) {
    payload.hint_hosts = [trimmedHost];
  }
  return payload;
}

export async function discoverOnvifDevices(
  payload: OnvifDiscoverRequest = {},
): Promise<OnvifDiscoverResponse> {
  const response = await viseronAPI.post<OnvifDiscoverResponse>(
    "/onvif/discover",
    payload,
  );
  return response.data;
}

export async function fetchOnvifProfiles(
  payload: OnvifProfilesRequest,
): Promise<OnvifProfilesResponse> {
  const response = await viseronAPI.post<OnvifProfilesResponse>(
    "/onvif/profiles",
    payload,
  );
  return response.data;
}

export async function enableOnvifAll(
  payload: OnvifEnableAllRequest = {},
): Promise<OnvifEnableAllResponse> {
  const response = await viseronAPI.post<OnvifEnableAllResponse>(
    "/onvif/enable-all",
    payload,
  );
  return response.data;
}

export const useDiscoverOnvif = (
  mutationOptions?: Omit<
    UseMutationOptions<
      OnvifDiscoverResponse,
      OnvifAPIErrorResponse,
      OnvifDiscoverRequest | void
    >,
    "mutationFn"
  >,
) =>
  useMutation<
    OnvifDiscoverResponse,
    OnvifAPIErrorResponse,
    OnvifDiscoverRequest | void
  >({
    mutationFn: (payload) => discoverOnvifDevices(payload ?? {}),
    ...mutationOptions,
  });

export const useFetchOnvifProfiles = (
  mutationOptions?: Omit<
    UseMutationOptions<
      OnvifProfilesResponse,
      OnvifAPIErrorResponse,
      OnvifProfilesRequest
    >,
    "mutationFn"
  >,
) =>
  useMutation<
    OnvifProfilesResponse,
    OnvifAPIErrorResponse,
    OnvifProfilesRequest
  >({
    mutationFn: fetchOnvifProfiles,
    ...mutationOptions,
  });

export const useEnableOnvifAll = (
  mutationOptions?: Omit<
    UseMutationOptions<
      OnvifEnableAllResponse,
      OnvifAPIErrorResponse,
      OnvifEnableAllRequest | void
    >,
    "mutationFn"
  >,
) => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();

  return useMutation<
    OnvifEnableAllResponse,
    OnvifAPIErrorResponse,
    OnvifEnableAllRequest | void
  >({
    mutationFn: (payload) => enableOnvifAll(payload ?? {}),
    ...mutationOptions,
    onSuccess: async (data, variables, onMutateResult, context) => {
      if (data.added.length > 0) {
        toast.success(
          `Enabled ONVIF for ${data.added.length} camera${data.added.length === 1 ? "" : "s"}`,
        );
      } else if (data.failed.length > 0) {
        const cameras = activeQueryClient.getQueryData<types.Cameras>([
          "cameras",
        ]);
        const names = data.failed.map(({ identifier, camera_id }) => {
          const id = identifier ?? camera_id ?? "unknown";
          return cameras?.[id]?.name ?? id;
        });
        toast.warning(`Could not enable ONVIF for ${namedCameras(names)}`);
      } else {
        toast.info(
          `ONVIF already enabled for all ${data.total_configured} camera${data.total_configured === 1 ? "" : "s"}`,
        );
      }

      if (data.reloaded) {
        await Promise.all([
          activeQueryClient.invalidateQueries({ queryKey: ["cameras"] }),
          activeQueryClient.invalidateQueries({
            queryKey: ["cameras", "failed"],
          }),
          activeQueryClient.invalidateQueries({ queryKey: ["components"] }),
          activeQueryClient.invalidateQueries({ queryKey: ["config"] }),
        ]);
      }

      if (mutationOptions?.onSuccess) {
        await mutationOptions.onSuccess(
          data,
          variables,
          onMutateResult,
          context,
        );
      }
    },
    onError: (error, variables, onMutateResult, context) => {
      toast.error(extractOnvifErrorMessage(error, "Failed to enable ONVIF"));
      if (mutationOptions?.onError) {
        mutationOptions.onError(error, variables, onMutateResult, context);
      }
    },
  });
};

export async function fetchOnvifConfiguredDevices(): Promise<OnvifConfiguredDevicesResponse> {
  const response =
    await viseronAPI.get<OnvifConfiguredDevicesResponse>("/onvif/devices");
  return response.data;
}

export async function fetchOnvifEncoders(
  payload: OnvifEncodersRequest,
): Promise<OnvifEncodersResponse> {
  const response = await viseronAPI.post<OnvifEncodersResponse>(
    "/onvif/encoders",
    payload,
  );
  return response.data;
}

export async function updateOnvifEncoders(
  payload: OnvifEncoderUpdateRequest,
): Promise<OnvifEncoderUpdateResponse> {
  const response = await viseronAPI.post<OnvifEncoderUpdateResponse>(
    "/onvif/encoders/update",
    payload,
  );
  return response.data;
}

export async function optimizeOnvifSubstreams(
  payload: OnvifOptimizeSubstreamsRequest,
): Promise<OnvifOptimizeSubstreamsResponse> {
  const response = await viseronAPI.post<OnvifOptimizeSubstreamsResponse>(
    "/onvif/encoders/optimize-substreams",
    payload,
  );
  return response.data;
}

export const useOnvifConfiguredDevices = (enabled = true) =>
  useQuery<OnvifConfiguredDevicesResponse, OnvifAPIErrorResponse>({
    queryKey: ["onvif", "devices"],
    queryFn: fetchOnvifConfiguredDevices,
    enabled,
  });

export const useFetchOnvifEncoders = (
  mutationOptions?: Omit<
    UseMutationOptions<
      OnvifEncodersResponse,
      OnvifAPIErrorResponse,
      OnvifEncodersRequest
    >,
    "mutationFn"
  >,
) =>
  useMutation<
    OnvifEncodersResponse,
    OnvifAPIErrorResponse,
    OnvifEncodersRequest
  >({
    mutationFn: fetchOnvifEncoders,
    ...mutationOptions,
  });

export const useUpdateOnvifEncoders = (
  mutationOptions?: Omit<
    UseMutationOptions<
      OnvifEncoderUpdateResponse,
      OnvifAPIErrorResponse,
      OnvifEncoderUpdateRequest
    >,
    "mutationFn"
  >,
) =>
  useMutation<
    OnvifEncoderUpdateResponse,
    OnvifAPIErrorResponse,
    OnvifEncoderUpdateRequest
  >({
    mutationFn: updateOnvifEncoders,
    ...mutationOptions,
  });

export const useOptimizeOnvifSubstreams = (
  mutationOptions?: Omit<
    UseMutationOptions<
      OnvifOptimizeSubstreamsResponse,
      OnvifAPIErrorResponse,
      OnvifOptimizeSubstreamsRequest
    >,
    "mutationFn"
  >,
) =>
  useMutation<
    OnvifOptimizeSubstreamsResponse,
    OnvifAPIErrorResponse,
    OnvifOptimizeSubstreamsRequest
  >({
    mutationFn: optimizeOnvifSubstreams,
    ...mutationOptions,
  });

export async function optimizeNativeSubstreams(
  payload: NativeOptimizeSubstreamsRequest,
): Promise<NativeOptimizeSubstreamsResponse> {
  const response = await viseronAPI.post<NativeOptimizeSubstreamsResponse>(
    "/onvif/encoders/optimize-substreams-native",
    payload,
  );
  return response.data;
}

export const useOptimizeNativeSubstreams = (
  mutationOptions?: Omit<
    UseMutationOptions<
      NativeOptimizeSubstreamsResponse,
      OnvifAPIErrorResponse,
      NativeOptimizeSubstreamsRequest
    >,
    "mutationFn"
  >,
) =>
  useMutation<
    NativeOptimizeSubstreamsResponse,
    OnvifAPIErrorResponse,
    NativeOptimizeSubstreamsRequest
  >({
    mutationFn: optimizeNativeSubstreams,
    ...mutationOptions,
  });
