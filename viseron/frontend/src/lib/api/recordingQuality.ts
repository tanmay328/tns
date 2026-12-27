import { useQuery } from "@tanstack/react-query";

import { viseronAPI } from "lib/api/client";

export type VideoLossCause =
  | "camera"
  | "camera_or_network"
  | "host"
  | "host_or_network"
  | "network"
  | "wifi_interrupted"
  | "behind_router"
  | "cpu"
  | "saving";

export interface RecordingQuality {
  /** Cameras whose recording could be judged. */
  judged: number;
  /** Identifiers of the cameras that lose video. */
  poor: string[];
  /** Those of them whose video arrives, but is not saved by the server. */
  not_saved?: string[];
  /** Cameras that record their sub stream until the network recovers. */
  on_sub_stream?: string[];
  /** Cameras whose connection breaks, instead of only losing pictures on the way. */
  reconnecting?: string[];
  /** Cameras whose video stops now and then, but nothing of it is lost. */
  late?: string[];
  cause: VideoLossCause | null;
  /** Only sent to administrators, on the health page. */
  hosts?: string[];
}

const REFRESH_MS = 15000;

async function getRecordingQuality(): Promise<RecordingQuality> {
  const response = await viseronAPI.get<RecordingQuality>(
    "system/recording_quality",
  );
  return response.data;
}

const recordingQualityQuery = {
  queryKey: ["system", "recording_quality"],
  queryFn: getRecordingQuality,
  refetchInterval: REFRESH_MS,
  staleTime: REFRESH_MS,
  retry: false,
};

export const useRecordingQuality = () => useQuery(recordingQualityQuery);

/**
 * What is wrong with the recording of one camera. Live view is fine if the server
 * just does not save the video. Null means nothing is known to be wrong.
 */
export type RecordingProblem = "losing" | "not_saved" | "sub_stream" | null;

/** All tiles share one request; a tile only renders again when its answer changes. */
export const useRecordingProblem = (
  cameraIdentifier: string,
): RecordingProblem =>
  useQuery({
    ...recordingQualityQuery,
    select: (quality): RecordingProblem => {
      if (quality.not_saved?.includes(cameraIdentifier)) {
        return "not_saved";
      }
      if (quality.poor?.includes(cameraIdentifier)) {
        return "losing";
      }
      return quality.on_sub_stream?.includes(cameraIdentifier)
        ? "sub_stream"
        : null;
    },
  }).data ?? null;
