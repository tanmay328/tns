import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { CameraSourceType } from "lib/types";

interface SourceFilterStore {
  sourceFilter: CameraSourceType;
  setSourceFilter: (sourceFilter: CameraSourceType) => void;
  resetSourceFilter: () => void;
}

export const useSourceFilterStore = create<SourceFilterStore>()(
  persist(
    (set) => ({
      sourceFilter: "camera",
      setSourceFilter: (sourceFilter) => set({ sourceFilter }),
      resetSourceFilter: () => set({ sourceFilter: "camera" }),
    }),
    {
      name: "source-filter-store",
      version: 1,
    },
  ),
);

export function getCameraSourceType(
  camera?: { source_type?: CameraSourceType } | null,
): CameraSourceType {
  return camera?.source_type === "nvr" ? "nvr" : "camera";
}

export function filterCamerasBySource<
  T extends Record<string, { source_type?: CameraSourceType }>,
>(
  cameras: T | undefined | null,
  sourceFilter: CameraSourceType,
): Record<string, T[string]> {
  if (!cameras) {
    return {};
  }
  const filtered: Record<string, T[string]> = {};
  Object.entries(cameras).forEach(([identifier, camera]) => {
    if (getCameraSourceType(camera) === sourceFilter) {
      filtered[identifier] = camera as T[string];
    }
  });
  return filtered;
}

export function countCamerasBySource(
  cameras?: Record<string, { source_type?: CameraSourceType }> | null,
  failedCameras?: Record<string, { source_type?: CameraSourceType }> | null,
): { camera: number; nvr: number } {
  const combined = {
    ...(failedCameras ?? {}),
    ...(cameras ?? {}),
  };
  let camera = 0;
  let nvr = 0;
  Object.values(combined).forEach((entry) => {
    if (getCameraSourceType(entry) === "nvr") {
      nvr += 1;
    } else {
      camera += 1;
    }
  });
  return { camera, nvr };
}
