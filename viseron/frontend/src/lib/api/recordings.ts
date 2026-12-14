import {
  UseQueryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { useInvalidateQueryOnEvent } from "lib/api/utils";
import * as types from "lib/types";

async function invalidateRecordingCaches(
  activeClient: ReturnType<typeof useQueryClient>,
) {
  const clients =
    activeClient === queryClient ? [activeClient] : [activeClient, queryClient];
  await Promise.all(
    clients.flatMap((client) => [
      client.invalidateQueries({ queryKey: ["recordings"] }),
      client.invalidateQueries({ queryKey: ["continuous_recordings"] }),
    ]),
  );
}

type RecordingsVariables = {
  camera_identifier: string | null;
  date?: string;
  latest?: boolean;
  daily?: boolean;
  failed?: boolean;
  configOptions?: Omit<
    UseQueryOptions<types.RecordingsCamera, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};
async function recordings({
  camera_identifier,
  date,
  latest,
  daily,
  failed,
}: RecordingsVariables) {
  const response = await viseronAPI.get<types.RecordingsCamera>(
    `recordings/${camera_identifier}${date ? `/${date}` : ""}`,
    {
      params: {
        ...(latest ? { latest } : null),
        ...(daily ? { daily } : null),
        ...(failed ? { failed } : null),
      },
    },
  );
  return response.data;
}

export const useRecordings = ({
  camera_identifier,
  date,
  latest,
  daily,
  failed,
  configOptions,
}: RecordingsVariables) => {
  useInvalidateQueryOnEvent([
    {
      event: `${camera_identifier}/recorder/start`,
      queryKey: ["recordings", camera_identifier],
    },
    {
      event: `${camera_identifier}/recorder/stop`,
      queryKey: ["recordings", camera_identifier],
    },
  ]);

  if (camera_identifier === null && configOptions?.enabled) {
    throw new Error(
      "camera_identifier can only be null while query is disabled",
    );
  }

  return useQuery({
    queryKey: ["recordings", camera_identifier, date, latest, daily, failed],
    queryFn: async () =>
      recordings({ camera_identifier, date, latest, daily, failed }),
    ...configOptions,
  });
};

type ContinuousRecordingsVariables = {
  date?: string;
  failed?: boolean;
  configOptions?: Omit<
    UseQueryOptions<types.ContinuousRecordingsAll, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};

async function continuousRecordings({
  date,
  failed,
}: ContinuousRecordingsVariables) {
  const response = await viseronAPI.get<types.ContinuousRecordingsAll>(
    "recordings/continuous",
    {
      params: {
        ...(date ? { date } : null),
        ...(failed !== undefined ? { failed } : null),
      },
    },
  );
  return response.data;
}

export const useContinuousRecordings = ({
  date,
  failed,
  configOptions,
}: ContinuousRecordingsVariables = {}) =>
  useQuery({
    queryKey: ["continuous_recordings", date, failed],
    queryFn: async () => continuousRecordings({ date, failed }),
    ...configOptions,
  });

type ContinuousRecordingsCameraVariables = {
  camera_identifier: string | null;
  date?: string;
  failed?: boolean;
  configOptions?: Omit<
    UseQueryOptions<types.ContinuousRecordingsByDate, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};

async function continuousRecordingsCamera({
  camera_identifier,
  date,
  failed,
}: ContinuousRecordingsCameraVariables) {
  const response = await viseronAPI.get<types.ContinuousRecordingsByDate>(
    `recordings/continuous/${camera_identifier}${date ? `/${date}` : ""}`,
    {
      params: {
        ...(failed !== undefined ? { failed } : null),
      },
    },
  );
  return response.data;
}

export const useContinuousRecordingsCamera = ({
  camera_identifier,
  date,
  failed,
  configOptions,
}: ContinuousRecordingsCameraVariables) => {
  useInvalidateQueryOnEvent([
    {
      event: `${camera_identifier}/recorder/start`,
      queryKey: ["continuous_recordings", camera_identifier],
    },
    {
      event: `${camera_identifier}/recorder/stop`,
      queryKey: ["continuous_recordings", camera_identifier],
    },
  ]);

  if (camera_identifier === null && configOptions?.enabled) {
    throw new Error(
      "camera_identifier can only be null while query is disabled",
    );
  }

  return useQuery({
    queryKey: ["continuous_recordings", camera_identifier, date, failed],
    queryFn: async () =>
      continuousRecordingsCamera({ camera_identifier, date, failed }),
    ...configOptions,
  });
};

type DeleteRecordingParams = {
  identifier: string;
  date?: string;
  recording_id?: number;
  failed?: boolean;
  include_continuous?: boolean;
};

async function deleteRecording({
  identifier,
  date,
  recording_id,
  failed,
  include_continuous = false,
}: DeleteRecordingParams) {
  const url = `/recordings/${identifier}${date ? `/${date}` : ""}${
    recording_id ? `/${recording_id}` : ""
  }`;

  const params: Record<string, boolean> = {};
  if (failed) {
    params.failed = true;
  }
  if (include_continuous && !recording_id) {
    params.include_continuous = true;
  }

  const response = await viseronAPI.delete(
    url,
    Object.keys(params).length > 0 ? { params } : undefined,
  );
  return response.data;
}

export const useDeleteRecording = () => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();
  return useMutation<
    types.APISuccessResponse,
    types.APIErrorResponse,
    DeleteRecordingParams
  >({
    mutationFn: deleteRecording,
    onSuccess: async () => {
      toast.success("Recording deleted successfully");
      await invalidateRecordingCaches(activeQueryClient);
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error deleting recording: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

type DeleteContinuousRecordingParams = {
  camera_identifier: string;
  date?: string;
  start_timestamp?: number;
  end_timestamp?: number;
  failed?: boolean;
};

async function deleteContinuousRecording({
  camera_identifier,
  date,
  start_timestamp,
  end_timestamp,
  failed,
}: DeleteContinuousRecordingParams) {
  const url = `/recordings/continuous/${camera_identifier}${
    date ? `/${date}` : ""
  }`;

  const params: Record<string, number | boolean> = {};
  if (start_timestamp !== undefined) {
    params.start_timestamp = start_timestamp;
  }
  if (end_timestamp !== undefined) {
    params.end_timestamp = end_timestamp;
  }
  if (failed) {
    params.failed = true;
  }

  const response = await viseronAPI.delete<types.DeleteContinuousRecordingResponse>(
    url,
    Object.keys(params).length > 0 ? { params } : undefined,
  );
  return response.data;
}

export const useDeleteContinuousRecording = () => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();
  return useMutation<
    types.DeleteContinuousRecordingResponse,
    types.APIErrorResponse,
    DeleteContinuousRecordingParams
  >({
    mutationFn: deleteContinuousRecording,
    onSuccess: async () => {
      toast.success("Continuous recording deleted successfully");
      await invalidateRecordingCaches(activeQueryClient);
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error deleting continuous recording: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

type DeleteAllRecordingsParams =
  | {
      camera_identifiers?: string[];
      include_continuous?: boolean;
    }
  | undefined;

async function deleteAllRecordings(variables?: DeleteAllRecordingsParams) {
  const params: Record<string, string | boolean> = {
    include_continuous: variables?.include_continuous ?? true,
  };
  if (
    variables?.camera_identifiers &&
    variables.camera_identifiers.length > 0
  ) {
    params.camera_identifiers = variables.camera_identifiers.join(",");
  }

  const response = await viseronAPI.delete<types.DeleteAllRecordingsResponse>(
    "/recordings",
    { params },
  );
  return response.data;
}

export const useDeleteAllRecordings = () => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();
  return useMutation<
    types.DeleteAllRecordingsResponse,
    types.APIErrorResponse,
    DeleteAllRecordingsParams
  >({
    mutationFn: deleteAllRecordings,
    onSuccess: async () => {
      toast.success("All recordings deleted successfully");
      await invalidateRecordingCaches(activeQueryClient);
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error deleting recordings: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

export type DownloadContinuousRecordingParams = {
  camera_identifier: string;
  start_timestamp: number;
  end_timestamp: number;
  format: types.RecordingFormatId;
  date?: string;
  failed?: boolean;
};

function extractDownloadFilename(
  contentDisposition: unknown,
  fallback: string,
): string {
  if (typeof contentDisposition === "string") {
    const quotedMatch = contentDisposition.match(/filename="([^"]+)"/i);
    if (quotedMatch && quotedMatch[1]) {
      return quotedMatch[1];
    }
    const bareMatch = contentDisposition.match(/filename=([^;\s]+)/i);
    if (bareMatch && bareMatch[1]) {
      return bareMatch[1];
    }
  }
  return fallback;
}

export async function downloadContinuousRecording({
  camera_identifier,
  start_timestamp,
  end_timestamp,
  format,
  date,
  failed,
}: DownloadContinuousRecordingParams): Promise<string> {
  const params: Record<string, string | number | boolean> = {
    start_timestamp,
    end_timestamp,
    format,
  };
  if (failed) {
    params.failed = true;
  }

  const response = await viseronAPI.get(
    `recordings/continuous/${camera_identifier}/download`,
    {
      params,
      responseType: "blob",
    },
  );

  const fallbackName = `${camera_identifier}_${date ?? start_timestamp}_${format}.mp4`;
  const filename = extractDownloadFilename(
    response.headers["content-disposition"],
    fallbackName,
  );
  const contentType = response.headers["content-type"];
  const blob = new Blob([response.data], {
    type: typeof contentType === "string" ? contentType : "video/mp4",
  });
  const url = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.setAttribute("download", filename);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(url);
  return filename;
}
