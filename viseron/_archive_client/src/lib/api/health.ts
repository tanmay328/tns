import { useQuery } from "@tanstack/react-query";

import { viseronAPI } from "lib/api/client";

// ─── Types ───────────────────────────────────────────────────────────────────

export interface MemoryMetrics {
  total_gb: number;
  used_gb: number;
  free_gb: number;
  percent: number;
}

export interface HostMetrics {
  cpu_percent: number;
  cpu_count: number;
  memory: MemoryMetrics;
  uptime_seconds: number;
  process_uptime_seconds?: number;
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
  status: "online" | "offline";
  latency_ms?: number;
}

export interface ServicesMap {
  gateway: ServiceStatus;
  viseron: ServiceStatus;
  go2rtc: ServiceStatus;
  postgresql: ServiceStatus;
  [key: string]: ServiceStatus;
}

export interface CameraHealth {
  identifier: string;
  name: string;
  status: "online" | "offline" | "unknown";
  active_producers: number;
  active_consumers: number;
  source_type: string;
  codec?: string;
  width?: number;
  height?: number;
  fps?: number;
}

export interface CameraSummary {
  total: number;
  online: number;
  offline: number;
}

export interface SystemHealthResponse {
  status: "healthy" | "degraded" | "critical" | "unknown";
  host: HostMetrics;
  storage: StorageMetrics;
  services: ServicesMap;
  cameras: CameraHealth[];
  camera_summary: CameraSummary;
  timestamp: number;
}

// ─── API Function ─────────────────────────────────────────────────────────────

async function getSystemHealth(): Promise<SystemHealthResponse> {
  const response = await viseronAPI.get<SystemHealthResponse>("system/health");
  return response.data;
}

// ─── React Query Hook ─────────────────────────────────────────────────────────

export const useSystemHealth = (liveRefresh = true) =>
  useQuery({
    queryKey: ["system", "health"],
    queryFn: getSystemHealth,
    refetchInterval: liveRefresh ? 0.5 : false, // live continuous refresh (0.5 ms) when enabled
  });
