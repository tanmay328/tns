import { useQuery } from "@tanstack/react-query";

import { viseronAPI } from "lib/api/client";
import type { RecordingQuality } from "lib/api/recordingQuality";

export interface MemoryMetrics {
  total_gb: number;
  used_gb: number;
  available_gb?: number;
  free_gb: number;
  percent: number;
}

export interface HostMetrics {
  cpu_percent: number;
  cpu_count: number;
  memory: MemoryMetrics;
  uptime_seconds: number;
  process_uptime_seconds?: number;
  boot_time?: number;
}

export interface StorageMetrics {
  path: string;
  drive: string;
  total_gb: number;
  free_gb: number;
  used_gb: number;
  percent: number;
  status: "healthy" | "warning" | "critical" | "unknown";
}

export interface ServiceStatus {
  name?: string;
  host?: string;
  port?: number;
  status: "online" | "offline" | "not_configured";
  online?: boolean;
  configured?: boolean;
  external?: boolean;
  latency_ms?: number | null;
}

export interface ServicesMap {
  webserver?: ServiceStatus;
  go2rtc?: ServiceStatus;
  postgresql?: ServiceStatus;
  [key: string]: ServiceStatus | undefined;
}

export interface CameraHealth {
  identifier: string;
  name: string;
  status: "online" | "offline" | "degraded" | "unknown";
  producer_status?: string;
  active_producers: number;
  configured_producers?: number;
  consumers?: number;
  active_consumers: number;
  source_type: string;
  component?: string | null;
  connected?: boolean;
  reconnecting?: boolean;
  view_first_idle?: boolean;
  is_on?: boolean;
  is_recording?: boolean;
  live_stream_available?: boolean;
  decode_mode?: string;
  /** Why the graphics chip can not decode this camera. */
  decode_fault?: string | null;
  /** Recordings keep the spacing of the camera, so late video leaves no gap. */
  records_camera_times?: boolean;
  motion_backend?: string;
  codec?: string | null;
  codecs?: string[];
  width?: number | null;
  height?: number | null;
  fps?: number | null;
  recording_quality?: "ok" | "poor" | "unknown";
  saved_fps?: number | null;
  expected_fps?: number | null;
  receive_mbps?: number | null;
  /** The sub stream is recorded until the network recovers. */
  records_sub_stream?: boolean;
  error?: string | null;
}

export interface CameraSummary {
  total: number;
  online: number;
  offline: number;
  degraded?: number;
  reconnecting?: number;
  total_consumers?: number;
  go2rtc_reachable?: boolean;
  go2rtc_error?: string | null;
}

export interface HardwareTelemetry {
  hwaccel_backend: string;
  ai_accelerator: "cuda" | "openvino" | "cpu" | string;
  cuda_available: boolean;
  openvino_available?: boolean;
  cuda_device_count?: number | null;
  cuda_device_name?: string | null;
  recommended_ai_device?: string | null;
  ai_device_name?: string | null;
  active_frame_readers: number;
}

export interface SystemHealthResponse {
  status: "healthy" | "degraded" | "critical" | "unknown";
  host: HostMetrics;
  storage: StorageMetrics;
  services: ServicesMap;
  hardware?: HardwareTelemetry;
  cameras: CameraHealth[];
  camera_summary: CameraSummary;
  recording_quality?: RecordingQuality;
  timestamp: number;
}

export async function getSystemHealth(): Promise<SystemHealthResponse> {
  const response = await viseronAPI.get<SystemHealthResponse>("system/health");
  return response.data;
}

export const useSystemHealth = (liveRefresh = true, refetchIntervalMs = 2000) =>
  useQuery({
    queryKey: ["system", "health"],
    queryFn: getSystemHealth,
    refetchInterval: liveRefresh ? refetchIntervalMs : false,
  });
