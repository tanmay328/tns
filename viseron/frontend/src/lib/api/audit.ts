import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import { viseronAPI } from "lib/api/client";
import * as types from "lib/types";

export const AUDIT_ACTIONS = {
  sign_in: "Sign-ins",
  watch: "Watched recordings",
  download: "Downloads",
  delete: "Deletions",
  lock: "Locks",
  camera: "Cameras",
  user: "Users",
  settings: "Settings",
  system: "System",
} as const;
export type AuditAction = keyof typeof AUDIT_ACTIONS;

export const AUDIT_RESULTS = {
  ok: "Done",
  refused: "Refused",
  failed: "Failed",
} as const;
export type AuditResult = keyof typeof AUDIT_RESULTS;

export interface AuditEntry {
  id: number;
  created_at: string;
  /** Null when nobody was signed in. */
  user_name: string | null;
  user_role: string | null;
  address: string | null;
  /** What a proxy says. Anybody can claim that. */
  forwarded_for: string | null;
  action: AuditAction;
  description: string;
  target: string;
  cameras: string[];
  result: AuditResult;
}

export interface AuditFilters {
  user?: string;
  action?: string;
  camera?: string;
  result?: string;
  /** Seconds since 1970. */
  from?: number;
}

interface AuditPage {
  entries: AuditEntry[];
  has_more: boolean;
}

export const useAuditLog = (filters: AuditFilters) =>
  useInfiniteQuery<AuditPage, types.APIErrorResponse>({
    queryKey: ["audit", "entries", filters],
    queryFn: async ({ pageParam }) => {
      const response = await viseronAPI.get<AuditPage>("/audit", {
        params: { ...filters, before_id: pageParam },
      });
      return response.data;
    },
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) =>
      page.has_more ? page.entries[page.entries.length - 1].id : undefined,
    // What was just done should be there
    staleTime: 0,
  });

export const useAuditUsers = () =>
  useQuery<string[], types.APIErrorResponse>({
    queryKey: ["audit", "users"],
    queryFn: async () => {
      const response = await viseronAPI.get<{ users: string[] }>(
        "/audit/users",
      );
      return response.data.users;
    },
  });

const settingsKey = ["audit", "settings"];

export const useAuditSettings = () =>
  useQuery<{ keep_days: number }, types.APIErrorResponse>({
    queryKey: settingsKey,
    queryFn: async () => {
      const response = await viseronAPI.get<{ keep_days: number }>(
        "/audit/settings",
      );
      return response.data;
    },
  });

export const useUpdateAuditSettings = () => {
  const toast = useToast();
  const queryClient = useQueryClient();
  return useMutation<{ keep_days: number }, types.APIErrorResponse, number>({
    mutationFn: async (keep_days) => {
      const response = await viseronAPI.put<{ keep_days: number }>(
        "/audit/settings",
        { keep_days },
      );
      return response.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(settingsKey, data);
      toast.success("Saved");
    },
    onError: () => {
      toast.error("Failed to save the setting");
    },
  });
};

export const useExportAuditLog = () => {
  const toast = useToast();
  return useMutation<void, types.APIErrorResponse, AuditFilters>({
    mutationFn: async (filters) => {
      const response = await viseronAPI.get<Blob>("/audit/export", {
        params: filters,
        responseType: "blob",
      });
      const url = window.URL.createObjectURL(response.data);
      const link = document.createElement("a");
      link.href = url;
      link.download = "tns-activity-log.csv";
      link.click();
      window.URL.revokeObjectURL(url);
    },
    onError: () => {
      toast.error("Failed to download the activity log");
    },
  });
};
