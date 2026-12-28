import { UseQueryOptions, useMutation, useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { useInvalidateQueryOnEvent } from "lib/api/utils";
import { forgetCameras, rememberCameras } from "lib/lastSeenCameras";
import * as types from "lib/types";

type CamerasVariables = {
  configOptions?: Omit<
    UseQueryOptions<types.Cameras, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};
const CAMERA_STATUS_REFRESH_MS = 15_000;

async function cameras() {
  const response = await viseronAPI.get<types.Cameras>("cameras");
  rememberCameras(response.data);
  return response.data;
}

export const useCameras = ({ configOptions }: CamerasVariables) => {
  useInvalidateQueryOnEvent([
    {
      event: "domain/registered/camera",
      queryKey: ["cameras"],
    },
    {
      event: "*/camera/status",
      queryKey: ["cameras"],
    },
  ]);

  return useQuery({
    queryKey: ["cameras"],
    queryFn: async () => cameras(),
    // Events get lost while the PC sleeps or the page is in the background
    refetchInterval: CAMERA_STATUS_REFRESH_MS,
    refetchOnWindowFocus: true,
    staleTime: CAMERA_STATUS_REFRESH_MS,
    ...configOptions,
  });
};

type CamerasFailedVariables = {
  configOptions?: Omit<
    UseQueryOptions<types.FailedCameras, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};
async function camerasFailed() {
  const response = await viseronAPI.get<types.FailedCameras>("cameras/failed");
  rememberCameras(response.data);
  return response.data;
}

export const useCamerasFailed = ({ configOptions }: CamerasFailedVariables) => {
  useInvalidateQueryOnEvent([
    {
      event: "domain/setup/failed/camera/*",
      queryKey: ["cameras", "failed"],
    },
    {
      event: "domain/setup/retrying/camera/*",
      queryKey: ["cameras", "failed"],
    },
    {
      event: "domain/setup/loaded/camera/*",
      queryKey: ["cameras", "failed"],
    },
  ]);

  return useQuery({
    queryKey: ["cameras", "failed"],
    queryFn: async () => camerasFailed(),
    ...configOptions,
  });
};

type CamerasAllVariables = {
  configOptions?: Omit<
    UseQueryOptions<
      CamerasVariables | CamerasFailedVariables,
      types.APIErrorResponse
    >,
    "queryKey" | "queryFn"
  >;
} | void;

export const useCamerasAll = (variables: CamerasAllVariables = {}) => {
  const configOptions = variables?.configOptions ?? {};
  const camerasQuery = useCameras({ configOptions } as CamerasVariables);
  const failedCamerasQuery = useCamerasFailed({
    configOptions,
  } as CamerasFailedVariables);

  const isLoading = camerasQuery.isPending || failedCamerasQuery.isPending;
  const isError = camerasQuery.isError || failedCamerasQuery.isError;
  const error = camerasQuery.error || failedCamerasQuery.error;

  const combinedData: types.Cameras | types.FailedCameras = useMemo(() => {
    let _combinedData = {};
    if (camerasQuery.data) {
      _combinedData = { ..._combinedData, ...camerasQuery.data };
    }
    if (failedCamerasQuery.data) {
      _combinedData = { ..._combinedData, ...failedCamerasQuery.data };
    }
    return _combinedData;
  }, [camerasQuery.data, failedCamerasQuery.data]);

  return {
    cameras: camerasQuery,
    failedCameras: failedCamerasQuery,
    combinedData,
    isLoading,
    isError,
    error,
  };
};

type OrphanedCamerasVariables = {
  configOptions?: Omit<
    UseQueryOptions<types.OrphanedCameras, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
} | void;
async function orphanedCameras() {
  const response =
    await viseronAPI.get<types.OrphanedCameras>("cameras/orphaned");
  return response.data;
}

export const useOrphanedCameras = (variables: OrphanedCamerasVariables = {}) =>
  useQuery({
    queryKey: ["cameras", "orphaned"],
    queryFn: async () => orphanedCameras(),
    ...(variables?.configOptions ?? {}),
  });

type DeleteOrphanedCameraParams = {
  camera_identifier: string;
};
async function deleteOrphanedCamera({
  camera_identifier,
}: DeleteOrphanedCameraParams) {
  const response = await viseronAPI.delete<types.OrphanedCamera>(
    `cameras/orphaned/${camera_identifier}`,
  );
  return response.data;
}

export const useDeleteOrphanedCamera = () => {
  const toast = useToast();
  return useMutation<
    types.OrphanedCamera,
    types.APIErrorResponse,
    DeleteOrphanedCameraParams
  >({
    mutationFn: deleteOrphanedCamera,
    onSuccess: async (data, _variables, _context) => {
      toast.success(
        `Deleted ${data.file_count} files for camera ${data.camera_identifier}`,
      );
      await queryClient.invalidateQueries({
        queryKey: ["cameras", "orphaned"],
      });
    },
    onError: async (error, variables, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error deleting ${variables.camera_identifier}: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

async function camerasNotifications(body: types.NotificationsPauseVariables) {
  const response = await viseronAPI.post<types.APISuccessResponse>(
    "/cameras/notifications",
    body,
  );
  return response.data;
}

export const useCamerasNotifications = () => {
  const toast = useToast();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    types.NotificationsPauseVariables
  >({
    mutationFn: camerasNotifications,
    onSuccess: async (_data, variables, _context) => {
      toast.success(
        `Notifications ${variables.action === "pause" ? "paused" : "resumed"} for all cameras`,
      );
    },
    onError: async (error, variables, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error ${variables.action === "pause" ? "pausing" : "resuming"} notifications: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

export interface AddCameraPayload {
  identifier: string;
  name: string;
  host: string;
  port: number;
  path: string;
  stream_format: "rtsp" | "rtmp" | "mjpeg";
  username?: string;
  password?: string;
  substream_path?: string;
  enable_go2rtc: boolean;
  motion_detector: "onvif" | "mog2" | "background_subtractor" | "none";
  enable_yolo: boolean;
  trigger_motion_recording?: boolean;
  continuous_recording?: boolean;
  lookback?: number;
  idle_timeout?: number;
  create_event_clip?: boolean;
  enable_onvif?: boolean;
  onvif_port?: "auto" | number;
  onvif_username?: string;
  onvif_password?: string;
}

export interface AddCameraResponse {
  identifier: string;
  name: string;
  message: string;
  onvif_enabled?: boolean;
  onvif_port?: number | null;
}

async function addCamera(body: AddCameraPayload): Promise<AddCameraResponse> {
  const response = await viseronAPI.post<AddCameraResponse>("/cameras", body);
  return response.data;
}

export const useAddCamera = () => {
  const toast = useToast();
  return useMutation<
    AddCameraResponse,
    types.APIErrorResponse,
    AddCameraPayload
  >({
    mutationFn: addCamera,
    onSuccess: async (data) => {
      toast.success(data.message || `Camera '${data.name}' added`);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "settings"] }),
        queryClient.invalidateQueries({ queryKey: ["recording", "playback"] }),
      ]);
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Failed to add camera: ${error.response.data.error}`
          : `Failed to add camera: ${error.message}`,
      );
    },
  });
};

export interface CameraCredentials {
  identifier: string;
  name: string;
  host: string;
  port: number;
  path: string;
  substream_path?: string;
  stream_format: "rtsp" | "rtmp" | "mjpeg";
  username: string;
  has_password: boolean;
}

export interface UpdateCredentialsPayload {
  host: string;
  port: number;
  path: string;
  substream_path?: string;
  stream_format: "rtsp" | "rtmp" | "mjpeg";
  username: string;
  password: string;
}

export const useCameraCredentials = (identifier: string, enabled: boolean) =>
  useQuery<CameraCredentials, types.APIErrorResponse>({
    queryKey: ["cameras", identifier, "credentials"],
    queryFn: async () => {
      const response = await viseronAPI.get<CameraCredentials>(
        `/cameras/${identifier}/credentials`,
      );
      return response.data;
    },
    enabled,
    gcTime: 0,
  });

export const useUpdateCameraCredentials = (identifier: string) => {
  const toast = useToast();
  return useMutation<
    AddCameraResponse,
    types.APIErrorResponse,
    UpdateCredentialsPayload
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<AddCameraResponse>(
        `/cameras/${identifier}/credentials`,
        body,
      );
      return response.data;
    },
    onSuccess: async (data) => {
      toast.success(data.message || "Credentials updated");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["config"] }),
      ]);
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Failed to update credentials: ${error.response.data.error}`
          : `Failed to update credentials: ${error.message}`,
      );
    },
  });
};

export interface RetryCameraResponse {
  identifier?: string;
  retried: string[];
  count?: number;
  message: string;
}

export const useRetryCamera = (options?: { silent?: boolean }) => {
  const toast = useToast();
  const silent = options?.silent ?? false;
  return useMutation<RetryCameraResponse, types.APIErrorResponse, string>({
    mutationFn: async (identifier) => {
      const response = await viseronAPI.post<RetryCameraResponse>(
        `/cameras/${identifier}/retry`,
        undefined,
        // Nobody asked for it, so a camera that runs is not interrupted
        silent ? { params: { automatic: true } } : undefined,
      );
      return response.data;
    },
    onSuccess: async (data, identifier) => {
      if (!silent) {
        toast.success(
          data.message || `Retrying connection for '${identifier}'`,
        );
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] }),
        queryClient.invalidateQueries({ queryKey: ["camera", identifier] }),
      ]);
    },
    onError: (error, identifier) => {
      if (!silent) {
        toast.error(
          error.response && error.response.data.error
            ? `Failed to retry ${identifier}: ${error.response.data.error}`
            : `Failed to retry ${identifier}: ${error.message}`,
        );
      }
    },
  });
};

interface RemoveCamerasResponse {
  removed: string[];
  requested: string[];
}

export type DeviceChannelStatus = "online" | "idle" | "offline" | "failed";
export type DeviceStatus = "online" | "degraded" | "offline";

export interface CameraDeviceChannel {
  identifier: string;
  name: string;
  status: DeviceChannelStatus;
}

export interface CameraDevice {
  id: string;
  role: "nvr" | "standalone";
  host: string;
  name: string;
  status: DeviceStatus;
  channels: CameraDeviceChannel[];
  counts: Record<"total" | DeviceChannelStatus, number>;
  /** Stored identity of a camera connected without a recorder. */
  info?: Record<string, string>;
  connection?: "onvif" | "rtsp" | null;
  migrated_from?: Record<string, string> | null;
  /** The connection through the recorder is known and can be restored. */
  can_move_back?: boolean;
}

export const useCameraDevices = (enabled = true) => {
  useInvalidateQueryOnEvent([
    { event: "domain/registered/camera", queryKey: ["cameras", "devices"] },
    {
      event: "domain/setup/failed/camera/*",
      queryKey: ["cameras", "devices"],
    },
    {
      event: "domain/setup/loaded/camera/*",
      queryKey: ["cameras", "devices"],
    },
  ]);
  return useQuery<CameraDevice[], types.APIErrorResponse>({
    queryKey: ["cameras", "devices"],
    queryFn: async () => {
      const response = await viseronAPI.get<{ devices: CameraDevice[] }>(
        "/cameras/devices",
      );
      return response.data.devices;
    },
    enabled,
  });
};

export interface UpdateDeviceCredentialsPayload {
  host: string;
  new_host?: string;
  port?: number;
  username?: string;
  password?: string;
}

export interface UpdateDeviceCredentialsResponse {
  host: string;
  updated: string[];
  missing: string[];
  message: string;
}

export const useUpdateDeviceCredentials = () => {
  const toast = useToast();
  return useMutation<
    UpdateDeviceCredentialsResponse,
    types.APIErrorResponse,
    UpdateDeviceCredentialsPayload
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<UpdateDeviceCredentialsResponse>(
        "/cameras/devices/credentials",
        body,
      );
      return response.data;
    },
    onSuccess: async (data) => {
      toast.success(data.message || "Device updated");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["config"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Failed to update device: ${error.response.data.error}`
          : `Failed to update device: ${error.message}`,
      );
    },
  });
};

export const useRemoveCameras = () => {
  const toast = useToast();
  return useMutation<RemoveCamerasResponse, types.APIErrorResponse, string[]>({
    mutationFn: async (identifiers) => {
      const response = await viseronAPI.delete<RemoveCamerasResponse>(
        "/cameras/remove",
        { params: { identifiers: identifiers.join(",") } },
      );
      return response.data;
    },
    onSuccess: async (_data, identifiers) => {
      forgetCameras(identifiers);
      toast.success(
        identifiers.length === 1
          ? `Removed '${identifiers[0]}'`
          : `Removed ${identifiers.length} cameras`,
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] }),
        queryClient.invalidateQueries({ queryKey: ["config"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Failed to remove: ${error.response.data.error}`
          : `Failed to remove: ${error.message}`,
      );
    },
  });
};

export const useRetryAllCameras = () => {
  const toast = useToast();
  return useMutation<RetryCameraResponse, types.APIErrorResponse, void>({
    mutationFn: async () => {
      const response =
        await viseronAPI.post<RetryCameraResponse>("/cameras/retry");
      return response.data;
    },
    onSuccess: async (data) => {
      toast.success(data.message || "Retrying camera connections");
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["cameras"] }),
        queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] }),
      ]);
    },
    onError: (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Failed to retry cameras: ${error.response.data.error}`
          : `Failed to retry cameras: ${error.message}`,
      );
    },
  });
};
