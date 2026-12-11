import {
  UseMutationOptions,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";
import { AxiosError } from "axios";

import { useToast } from "hooks/UseToast";
import { viseronAPI } from "lib/api/client";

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
}

export interface OnvifDiscoverRequest {
  timeout?: number;
  search?: string;
  interface?: string;
  subnets?: string[];
  hint_hosts?: string[];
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
        toast.warning(
          `Could not enable ONVIF for ${data.failed.length} camera${data.failed.length === 1 ? "" : "s"}`,
        );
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
