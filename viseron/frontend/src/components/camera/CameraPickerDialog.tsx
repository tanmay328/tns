import { Video } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useMemo } from "react";
import {
  filterCamerasBySource,
  useSourceFilterStore,
} from "stores/SourceFilterStore";

import { CameraPickerGrid } from "components/camera/CameraPickerGrid";
import { useCameraStore } from "components/camera/useCameraStore";
import { useCamerasAll } from "lib/api/cameras";

type CameraPickerDialogProps = {
  open: boolean;
  setOpen: (open: boolean) => void;
};
export function CameraPickerDialog({ open, setOpen }: CameraPickerDialogProps) {
  const { cameras, selectVisibleCameras, deselectVisibleCameras } =
    useCameraStore();
  const camerasAll = useCamerasAll();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);

  const visibleCameras = useMemo(
    () => filterCamerasBySource(camerasAll.combinedData, sourceFilter),
    [camerasAll.combinedData, sourceFilter],
  );
  const visibleCameraIds = useMemo(
    () => Object.keys(visibleCameras).sort(),
    [visibleCameras],
  );
  const selectedVisibleCount = visibleCameraIds.filter((id) =>
    Boolean(cameras[id]),
  ).length;
  const allVisibleSelected =
    visibleCameraIds.length > 0 &&
    selectedVisibleCount === visibleCameraIds.length;

  const handleClose = () => {
    setOpen(false);
  };

  return (
    <Dialog
      fullWidth
      maxWidth={false}
      open={open}
      onClose={handleClose}
      disablePortal={false}
      container={() => document.body}
      style={{ zIndex: 9001 }}
      BackdropProps={{
        style: { zIndex: 9001 },
      }}
      PaperProps={{
        style: { zIndex: 9002, position: "relative" },
      }}
    >
      <DialogTitle>
        <Stack
          direction="row"
          alignItems="center"
          justifyContent="space-between"
          spacing={1}
        >
          <Stack direction="row" alignItems="center" spacing={1}>
            <Video size={24} />
            <Typography variant="h6">Select Cameras</Typography>
          </Stack>
          {visibleCameraIds.length > 0 && (
            <Chip
              size="small"
              color={selectedVisibleCount > 0 ? "primary" : "default"}
              label={`${selectedVisibleCount} / ${visibleCameraIds.length} selected`}
            />
          )}
        </Stack>
      </DialogTitle>
      <DialogContent onClick={handleClose}>
        <CameraPickerGrid
          visibleCameras={visibleCameras}
          visibleCameraIds={visibleCameraIds}
        />
      </DialogContent>
      <DialogActions>
        <Button
          disabled={visibleCameraIds.length === 0 || allVisibleSelected}
          onClick={() => selectVisibleCameras(visibleCameraIds)}
        >
          Select All
        </Button>
        <Button
          disabled={selectedVisibleCount === 0}
          onClick={() => deselectVisibleCameras(visibleCameraIds)}
        >
          Deselect All
        </Button>
        <Button onClick={handleClose}>Close</Button>
      </DialogActions>
    </Dialog>
  );
}
