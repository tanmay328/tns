import {
  UseQueryOptions,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { v4 as uuidv4 } from "uuid";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { useInvalidateQueryOnEvent } from "lib/api/utils";
import { namedCameras } from "lib/helpers/cameraNames";
import * as types from "lib/types";

// Crossings can burst; the server debounces the notice (seconds).
const TRIPWIRE_EVENT_DEBOUNCE = 1;

const tripwireRefreshEvents = (
  cameraIdentifier: string | null,
  queryKey: readonly unknown[],
) => [
  { event: `${cameraIdentifier}/tripwire/crossing`, queryKey },
  { event: `${cameraIdentifier}/recordings/purged`, queryKey },
];

async function invalidateRecordingCaches(
  activeClient: ReturnType<typeof useQueryClient>,
) {
  const clients =
    activeClient === queryClient ? [activeClient] : [activeClient, queryClient];
  await Promise.all(
    clients.flatMap((client) => [
      client.invalidateQueries({ queryKey: ["recordings"] }),
      client.invalidateQueries({ queryKey: ["continuous_recordings"] }),
      client.invalidateQueries({ queryKey: ["analytics_snapshots"] }),
      client.invalidateQueries({ queryKey: ["people_counter"] }),
    ]),
  );
}

const describeLocked = (cameras: string[] | undefined) =>
  cameras?.length ? ` Locked recordings of ${namedCameras(cameras)} stay.` : "";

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
    {
      event: `${camera_identifier}/recordings/purged`,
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

  const response =
    await viseronAPI.delete<types.DeleteContinuousRecordingResponse>(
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
    onSuccess: async ({ locked_cameras }) => {
      toast.success(
        `Continuous recording deleted successfully.${describeLocked(locked_cameras)}`,
      );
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
    onSuccess: async ({ locked_cameras }) => {
      // Backend returns immediately (fire-and-forget): pausing 16 writers,
      // deleting GBs of fragments, then staggered resume can take 30-60s.
      // Keep invalidating a few times so the list reflects progress.
      toast.success(
        `Delete All started. The list will update as recordings are deleted.${describeLocked(locked_cameras)}`,
      );
      await invalidateRecordingCaches(activeQueryClient);
      const refreshDelaysMs = [2_000, 8_000, 20_000, 45_000];
      for (const delayMs of refreshDelaysMs) {
        setTimeout(() => {
          void invalidateRecordingCaches(activeQueryClient);
        }, delayMs);
      }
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
  container?: types.DownloadContainerId;
  date?: string;
  failed?: boolean;
  /** A ZIP file with the video and a proof that it was not changed. */
  proof?: boolean;
  onProgress?: (progress: DownloadProgress) => void;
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

export type AnalyticsSnapshotKind =
  "trespass" | "people_counter" | "license_plate";

export type AnalyticsSnapshot = {
  path: string;
  url: string;
  mtime: number;
  size: number;
  recording_id: number | null;
  filename: string;
  kind: AnalyticsSnapshotKind;
  trigger_type?: string | null;
  initial_trigger_type?: string | null;
  direction?: "in" | "out" | "both" | null;
};

type AnalyticsSnapshotsVariables = {
  camera_identifier: string | null;
  kind: AnalyticsSnapshotKind;
  failed?: boolean;
  limit?: number;
  include_all_detections?: boolean;
  configOptions?: Omit<
    UseQueryOptions<AnalyticsSnapshot[], types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};

async function analyticsSnapshots({
  camera_identifier,
  kind,
  failed,
  limit,
  include_all_detections,
}: AnalyticsSnapshotsVariables) {
  const response = await viseronAPI.get<AnalyticsSnapshot[]>(
    `recordings/${camera_identifier}/analytics-snapshots`,
    {
      params: {
        kind,
        ...(failed ? { failed } : null),
        ...(limit ? { limit } : null),
        ...(include_all_detections ? { include_all_detections: true } : null),
      },
    },
  );
  return response.data;
}

export type PeopleCounterCounts = {
  camera_identifier: string;
  total: number;
  in_count: number;
  out_count: number;
  direction: "both" | "in" | "out";
};

type PeopleCounterVariables = {
  camera_identifier: string | null;
  start_date?: string | null;
  end_date?: string | null;
  direction?: "both" | "in" | "out";
  failed?: boolean;
  configOptions?: Omit<
    UseQueryOptions<PeopleCounterCounts, types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >;
};

async function fetchPeopleCounter({
  camera_identifier,
  start_date,
  end_date,
  direction = "both",
  failed,
}: PeopleCounterVariables) {
  const response = await viseronAPI.get<PeopleCounterCounts>(
    `recordings/${camera_identifier}/people-counter`,
    {
      params: {
        direction,
        ...(start_date ? { start_date } : null),
        ...(end_date ? { end_date } : null),
        ...(failed ? { failed } : null),
      },
    },
  );
  return response.data;
}

export const usePeopleCounter = ({
  camera_identifier,
  start_date,
  end_date,
  direction = "both",
  failed,
  configOptions,
}: PeopleCounterVariables) => {
  useInvalidateQueryOnEvent(
    tripwireRefreshEvents(camera_identifier, [
      "people_counter",
      camera_identifier,
    ]),
    TRIPWIRE_EVENT_DEBOUNCE,
  );

  if (camera_identifier === null && configOptions?.enabled) {
    throw new Error(
      "camera_identifier can only be null while query is disabled",
    );
  }

  return useQuery({
    queryKey: [
      "people_counter",
      camera_identifier,
      start_date ?? null,
      end_date ?? null,
      failed ?? false,
    ],
    queryFn: async () =>
      fetchPeopleCounter({
        camera_identifier,
        start_date,
        end_date,
        direction,
        failed,
      }),
    enabled: Boolean(camera_identifier) && (configOptions?.enabled ?? true),
    ...configOptions,
  });
};

export type ResetPeopleCounterParams = {
  camera_identifier: string;
  failed?: boolean;
};

export type ResetPeopleCounterResponse = {
  camera_identifier: string;
  deleted_events: number;
  total: number;
  in_count: number;
  out_count: number;
};

async function resetPeopleCounter({
  camera_identifier,
  failed,
}: ResetPeopleCounterParams) {
  const response = await viseronAPI.post<ResetPeopleCounterResponse>(
    `recordings/${camera_identifier}/people-counter/reset`,
    null,
    failed ? { params: { failed: true } } : undefined,
  );
  return response.data;
}

export const useResetPeopleCounter = () => {
  const toast = useToast();
  const activeQueryClient = useQueryClient();
  return useMutation<
    ResetPeopleCounterResponse,
    types.APIErrorResponse,
    ResetPeopleCounterParams
  >({
    mutationFn: resetPeopleCounter,
    onSuccess: async (_data, variables) => {
      toast.success("People counter reset to 0");
      const clients =
        activeQueryClient === queryClient
          ? [activeQueryClient]
          : [activeQueryClient, queryClient];
      await Promise.all(
        clients.map((client) =>
          client.invalidateQueries({
            queryKey: ["people_counter", variables.camera_identifier],
          }),
        ),
      );
    },
    onError: async (error) => {
      toast.error(
        error.response && error.response.data.error
          ? `Error resetting people counter: ${error.response.data.error}`
          : `An error occurred: ${error.message}`,
      );
    },
  });
};

export const useAnalyticsSnapshots = ({
  camera_identifier,
  kind,
  failed,
  limit,
  include_all_detections,
  configOptions,
}: AnalyticsSnapshotsVariables) => {
  useInvalidateQueryOnEvent(
    tripwireRefreshEvents(camera_identifier, [
      "analytics_snapshots",
      camera_identifier,
    ]),
    TRIPWIRE_EVENT_DEBOUNCE,
  );

  if (camera_identifier === null && configOptions?.enabled) {
    throw new Error(
      "camera_identifier can only be null while query is disabled",
    );
  }

  return useQuery({
    queryKey: [
      "analytics_snapshots",
      camera_identifier,
      kind,
      failed,
      limit,
      Boolean(include_all_detections),
    ],
    queryFn: async () =>
      analyticsSnapshots({
        camera_identifier,
        kind,
        failed,
        limit,
        include_all_detections,
      }),
    ...configOptions,
  });
};

const DOWNLOAD_PROGRESS_INTERVAL_MS = 1000;

export interface DownloadProgress {
  phase: "converting" | "downloading";
  /** Whole percent, null while it is not known yet. */
  percent: number | null;
}

/** Ask the server how much is converted until the returned function is called. */
function followConversion(
  camera_identifier: string,
  download_id: string,
  onProgress: (progress: DownloadProgress) => void,
): () => void {
  let stopped = false;
  let timer: ReturnType<typeof setTimeout>;
  const ask = async () => {
    try {
      const { data } = await viseronAPI.get<{ percent: number | null }>(
        `recordings/continuous/${camera_identifier}/download/progress`,
        { params: { download_id } },
      );
      if (!stopped && typeof data.percent === "number") {
        onProgress({
          phase: "converting",
          percent: Math.floor(data.percent),
        });
      }
    } catch {
      // The download itself reports what is wrong
    }
    if (!stopped) {
      timer = setTimeout(ask, DOWNLOAD_PROGRESS_INTERVAL_MS);
    }
  };
  timer = setTimeout(ask, DOWNLOAD_PROGRESS_INTERVAL_MS);
  return () => {
    stopped = true;
    clearTimeout(timer);
  };
}

// Blob responses hide the JSON error body; recover the server's reason.
async function readBlobErrorReason(error: unknown): Promise<string | null> {
  const data = (error as { response?: { data?: unknown } })?.response?.data;
  if (!(data instanceof Blob)) {
    return null;
  }
  try {
    const parsed = JSON.parse(await data.text()) as { error?: unknown };
    return typeof parsed.error === "string" && parsed.error
      ? parsed.error
      : null;
  } catch {
    return null;
  }
}

export async function downloadContinuousRecording({
  camera_identifier,
  start_timestamp,
  end_timestamp,
  format,
  container = "mp4",
  date,
  failed,
  proof = false,
  onProgress,
}: DownloadContinuousRecordingParams): Promise<string> {
  const download_id = uuidv4();
  const params: Record<string, string | number | boolean> = {
    start_timestamp,
    end_timestamp,
    format,
    container,
    download_id,
  };
  if (failed) {
    params.failed = true;
  }
  if (proof) {
    params.proof = true;
  }

  const stopFollowing = onProgress
    ? followConversion(camera_identifier, download_id, onProgress)
    : () => {};
  let response;
  try {
    response = await viseronAPI.get(
      `recordings/continuous/${camera_identifier}/download`,
      {
        params,
        responseType: "blob",
        onDownloadProgress: ({ loaded, total }) => {
          stopFollowing();
          onProgress?.({
            phase: "downloading",
            percent: total ? Math.floor((100 * loaded) / total) : null,
          });
        },
      },
    );
  } catch (error) {
    const reason = await readBlobErrorReason(error);
    if (reason) {
      throw new Error(reason);
    }
    throw error;
  } finally {
    stopFollowing();
  }

  const fallbackName = `${camera_identifier}_${date ?? start_timestamp}_${format}.${proof ? "zip" : container}`;
  const filename = extractDownloadFilename(
    response.headers["content-disposition"],
    fallbackName,
  );
  const contentType = response.headers["content-type"];
  const blob = new Blob([response.data], {
    type:
      typeof contentType === "string"
        ? contentType
        : "application/octet-stream",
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

export interface EventTypeInfo {
  event_type: string;
  display_name: string;
  category: "core" | "analytics" | "custom" | string;
  storage_subdir: string | null;
  source_component: string;
  supports_snapshots: boolean;
  supports_direction: boolean;
  default_enabled: boolean;
}

async function eventTypes(): Promise<EventTypeInfo[]> {
  const response = await viseronAPI.get<{ event_types: EventTypeInfo[] }>(
    "events/types",
  );
  return response.data.event_types ?? [];
}

export const useEventTypes = (
  configOptions?: Omit<
    UseQueryOptions<EventTypeInfo[], types.APIErrorResponse>,
    "queryKey" | "queryFn"
  >,
) =>
  useQuery({
    queryKey: ["event_types"],
    queryFn: eventTypes,
    staleTime: 5 * 60 * 1000,
    ...configOptions,
  });
