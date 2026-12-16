import Box from "@mui/material/Box";
import Chip from "@mui/material/Chip";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useMemo } from "react";
import {
  filterCamerasBySource,
  useSourceFilterStore,
} from "stores/SourceFilterStore";

import { CameraCard } from "components/camera/CameraCard";
import {
  useCameraStore,
  useFilteredCameras,
} from "components/camera/useCameraStore";
import { useCamerasAll } from "lib/api/cameras";
import * as types from "lib/types";

type CameraPickerGridProps = {
  visibleCameras?: types.CamerasOrFailedCameras;
  visibleCameraIds?: string[];
};

export function CameraPickerGrid({
  visibleCameras: propVisibleCameras,
  visibleCameraIds: propVisibleCameraIds,
}: CameraPickerGridProps = {}) {
  const theme = useTheme();
  const { toggleCamera, selectionOrder } = useCameraStore();
  const camerasAll = useCamerasAll();
  const filteredCameras = useFilteredCameras();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);

  const visibleCameras = useMemo(
    () =>
      propVisibleCameras ??
      filterCamerasBySource(camerasAll.combinedData, sourceFilter),
    [propVisibleCameras, camerasAll.combinedData, sourceFilter],
  );

  const handleCameraClick = (
    event: React.MouseEvent<HTMLButtonElement, MouseEvent>,
    camera: types.Camera | types.FailedCamera,
  ) => {
    event.preventDefault();
    event.stopPropagation();
    toggleCamera(camera.identifier);
  };

  const getSelectionOrder = (cameraIdentifier: string): number | null => {
    const index = selectionOrder.indexOf(cameraIdentifier);
    return index !== -1 ? index + 1 : null;
  };

  const visibleCameraIds = useMemo(
    () => propVisibleCameraIds ?? Object.keys(visibleCameras).sort(),
    [propVisibleCameraIds, visibleCameras],
  );

  if (visibleCameraIds.length === 0) {
    return (
      <Box sx={{ py: 4, textAlign: "center" }}>
        <Typography variant="body1" color="text.secondary">
          {sourceFilter === "nvr"
            ? "No NVR / DVR channels configured"
            : "No standalone cameras configured"}
        </Typography>
      </Box>
    );
  }

  return (
    <Grid container spacing={0.5}>
      {visibleCameraIds.map((camera_identifier) => {
        const selectionNumber = getSelectionOrder(camera_identifier);
        const isSelected =
          filteredCameras &&
          Object.keys(filteredCameras).includes(camera_identifier);

        return (
          <Grow in appear key={camera_identifier}>
            <Grid
              key={camera_identifier}
              size={{
                xs: 6,
                sm: 6,
                md: 3,
                lg: 3,
                xl: 3,
              }}
            >
              <Box sx={{ position: "relative", width: "100%", height: "100%" }}>
                <CameraCard
                  camera_identifier={camera_identifier}
                  buttons={false}
                  onClick={(
                    event: React.MouseEvent<HTMLButtonElement, MouseEvent>,
                  ) =>
                    handleCameraClick(event, visibleCameras[camera_identifier])
                  }
                  border={
                    isSelected
                      ? `2px solid ${theme.palette.primary[400]}`
                      : "2px solid transparent"
                  }
                />
                {isSelected && selectionNumber && (
                  <Chip
                    label={selectionNumber}
                    color="primary"
                    size="small"
                    sx={{
                      position: "absolute",
                      bottom: 8,
                      right: 8,
                      minWidth: 24,
                      height: 24,
                      fontSize: "0.875rem",
                      fontWeight: "bold",
                      zIndex: 2,
                      "& .MuiChip-label": {
                        padding: "0 6px",
                      },
                    }}
                  />
                )}
              </Box>
            </Grid>
          </Grow>
        );
      })}
    </Grid>
  );
}
