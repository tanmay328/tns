import { useMutation, useQuery } from "@tanstack/react-query";
import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

export interface RecordingStorageSettings {
  base_path: string;
  continuous_recording_enabled: boolean;
  separate_recording_enabled: boolean;
  live_recordings_path: string;
  separate_recording_path: string;
  folders_created: boolean;
}

export interface DirectoryItem {
  name: string;
  path: string;
  is_directory: boolean;
}

export interface BrowseDirectoryResponse {
  current_path: string;
  parent_path: string | null;
  directories: DirectoryItem[];
}

export interface UpdateStorageSettingsVariables {
  base_path?: string;
  continuous_recording_enabled?: boolean;
  separate_recording_enabled?: boolean;
}

async function getRecordingStorageSettings() {
  const response = await viseronAPI.get<RecordingStorageSettings>(
    "/storage/recording_settings"
  );
  return response.data;
}

export const useRecordingStorageSettings = () =>
  useQuery({
    queryKey: ["recording_storage_settings"],
    queryFn: getRecordingStorageSettings,
  });

async function updateRecordingStorageSettings(
  vars: UpdateStorageSettingsVariables
) {
  const response = await viseronAPI.post<RecordingStorageSettings>(
    "/storage/recording_settings",
    vars
  );
  return response.data;
}

export const useUpdateRecordingStorageSettings = () => {
  const toast = useToast();
  return useMutation<
    RecordingStorageSettings,
    types.APIErrorResponse,
    UpdateStorageSettingsVariables
  >({
    mutationFn: updateRecordingStorageSettings,
    onSuccess: async () => {
      toast.success("Recording storage settings saved successfully");
      await queryClient.invalidateQueries({
        queryKey: ["recording_storage_settings"],
      });
    },
    onError: async (error) => {
      toast.error(
        error.response?.data?.error || "Error updating recording storage settings"
      );
    },
  });
};

export async function browseDirectory(path?: string) {
  const response = await viseronAPI.get<BrowseDirectoryResponse>(
    "/storage/browse",
    {
      params: path ? { path } : undefined,
    }
  );
  return response.data;
}

export interface SeparateRecordingFile {
  filename: string;
  path: string;
  size: number;
  created_at: number;
  modified_at: number;
}

export interface SeparateRecordingsResponse {
  files: SeparateRecordingFile[];
  folder: string;
}

export const useSeparateRecordingsFiles = () =>
  useQuery({
    queryKey: ["separate_recordings_files"],
    queryFn: async () => {
      const response = await viseronAPI.get<SeparateRecordingsResponse>(
        "/storage/separate_recordings"
      );
      return response.data;
    },
  });

export const useDeleteSeparateRecordingFile = () => {
  const toast = useToast();
  return useMutation<
    { status: string; filename: string },
    types.APIErrorResponse,
    { filename: string }
  >({
    mutationFn: async ({ filename }) => {
      const response = await viseronAPI.delete<{ status: string; filename: string }>(
        "/storage/separate_recordings",
        {
          params: { filename },
        }
      );
      return response.data;
    },
    onSuccess: async (_, vars) => {
      toast.success(`Deleted file: ${vars.filename}`);
      await queryClient.invalidateQueries({
        queryKey: ["separate_recordings_files"],
      });
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error || "Error deleting file from separate recordings"
      );
    },
  });
};
