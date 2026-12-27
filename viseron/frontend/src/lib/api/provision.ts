import { useMutation, useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

const JOB_POLL_MS = 1500;

export interface ScannedCamera {
  host: string;
  brand: string;
  model: string;
  serial: string;
  mac: string;
  onvif_uuid: string;
  firmware: string;
  netmask: string;
  gateway: string;
  dhcp: boolean;
  http_port: number;
  state: "new" | "ready" | "unknown";
  reachable: boolean;
  address_conflict: boolean;
  can_activate: boolean;
}

export interface MovedCamera {
  identifier: string;
  name: string;
  old_host: string;
  new_host: string;
  model: string;
}

export interface FindMovedResponse {
  moved: MovedCamera[];
  /** Cameras TNS has no serial, MAC or ONVIF ID for. */
  /** Names of the cameras that nothing is known about. */
  unidentified: string[];
}

export type JobItemStatus =
  "pending" | "running" | "ok" | "failed" | "attention";

export interface JobItem {
  key: string;
  name: string;
  host: string;
  status: JobItemStatus;
  message: string;
}

export interface Job {
  id: string;
  kind: string;
  done: boolean;
  items: JobItem[];
}

export type JobRequest =
  | {
      kind: "activate";
      body: {
        cameras: Array<
          Pick<ScannedCamera, "host" | "brand" | "http_port"> & { name: string }
        >;
        password: string;
      };
    }
  | {
      kind: "password";
      body: { identifiers: string[]; new_password: string };
    }
  | {
      kind: "network";
      body: {
        cameras: Array<{ identifier: string; ip: string }>;
        prefix: number;
        gateway: string;
        dns: string;
        allow_other_network: boolean;
      };
    }
  | {
      kind: "time";
      body: {
        identifiers: string[];
        ntp_server: string | null;
        set_timezone: boolean;
      };
    }
  | {
      kind: "adopt";
      body: { cameras: Array<{ identifier: string; host: string }> };
    };

function describeError(error: types.APIErrorResponse): string {
  return error.response?.data?.error ?? error.message;
}

export const useScanCameras = () => {
  const toast = useToast();
  return useMutation<ScannedCamera[], types.APIErrorResponse>({
    mutationFn: async () => {
      const response = await viseronAPI.post<{ cameras: ScannedCamera[] }>(
        "/provision/scan",
        {},
      );
      return response.data.cameras;
    },
    onError: (error) => {
      toast.error(`Search failed: ${describeError(error)}`);
    },
  });
};

export const useFindMovedCameras = () => {
  const toast = useToast();
  return useMutation<FindMovedResponse, types.APIErrorResponse>({
    mutationFn: async () => {
      const response = await viseronAPI.post<FindMovedResponse>(
        "/provision/find-moved",
        {},
      );
      return response.data;
    },
    onError: (error) => {
      toast.error(`Search failed: ${describeError(error)}`);
    },
  });
};

/** Starts a background task on the server and follows it until it ends. */
export const useProvisionJob = () => {
  const toast = useToast();
  const start = useMutation<string, types.APIErrorResponse, JobRequest>({
    mutationFn: async ({ kind, body }) => {
      const response = await viseronAPI.post<{ job_id: string }>(
        `/provision/${kind}`,
        body,
      );
      return response.data.job_id;
    },
    onError: (error) => {
      toast.error(describeError(error));
    },
  });
  const jobId = start.data;
  const { data: job, isError: isLost } = useQuery<Job, types.APIErrorResponse>({
    queryKey: ["provision", "job", jobId],
    queryFn: async () => {
      const response = await viseronAPI.get<Job>(`/provision/jobs/${jobId}`);
      return response.data;
    },
    enabled: Boolean(jobId),
    refetchInterval: (query) => (query.state.data?.done ? false : JOB_POLL_MS),
    gcTime: 0,
  });
  const isDone = Boolean(job?.done);
  useEffect(() => {
    if (isDone) {
      queryClient.invalidateQueries({ queryKey: ["cameras"] });
      queryClient.invalidateQueries({ queryKey: ["config"] });
    }
  }, [isDone]);

  return {
    start: start.mutate,
    reset: start.reset,
    isStarting: start.isPending,
    isStarted: Boolean(jobId),
    isDone,
    /** The server restarted, so the outcome is unknown. */
    isLost,
    items: job?.items ?? [],
  };
};
