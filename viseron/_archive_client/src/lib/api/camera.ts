import { UseQueryOptions, useMutation, useQuery } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { useInvalidateQueryOnStateChange } from "lib/api/utils";
import * as types from "lib/types";

type CameraRequest = {
  camera_identifier: string;
  failed?: boolean;
};

async function getCamera({ camera_identifier, failed }: CameraRequest) {
  const response = await viseronAPI.get(
    `camera/${camera_identifier}`,
    failed ? { params: { failed: true } } : undefined,
  );
  return response.data;
}

export function useCamera<T extends boolean = false>(
  camera_identifier: string,
  failed?: T,
  configOptions?: Omit<
    UseQueryOptions<
      T extends true
        ? types.Camera | types.FailedCamera
        : T extends undefined
          ? types.Camera
          : types.Camera,
      types.APIErrorResponse
    >,
    "queryKey" | "queryFn"
  >,
) {
  useInvalidateQueryOnStateChange([
    {
      entityId: `binary_sensor.${camera_identifier}_connected`,
      queryKey: ["camera", camera_identifier],
    },
    {
      entityId: `binary_sensor.${camera_identifier}_still_image_available`,
      queryKey: ["camera", camera_identifier],
    },
    {
      entityId: `toggle.${camera_identifier}_connection`,
      queryKey: ["camera", camera_identifier],
    },
    {
      entityId: `sensor.${camera_identifier}_access_token`,
      queryKey: ["camera", camera_identifier],
    },
    {
      entityId: `toggle.${camera_identifier}_manual_recording`,
      queryKey: ["camera", camera_identifier],
    },
    {
      entityId: `toggle.${camera_identifier}_manual_recording`,
      queryKey: ["cameras"],
    },
  ]);

  return useQuery({
    queryKey: ["camera", camera_identifier],
    queryFn: async () => getCamera({ camera_identifier, failed }),
    ...configOptions,
  });
}

type CameraManualRecordingVariables = {
  camera: types.Camera;
  action: "start" | "stop";
};

async function manualRecording({
  camera,
  action,
}: CameraManualRecordingVariables) {
  const response = await viseronAPI.post<types.APISuccessResponse>(
    `/camera/${camera.identifier}/manual_recording`,
    {
      action,
    },
  );
  return response.data;
}

export const useCameraManualRecording = (options?: {
  onStopSuccess?: (data: any, camera: types.Camera) => void;
}) => {
  const toast = useToast();
  return useMutation<
    any,
    types.APIErrorResponse,
    CameraManualRecordingVariables
  >({
    mutationFn: manualRecording,
    onSuccess: async (data, variables, _context) => {
      toast.success(
        `Recording ${variables.action === "start" ? "started" : "stopped"} for camera ${variables.camera.name}`,
      );
      if (variables.action === "stop" && options?.onStopSuccess) {
        options.onStopSuccess(data, variables.camera);
      }
    },
    onError: async (error, variables, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error ${variables.action === "start" ? "starting" : "stopping"} recording: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

export interface SaveSeparateRecordingVariables {
  camera_identifier: string;
  recording_id: number;
}

export interface SaveSeparateRecordingResponse {
  status: string;
  filename: string;
  saved_path: string;
  recording_id: number;
}

export async function saveSeparateRecording({
  camera_identifier,
  recording_id,
}: SaveSeparateRecordingVariables) {
  const response = await viseronAPI.post<SaveSeparateRecordingResponse>(
    `/camera/${camera_identifier}/save_separate_recording`,
    { recording_id }
  );
  return response.data;
}

export const useSaveSeparateRecording = () => {
  const toast = useToast();
  return useMutation<
    SaveSeparateRecordingResponse,
    types.APIErrorResponse,
    SaveSeparateRecordingVariables
  >({
    mutationFn: saveSeparateRecording,
    onSuccess: (data) => {
      toast.success(`Saved clip to Separate Recordings: ${data.filename}`);
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error || "Error saving separate recording"
      );
    },
  });
};

export async function discardSeparateRecording({
  camera_identifier,
  recording_id,
}: SaveSeparateRecordingVariables) {
  const response = await viseronAPI.post<{ status: string }>(
    `/camera/${camera_identifier}/discard_separate_recording`,
    { recording_id }
  );
  return response.data;
}

export const useDiscardSeparateRecording = () => {
  const toast = useToast();
  return useMutation<
    { status: string },
    types.APIErrorResponse,
    SaveSeparateRecordingVariables
  >({
    mutationFn: discardSeparateRecording,
    onSuccess: () => {
      toast.info("Recording discarded");
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error || "Error discarding recording"
      );
    },
  });
};

type CameraStartStopVariables = {
  camera: types.Camera;
  action: "start" | "stop";
};

async function startStopCamera({ camera, action }: CameraStartStopVariables) {
  const response = await viseronAPI.post<types.APISuccessResponse>(
    `/camera/${camera.identifier}/${action}`,
  );
  return response.data;
}

export const useCameraStartStop = () => {
  const toast = useToast();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    CameraStartStopVariables
  >({
    mutationFn: startStopCamera,
    onSuccess: async (_data, variables, _context) => {
      toast.success(
        `Camera ${variables.action === "start" ? "started" : "stopped"}: ${variables.camera.name}`,
      );
    },
    onError: async (error, variables, _context) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error ${variables.action === "start" ? "starting" : "stopping"} camera: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

type CameraRestartVariables = {
  cameraIdentifier: string;
};

type CameraRestartResponse = {
  status: "restarted" | "retry_triggered";
  camera: string;
};

async function restartCamera({ cameraIdentifier }: CameraRestartVariables) {
  const response = await viseronAPI.post<CameraRestartResponse>(
    `/camera/${cameraIdentifier}/restart`,
  );
  return response.data;
}

export const useCameraRestart = () => {
  const toast = useToast();
  return useMutation<
    CameraRestartResponse,
    types.APIErrorResponse,
    CameraRestartVariables
  >({
    mutationFn: restartCamera,
    onSuccess: async (data) => {
      // Backend returns {status: "retry_triggered"} for failed/retrying cameras
      // and {status: "restarted"} for running cameras
      if (data.status === "retry_triggered") {
        toast.info(
          "Retry triggered — camera will reconnect in the background.",
        );
      } else {
        toast.success("Camera stream restarted successfully.");
      }
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error reconnecting camera: ${error.response.data.error}`
          : "Could not reconnect camera",
      );
    },
  });
};

export interface CameraCredentials {
  name: string;
  host: string;
  port: number;
  username: string;
  password: string;
  path: string;
}

export async function fetchCameraCredentials(
  cameraIdentifier: string,
): Promise<CameraCredentials> {
  const response = await viseronAPI.get<CameraCredentials>(
    `/camera/${cameraIdentifier}/credentials`,
  );
  return response.data;
}

export const useUpdateCameraCredentials = () => {
  const toast = useToast();
  return useMutation<
    { status: string },
    types.APIErrorResponse,
    { cameraIdentifier: string } & CameraCredentials
  >({
    mutationFn: async ({ cameraIdentifier, ...body }) => {
      const response = await viseronAPI.put<{ status: string }>(
        `/camera/${cameraIdentifier}/credentials`,
        body,
      );
      return response.data;
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["cameras"] });
      toast.success("Camera credentials updated and stream reloaded.");
    },
    onError: (error) => {
      toast.error(
        error.response && error.response.data.error
          ? error.response.data.error
          : `Failed to update credentials: ${error.message}`,
      );
    },
  });
};
