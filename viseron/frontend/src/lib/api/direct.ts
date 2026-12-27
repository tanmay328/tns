import { useMutation, useQueries, useQuery } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { createLimiter } from "lib/concurrency";
import * as types from "lib/types";

/** Most cameras one request may carry (enforced by the server too). */
export const MAX_CAMERAS_PER_REQUEST = 64;
const PREVIEWS_IN_FLIGHT = 3;

export interface DeviceIdentity {
  manufacturer?: string | null;
  model?: string | null;
  serial?: string | null;
  mac?: string | null;
  onvif_uuid?: string | null;
  firmware?: string | null;
}

export interface DirectCameraConnection {
  identifier: string;
  host: string;
  port: number;
  path: string;
  substream_path: string;
  username: string;
  password: string;
  enable_onvif: boolean;
  onvif_port: "auto" | number;
  connection: "onvif" | "rtsp";
  device: DeviceIdentity;
}

export interface BulkCamera extends DirectCameraConnection {
  name: string;
}

export interface BulkAddOptions {
  motion_detector: "onvif" | "mog2" | "background_subtractor" | "none";
  enable_yolo: boolean;
  trigger_motion_recording: boolean;
  continuous_recording: boolean;
}

export interface BulkAddPayload extends BulkAddOptions {
  cameras: BulkCamera[];
}

export interface BulkAddResponse {
  added: Array<{ identifier: string; name: string; host: string }>;
  skipped: Array<{
    identifier: string;
    name: string;
    host: string;
    reason: string;
  }>;
}

export interface DetectRtspPayload {
  host: string;
  port?: number;
  username: string;
  password: string;
  brand?: string;
  path?: string;
  substream_path?: string;
}

export interface DetectedStreamInfo {
  codec: string | null;
  width: number | null;
  height: number | null;
}

export interface DetectRtspResponse {
  status: "online" | "auth_error" | "offline" | "unreachable";
  error: string | null;
  preset_id?: string;
  label?: string;
  main_path?: string;
  substream_path?: string;
  main?: DetectedStreamInfo;
  sub?: DetectedStreamInfo | null;
}

/** A camera TNS already has, seen through its current connection. */
export interface ConfiguredPreviewTarget {
  identifier: string;
}

export interface PreviewTarget {
  host: string;
  port: number;
  path: string;
  username: string;
  password: string;
}

export interface ChannelSource {
  identifier: string;
  name: string;
  channel: number | null;
  source_ip: string | null;
  model: string | null;
  serial: string | null;
  reachable: boolean;
  on_local_subnet: boolean;
}

export interface ChannelSourcesResponse {
  host: string;
  supported: boolean;
  adapter: string | null;
  channels: ChannelSource[];
}

export interface MigrationFailure {
  identifier: string;
  reason: string;
}

export interface MigrateResponse {
  migrated: Array<{
    identifier: string;
    name: string;
    host: string;
    onvif_motion_removed: boolean;
  }>;
  failed: MigrationFailure[];
}

export interface UndoMigrationResponse {
  restored: string[];
  failed: MigrationFailure[];
}

function describeError(error: types.APIErrorResponse): string {
  return error.response?.data?.error ?? error.message;
}

async function invalidateCameraQueries() {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: ["cameras"] }),
    queryClient.invalidateQueries({ queryKey: ["config"] }),
    queryClient.invalidateQueries({ queryKey: ["recording", "settings"] }),
    queryClient.invalidateQueries({ queryKey: ["recording", "playback"] }),
  ]);
}

export async function detectRtsp(
  payload: DetectRtspPayload,
): Promise<DetectRtspResponse> {
  const response = await viseronAPI.post<DetectRtspResponse>(
    "/direct/detect-rtsp",
    payload,
  );
  return response.data;
}

async function addCamerasBulk({
  cameras,
  ...options
}: BulkAddPayload): Promise<BulkAddResponse> {
  const total: BulkAddResponse = { added: [], skipped: [] };
  for (let i = 0; i < cameras.length; i += MAX_CAMERAS_PER_REQUEST) {
    const batch = cameras.slice(i, i + MAX_CAMERAS_PER_REQUEST);
    try {
      // One batch at a time: each one rewrites the same config file.
      // eslint-disable-next-line no-await-in-loop
      const response = await viseronAPI.post<BulkAddResponse>("/direct/bulk", {
        ...options,
        cameras: batch,
      });
      total.added.push(...response.data.added);
      total.skipped.push(...response.data.skipped);
    } catch (error) {
      if (total.added.length === 0 && total.skipped.length === 0) {
        throw error;
      }
      // Earlier batches are already saved, so report this one as skipped.
      const reason = describeError(error as types.APIErrorResponse);
      total.skipped.push(
        ...cameras.slice(i).map(({ identifier, name, host }) => ({
          identifier,
          name,
          host,
          reason,
        })),
      );
      break;
    }
  }
  return total;
}

export const useAddCamerasBulk = () => {
  const toast = useToast();
  return useMutation<BulkAddResponse, types.APIErrorResponse, BulkAddPayload>({
    mutationFn: addCamerasBulk,
    onSuccess: invalidateCameraQueries,
    onError: (error) => {
      toast.error(`Failed to add cameras: ${describeError(error)}`);
    },
  });
};

const previewLimiter = createLimiter(PREVIEWS_IN_FLIGHT);

export const useStreamPreview = (
  target: PreviewTarget | ConfiguredPreviewTarget,
) =>
  useQuery<string | null, types.APIErrorResponse>({
    // The password is left out on purpose: query keys show up in devtools.
    queryKey:
      "identifier" in target
        ? ["direct", "preview", target.identifier]
        : ["direct", "preview", target.host, target.port, target.path],
    queryFn: ({ signal }) =>
      previewLimiter(async () => {
        const response = await viseronAPI.post<{ image: string | null }>(
          "/direct/preview",
          target,
          { signal },
        );
        return response.data.image;
      }),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });

async function fetchChannelSources(
  host: string | null,
): Promise<ChannelSourcesResponse> {
  const response = await viseronAPI.post<ChannelSourcesResponse>(
    "/direct/channel-sources",
    { host },
  );
  return response.data;
}

/** Camera address -> name of the recorder channel that already shows it. */
export const useRecorderCameras = (
  recorderHosts: string[],
): ReadonlyMap<string, string> =>
  useQueries({
    queries: recorderHosts.map((host) => ({
      queryKey: ["direct", "recorder-cameras", host],
      queryFn: () => fetchChannelSources(host),
      staleTime: 60_000,
      retry: false,
    })),
    combine: (results) =>
      new Map(
        results.flatMap(({ data }) =>
          (data?.channels ?? []).flatMap(({ source_ip, name }) =>
            source_ip ? [[source_ip, name] as const] : [],
          ),
        ),
      ),
  });

export const useChannelSources = (host: string | null) =>
  useQuery<ChannelSourcesResponse, types.APIErrorResponse>({
    queryKey: ["direct", "channel-sources", host],
    queryFn: () => fetchChannelSources(host),
    enabled: Boolean(host),
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
  });

export const useMigrateToDirect = () => {
  const toast = useToast();
  return useMutation<
    MigrateResponse,
    types.APIErrorResponse,
    DirectCameraConnection[]
  >({
    mutationFn: async (cameras) => {
      const response = await viseronAPI.post<MigrateResponse>(
        "/direct/migrate",
        { cameras },
      );
      return response.data;
    },
    onSuccess: invalidateCameraQueries,
    onError: (error) => {
      toast.error(`Failed to move cameras: ${describeError(error)}`);
    },
  });
};

export const useUndoMigration = () => {
  const toast = useToast();
  return useMutation<UndoMigrationResponse, types.APIErrorResponse, string[]>({
    mutationFn: async (identifiers) => {
      const response = await viseronAPI.post<UndoMigrationResponse>(
        "/direct/migrate/undo",
        { identifiers },
      );
      return response.data;
    },
    onSuccess: invalidateCameraQueries,
    onError: (error) => {
      toast.error(`Failed to undo: ${describeError(error)}`);
    },
  });
};
