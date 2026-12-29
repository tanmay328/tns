import { useMutation, useQuery } from "@tanstack/react-query";

import { useToast } from "hooks/UseToast";
import queryClient, { viseronAPI } from "lib/api/client";
import { useInvalidateQueryOnEvent } from "lib/api/utils";
import * as types from "lib/types";

export type AlertKind =
  | "camera_offline"
  | "video_loss"
  | "recorder_failing"
  | "detection_failing"
  | "detection_slow"
  | "ai_not_running"
  | "ai_on_processor"
  | "decoded_by_cpu"
  | "disk_low"
  | "disk_full"
  | "pc_asleep"
  | "pc_on_battery";

export interface SystemAlert {
  id: number;
  kind: AlertKind;
  critical: boolean;
  title: string;
  message: string;
  cameras: string[];
  opened_at: string;
  /** Null while the problem lasts. */
  closed_at: string | null;
}

export type DiskAction = "warn" | "delete_oldest";

export interface AlertSettings {
  offline_after_seconds: number;
  /** Components that alerts are sent to. */
  channels: string[];
  disk_action: DiskAction;
  /** Null when the server chooses how much space should stay free. */
  disk_reserve_gb: number | null;
}

export interface AlertSettingsResponse extends AlertSettings {
  available_channels: string[];
}

const REFRESH_MS = 30_000;
const alertsQueryKey = ["alerts"];
const settingsQueryKey = ["alert_settings"];

export const useAlerts = () => {
  useInvalidateQueryOnEvent([
    { event: "alert/changed", queryKey: alertsQueryKey },
  ]);
  return useQuery<SystemAlert[], types.APIErrorResponse>({
    queryKey: alertsQueryKey,
    queryFn: async () => {
      const response = await viseronAPI.get<{ alerts: SystemAlert[] }>(
        "/alerts",
      );
      return response.data.alerts;
    },
    refetchInterval: REFRESH_MS,
    retry: false,
  });
};

/** For alerts that only tell what happened, so they do not end by themselves. */
export const useDismissAlert = () => {
  const toast = useToast();
  return useMutation<void, types.APIErrorResponse, number>({
    mutationFn: async (id) => {
      await viseronAPI.post(`/alerts/${id}/dismiss`);
    },
    onError: () => {
      toast.error("Failed to dismiss the alert");
    },
    onSettled: () =>
      queryClient.invalidateQueries({ queryKey: alertsQueryKey }),
  });
};

export const useAlertSettings = () =>
  useQuery<AlertSettingsResponse, types.APIErrorResponse>({
    queryKey: settingsQueryKey,
    queryFn: async () => {
      const response =
        await viseronAPI.get<AlertSettingsResponse>("/alerts/settings");
      return response.data;
    },
  });

export const useUpdateAlertSettings = () => {
  const toast = useToast();
  return useMutation<
    AlertSettingsResponse,
    types.APIErrorResponse,
    Partial<AlertSettings>
  >({
    mutationFn: async (body) => {
      const response = await viseronAPI.put<AlertSettingsResponse>(
        "/alerts/settings",
        body,
      );
      return response.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData(settingsQueryKey, data);
      toast.success("Alert settings saved");
    },
    onError: (error) => {
      toast.error(
        error.response?.data?.error ?? "Failed to save the alert settings",
      );
    },
  });
};

export const useSendTestAlert = () => {
  const toast = useToast();
  return useMutation<{ channels: string[] }, types.APIErrorResponse, void>({
    mutationFn: async () => {
      const response = await viseronAPI.post<{ channels: string[] }>(
        "/alerts/test",
      );
      return response.data;
    },
    onSuccess: () => {
      toast.success("Test alert sent. It should arrive within a minute.");
    },
    onError: () => {
      toast.error("Failed to send the test alert");
    },
  });
};
