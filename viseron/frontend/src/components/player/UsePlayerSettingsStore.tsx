import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { LiveStreamQualityMode } from "lib/streamUtils";

interface PlayerSettingsState {
  globalStreamQuality: LiveStreamQualityMode;
  setGlobalStreamQuality: (mode: LiveStreamQualityMode) => void;
  streamQualityMap: Record<string, LiveStreamQualityMode | undefined>;
  setStreamQuality: (
    cameraId: string,
    mode: LiveStreamQualityMode | undefined,
  ) => void;
  mjpegPlayerMap: Record<string, boolean>;
  setMjpegPlayer: (cameraId: string, value: boolean) => void;
  drawObjectsMap: Record<string, boolean>;
  setDrawObjects: (cameraId: string, value: boolean) => void;
  drawMotionMap: Record<string, boolean>;
  setDrawMotion: (cameraId: string, value: boolean) => void;
  drawObjectMaskMap: Record<string, boolean>;
  setDrawObjectMask: (cameraId: string, value: boolean) => void;
  drawMotionMaskMap: Record<string, boolean>;
  setDrawMotionMask: (cameraId: string, value: boolean) => void;
  drawZonesMap: Record<string, boolean>;
  setDrawZones: (cameraId: string, value: boolean) => void;
  drawPostProcessorMaskMap: Record<string, boolean>;
  setDrawPostProcessorMask: (cameraId: string, value: boolean) => void;
  flipViewMap: Record<string, boolean>;
  setFlipView: (cameraId: string, value: boolean) => void;
  muteMap: Record<string, boolean>;
  setMute: (cameraId: string, value: boolean) => void;
  // Missing means on: tripwire snapshot pop-ups are a live alert by default.
  tripwirePopupMap: Record<string, boolean>;
  setTripwirePopup: (cameraId: string, value: boolean) => void;
}

/** SD could be chosen until version 1. AUTO takes its place. */
function withoutSdMode(saved: PlayerSettingsState): PlayerSettingsState {
  const isHd = (mode: string | undefined) => mode === "main";
  return {
    ...saved,
    globalStreamQuality: isHd(saved.globalStreamQuality) ? "main" : "auto",
    streamQualityMap: Object.fromEntries(
      Object.entries(saved.streamQualityMap ?? {}).filter(([, mode]) =>
        isHd(mode),
      ),
    ),
  };
}

export const usePlayerSettingsStore = create<PlayerSettingsState>()(
  persist(
    (set) => ({
      globalStreamQuality: "auto",
      setGlobalStreamQuality: (mode) =>
        set(() => ({
          globalStreamQuality: mode,
          streamQualityMap: {},
        })),
      streamQualityMap: {},
      setStreamQuality: (cameraId, mode) =>
        set((state) => {
          const nextMap = { ...state.streamQualityMap };
          if (mode === undefined) {
            delete nextMap[cameraId];
          } else {
            nextMap[cameraId] = mode;
          }
          return { streamQualityMap: nextMap };
        }),
      mjpegPlayerMap: {},
      setMjpegPlayer: (cameraId, value) =>
        set((state) => ({
          mjpegPlayerMap: { ...state.mjpegPlayerMap, [cameraId]: value },
        })),
      drawObjectsMap: {},
      setDrawObjects: (cameraId, value) =>
        set((state) => ({
          drawObjectsMap: { ...state.drawObjectsMap, [cameraId]: value },
        })),
      drawMotionMap: {},
      setDrawMotion: (cameraId, value) =>
        set((state) => ({
          drawMotionMap: { ...state.drawMotionMap, [cameraId]: value },
        })),
      drawObjectMaskMap: {},
      setDrawObjectMask: (cameraId, value) =>
        set((state) => ({
          drawObjectMaskMap: { ...state.drawObjectMaskMap, [cameraId]: value },
        })),
      drawMotionMaskMap: {},
      setDrawMotionMask: (cameraId, value) =>
        set((state) => ({
          drawMotionMaskMap: { ...state.drawMotionMaskMap, [cameraId]: value },
        })),
      drawZonesMap: {},
      setDrawZones: (cameraId, value) =>
        set((state) => ({
          drawZonesMap: { ...state.drawZonesMap, [cameraId]: value },
        })),
      drawPostProcessorMaskMap: {},
      setDrawPostProcessorMask: (cameraId, value) =>
        set((state) => ({
          drawPostProcessorMaskMap: {
            ...state.drawPostProcessorMaskMap,
            [cameraId]: value,
          },
        })),
      flipViewMap: {},
      setFlipView: (cameraId, value) =>
        set((state) => ({
          flipViewMap: { ...state.flipViewMap, [cameraId]: value },
        })),
      muteMap: {},
      setMute: (cameraId, value) =>
        set((state) => ({
          muteMap: { ...state.muteMap, [cameraId]: value },
        })),
      tripwirePopupMap: {},
      setTripwirePopup: (cameraId, value) =>
        set((state) => ({
          tripwirePopupMap: { ...state.tripwirePopupMap, [cameraId]: value },
        })),
    }),
    {
      name: "player-settings-store",
      version: 2,
      migrate: (saved) => withoutSdMode(saved as PlayerSettingsState),
    },
  ),
);
