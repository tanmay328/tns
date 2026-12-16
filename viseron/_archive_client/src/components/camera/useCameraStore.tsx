import { useEffect, useMemo } from "react";
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { useCameras, useCamerasFailed } from "lib/api/cameras";
import * as types from "lib/types";

type Cameras = {
  [key: string]: boolean;
};
interface CameraState {
  cameras: Cameras;
  selectedCameras: string[];
  toggleCamera: (cameraIdentifier: string) => void;
  selectSingleCamera: (cameraIdentifier: string) => void;
  clearSelectedCameras: () => void;
  selectionOrder: string[];
  setSelectedCameras: (cameras: string[]) => void;
  setSelectionOrder: (order: string[]) => void;
  swapCameraPositions: (sourceId: string, targetId: string) => void;
  ensureCameraSelected: (cameraIdentifier: string) => void;
  removeCamera: (cameraIdentifier: string) => void;
}

export const useCameraStore = create<CameraState>()(
  persist(
    (set) => ({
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
          return {
            cameras: newCameras,
            selectedCameras: [cameraIdentifier],
            selectionOrder: [cameraIdentifier],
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
      ensureCameraSelected: (cameraIdentifier) => {
        set((state) => {
          const newCameras = { ...state.cameras, [cameraIdentifier]: true };
          const newSelectionOrder = state.selectionOrder.includes(
            cameraIdentifier,
          )
            ? state.selectionOrder
            : [...state.selectionOrder, cameraIdentifier];
          return {
            cameras: newCameras,
            selectedCameras: Object.entries(newCameras)
              .filter(([_key, value]) => value)
              .map(([key]) => key),
            selectionOrder: newSelectionOrder,
          };
        });
      },
      removeCamera: (cameraIdentifier) => {
        set((state) => {
          const newCameras = { ...state.cameras };
          delete newCameras[cameraIdentifier];
          return {
            cameras: newCameras,
            selectedCameras: state.selectedCameras.filter(
              (id) => id !== cameraIdentifier,
            ),
            selectionOrder: state.selectionOrder.filter(
              (id) => id !== cameraIdentifier,
            ),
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

  const { cameras, selectedCameras, selectionOrder } = useCameraStore();

  // Auto-register any newly added cameras into the store so they appear immediately
  useEffect(() => {
    const availableKeys = Object.keys(cameraData);
    if (availableKeys.length === 0) return;

    const store = useCameraStore.getState();
    const newCameras = { ...store.cameras };
    let hasChanges = false;
    const newSelectionOrder = [...store.selectionOrder];

    availableKeys.forEach((key) => {
      if (store.cameras[key] === undefined) {
        newCameras[key] = true;
        if (!newSelectionOrder.includes(key)) {
          newSelectionOrder.push(key);
        }
        hasChanges = true;
      }
    });

    if (hasChanges) {
      useCameraStore.setState({
        cameras: newCameras,
        selectedCameras: Object.entries(newCameras)
          .filter(([_k, v]) => v)
          .map(([k]) => k),
        selectionOrder: newSelectionOrder,
      });
    }
  }, [cameraData]);

  return useMemo(() => {
    // Return cameras ordered by selection order
    const orderedCameras: types.CamerasOrFailedCameras = {};

    // 1. Add cameras in selection order
    selectionOrder.forEach((cameraId) => {
      if (selectedCameras.includes(cameraId) && cameraData[cameraId]) {
        orderedCameras[cameraId] = cameraData[cameraId];
      }
    });

    // 2. Also include any camera in cameraData that hasn't been explicitly unchecked
    Object.keys(cameraData).forEach((cameraId) => {
      if (!orderedCameras[cameraId] && cameras[cameraId] !== false) {
        orderedCameras[cameraId] = cameraData[cameraId];
      }
    });

    return orderedCameras;
  }, [cameraData, cameras, selectedCameras, selectionOrder]);
};
