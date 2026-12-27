import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import { viseronAPI } from "lib/api/client";
import { joinNames } from "lib/helpers/cameraNames";
import * as types from "lib/types";

export const MAX_LOCK_REASON = 200;

export interface RecordingLock {
  id: number;
  camera_identifier: string;
  camera_name: string;
  /** Seconds since 1970. */
  start_timestamp: number;
  end_timestamp: number;
  reason: string;
  /** Null when TNS runs without login. */
  locked_by: string | null;
  created_at: string;
  /** Null when it stays locked until somebody unlocks it. */
  expires_at: string | null;
  files: number;
  size_bytes: number;
}

export interface RecordingLocks {
  locks: RecordingLock[];
  /** Null for users who do not see all cameras. */
  size_bytes: number | null;
}

const locksKey = ["locks"];

export const useLocks = (enabled = true) =>
  useQuery<RecordingLocks, types.APIErrorResponse>({
    queryKey: locksKey,
    queryFn: async () => {
      const response = await viseronAPI.get<RecordingLocks>("/locks");
      return response.data;
    },
    enabled,
  });

/** The first lock that touches a period of a camera. */
export function findLock(
  locks: RecordingLock[] | undefined,
  camera_identifier: string,
  start: number,
  end: number,
): RecordingLock | undefined {
  return locks?.find(
    (lock) =>
      lock.camera_identifier === camera_identifier &&
      lock.start_timestamp <= end &&
      lock.end_timestamp >= start,
  );
}

export interface LockParams {
  cameras: Array<{ identifier: string; name: string }>;
  start_timestamp: number;
  end_timestamp: number;
  reason: string;
  expires_at: number | null;
}

const errorText = (error: unknown) => {
  const { response, message } = error as types.APIErrorResponse;
  return response?.data.error ?? message;
};

export const useAddLocks = () => {
  const toast = useToast();
  const queryClient = useQueryClient();
  return useMutation<string[], Error, LockParams>({
    // Every camera on its own, so one without a recording does not stop the others
    mutationFn: async ({ cameras, ...lock }) => {
      const results = await Promise.allSettled(
        cameras.map(({ identifier }) =>
          viseronAPI.post("/locks", { camera_identifier: identifier, ...lock }),
        ),
      );
      const failed = results.flatMap((result) =>
        result.status === "rejected" ? [errorText(result.reason)] : [],
      );
      const locked = cameras
        .filter((_, index) => results[index].status === "fulfilled")
        .map(({ name }) => name);
      if (failed.length > 0) {
        toast.error([...new Set(failed)].join(". "));
      }
      if (locked.length === 0) {
        throw new Error("Nothing was locked");
      }
      return locked;
    },
    onSuccess: (locked) => {
      toast.success(`Locked: ${joinNames(locked)}`);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: locksKey }),
  });
};

export const useDeleteLock = () => {
  const toast = useToast();
  const queryClient = useQueryClient();
  return useMutation<unknown, types.APIErrorResponse, RecordingLock>({
    mutationFn: ({ id }) => viseronAPI.delete(`/locks/${id}`),
    onSuccess: (_, lock) => {
      toast.success(`Unlocked: ${lock.camera_name}`);
    },
    onError: (error) => {
      toast.error(`Failed to unlock: ${errorText(error)}`);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: locksKey }),
  });
};
