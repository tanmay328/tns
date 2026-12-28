import { useMemo } from "react";
import {
  matchesSourceFilter,
  useSourceFilterStore,
} from "stores/SourceFilterStore";
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { useCameras, useCamerasFailed } from "lib/api/cameras";
import { isRestarting, lastSeenCamera } from "lib/lastSeenCameras";
import * as types from "lib/types";

type Cameras = {
  [key: string]: boolean;
};
interface CameraState {
  cameras: Cameras;
  selectedCameras: string[];
  toggleCamera: (cameraIdentifier: string) => void;
  selectSingleCamera: (cameraIdentifier: string) => void;
  selectAllCameras: (cameraIdentifiers: string[]) => void;
  clearSelectedCameras: () => void;
  selectVisibleCameras: (visibleIds: string[]) => void;
  deselectVisibleCameras: (visibleIds: string[]) => void;
  selectionOrder: string[];
  setSelectedCameras: (cameras: string[]) => void;
  setSelectionOrder: (order: string[]) => void;
  swapCameraPositions: (sourceId: string, targetId: string) => void;
}

export const useCameraStore = create<CameraState>()(
  persist(
    (set, get) => ({
      cameras: {},
      selectedCameras: [],
      toggleCamera: (cameraIdentifier) => {
        set((state) => {
          const newCameras = { ...state.cameras };
          newCameras[cameraIdentifier] = !newCameras[cameraIdentifier];
          let newSelectionOrder = [...state.selectionOrder];
          if (newCameras[cameraIdentifier]) {
            newSelectionOrder.push(cameraIdentifier);
          } else {
            newSelectionOrder = newSelectionOrder.filter(
              (id) => id !== cameraIdentifier,
            );
          }
          return {
            cameras: newCameras,
            selectedCameras: Object.entries(newCameras)
              .filter(([_key, value]) => value)
              .map(([key]) => key),
            selectionOrder: newSelectionOrder,
          };
        });
      },
      selectSingleCamera: (cameraIdentifier) => {
        set((state) => {
          const newCameras = { ...state.cameras };
          Object.keys(newCameras).forEach((key) => {
            newCameras[key] = key === cameraIdentifier;
          });
          newCameras[cameraIdentifier] = true;
          return {
            cameras: newCameras,
            selectedCameras: [cameraIdentifier],
            selectionOrder: [cameraIdentifier],
          };
        });
      },
      selectAllCameras: (cameraIdentifiers) => {
        set((state) => {
          const newCameras = { ...state.cameras };
          Object.keys(newCameras).forEach((key) => {
            newCameras[key] = false;
          });
          cameraIdentifiers.forEach((cameraId) => {
            newCameras[cameraId] = true;
          });
          return {
            cameras: newCameras,
            selectedCameras: [...cameraIdentifiers],
            selectionOrder: [...cameraIdentifiers],
          };
        });
      },
      clearSelectedCameras: () => {
        set((state) => {
          const newCameras = { ...state.cameras };
          Object.keys(newCameras).forEach((key) => {
            newCameras[key] = false;
          });
          return {
            cameras: newCameras,
            selectedCameras: [],
            selectionOrder: [],
          };
        });
      },
      selectVisibleCameras: (visibleIds) => {
        const { selectionOrder, selectedCameras, selectAllCameras } = get();
        const kept = selectionOrder.filter((id) =>
          selectedCameras.includes(id),
        );
        selectAllCameras([
          ...kept,
          ...visibleIds.filter((id) => !kept.includes(id)),
        ]);
      },
      deselectVisibleCameras: (visibleIds) => {
        const { selectionOrder, selectedCameras, selectAllCameras } = get();
        selectAllCameras(
          selectionOrder.filter(
            (id) => selectedCameras.includes(id) && !visibleIds.includes(id),
          ),
        );
      },
      selectionOrder: [],
      setSelectedCameras: (cameras) => {
        set((state) => {
          const newCameras = { ...state.cameras };
          // Clear all cameras first
          Object.keys(newCameras).forEach((key) => {
            newCameras[key] = false;
          });
          // Set selected cameras
          cameras.forEach((cameraId) => {
            newCameras[cameraId] = true;
          });
          return {
            cameras: newCameras,
            selectedCameras: cameras,
          };
        });
      },
      setSelectionOrder: (order) => {
        set({ selectionOrder: order });
      },
      swapCameraPositions: (sourceId, targetId) => {
        set((state) => {
          const newSelectionOrder = [...state.selectionOrder];
          const sourceIndex = newSelectionOrder.indexOf(sourceId);
          const targetIndex = newSelectionOrder.indexOf(targetId);

          if (sourceIndex !== -1 && targetIndex !== -1) {
            // Swap positions in selection order
            [newSelectionOrder[sourceIndex], newSelectionOrder[targetIndex]] = [
              newSelectionOrder[targetIndex],
              newSelectionOrder[sourceIndex],
            ];
          }

          return {
            selectionOrder: newSelectionOrder,
          };
        });
      },
    }),
    { name: "camera-store" },
  ),
);

export const useFilteredCameras = () => {
  const camerasQuery = useCameras({});
  const failedCamerasQuery = useCamerasFailed({});
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);

  // Combine the two queries into one object
  const cameraData: types.CamerasOrFailedCameras = useMemo(() => {
    if (!camerasQuery.data && !failedCamerasQuery.data) {
      return {};
    }
    return {
      ...camerasQuery.data,
      ...failedCamerasQuery.data,
    };
  }, [camerasQuery.data, failedCamerasQuery.data]);

  const { selectedCameras, selectionOrder } = useCameraStore();
  const answeredAt = camerasQuery.dataUpdatedAt;
  const restarting = selectionOrder
    .filter((id) => !cameraData[id] && isRestarting(id, answeredAt))
    .join();
  return useMemo(() => {
    const restartingIds = restarting.split(",");
    // Return cameras ordered by selection order and matching the active source filter
    const orderedCameras: types.CamerasOrFailedCameras = {};

    // Add cameras in selection order
    selectionOrder.forEach((cameraId) => {
      const camera =
        cameraData[cameraId] ??
        (restartingIds.includes(cameraId) ? lastSeenCamera(cameraId) : null);
      if (
        selectedCameras.includes(cameraId) &&
        camera &&
        matchesSourceFilter(camera, sourceFilter)
      ) {
        orderedCameras[cameraId] = camera;
      }
    });

    return orderedCameras;
  }, [cameraData, restarting, selectedCameras, selectionOrder, sourceFilter]);
};
