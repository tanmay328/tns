import Box from "@mui/material/Box";
import FormControl from "@mui/material/FormControl";
import InputLabel from "@mui/material/InputLabel";
import MenuItem from "@mui/material/MenuItem";
import Select, { SelectChangeEvent } from "@mui/material/Select";
import { memo, useMemo, useState } from "react";
import {
  filterCamerasBySource,
  useSourceFilterStore,
} from "stores/SourceFilterStore";
import { useShallow } from "zustand/react/shallow";

import { useCameraStore } from "components/camera/useCameraStore";
import { useCamerasAll } from "lib/api/cameras";

export const TimelineCameraSelect = memo(() => {
  const camerasAll = useCamerasAll();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const { selectedCameras, selectSingleCamera, selectAllCameras } =
    useCameraStore(
      useShallow((state) => ({
        selectedCameras: state.selectedCameras,
        selectSingleCamera: state.selectSingleCamera,
        selectAllCameras: state.selectAllCameras,
      })),
    );

  const [explicitSingleCamera, setExplicitSingleCamera] = useState<
    string | null
  >(null);

  const visibleCameras = useMemo(
    () =>
      Object.values(
        filterCamerasBySource(camerasAll.combinedData, sourceFilter),
      ),
    [camerasAll.combinedData, sourceFilter],
  );

  const visibleCameraIds = useMemo(
    () => visibleCameras.map((cam) => cam.identifier),
    [visibleCameras],
  );

  const selectedVisibleIds = useMemo(
    () => selectedCameras.filter((id) => visibleCameraIds.includes(id)),
    [selectedCameras, visibleCameraIds],
  );

  const selectedValue = useMemo(() => {
    if (selectedVisibleIds.length === 1) {
      if (visibleCameraIds.length > 1) {
        return selectedVisibleIds[0];
      }
      if (
        visibleCameraIds.length === 1 &&
        explicitSingleCamera === selectedVisibleIds[0]
      ) {
        return selectedVisibleIds[0];
      }
    }
    return "all";
  }, [explicitSingleCamera, selectedVisibleIds, visibleCameraIds.length]);

  const handleChange = (event: SelectChangeEvent<string>) => {
    const nextValue = event.target.value;
    if (nextValue === "all") {
      setExplicitSingleCamera(null);
      selectAllCameras(visibleCameraIds);
    } else {
      setExplicitSingleCamera(nextValue);
      selectSingleCamera(nextValue);
    }
  };

  return (
    <Box
      sx={(theme) => ({
        position: "sticky",
        top: 0,
        zIndex: 110,
        backgroundColor: theme.palette.background.paper,
        borderBottom: 1,
        borderColor: theme.palette.divider,
        px: 1,
        py: 0.75,
        mb: 0.5,
      })}
    >
      <FormControl fullWidth size="small">
        <InputLabel id="timeline-camera-select-label">
          Timeline Camera
        </InputLabel>
        <Select
          labelId="timeline-camera-select-label"
          id="timeline-camera-select"
          label="Timeline Camera"
          value={selectedValue}
          onChange={handleChange}
          data-testid="timeline-camera-select"
          inputProps={{ "aria-label": "Timeline Camera" }}
        >
          <MenuItem value="all">All Cameras</MenuItem>
          {visibleCameras.map((cam) => (
            <MenuItem key={cam.identifier} value={cam.identifier}>
              {cam.name}
            </MenuItem>
          ))}
        </Select>
      </FormControl>
    </Box>
  );
});
