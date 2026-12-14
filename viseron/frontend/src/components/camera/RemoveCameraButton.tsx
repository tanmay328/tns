import { TrashCan } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import { useMemo, useState } from "react";

import { useAuthContext } from "context/AuthContext";
import { useCamerasAll, useRemoveCameras } from "lib/api/cameras";

interface RemoveCameraButtonProps {
  cameraIdentifier: string;
  cameraName: string;
  sourceType?: "camera" | "nvr";
}

export function RemoveCameraButton({
  cameraIdentifier,
  cameraName,
  sourceType,
}: RemoveCameraButtonProps) {
  const { auth, user } = useAuthContext();
  const removeCameras = useRemoveCameras();
  const { combinedData } = useCamerasAll();
  const [open, setOpen] = useState(false);
  const [removeAllNvr, setRemoveAllNvr] = useState(false);

  const isNvr = sourceType === "nvr";
  const nvrIdentifiers = useMemo(
    () =>
      Object.values(combinedData)
        .filter((cam) => cam.source_type === "nvr")
        .map((cam) => cam.identifier),
    [combinedData],
  );

  if (auth.enabled && user?.role !== "admin") {
    return null;
  }

  const handleClose = () => {
    setOpen(false);
    setRemoveAllNvr(false);
  };

  const handleConfirm = () => {
    const targets =
      isNvr && removeAllNvr ? nvrIdentifiers : [cameraIdentifier];
    removeCameras.mutate(targets, { onSuccess: handleClose });
  };

  return (
    <>
      <Tooltip title={isNvr ? "Remove NVR / DVR channel" : "Remove camera"}>
        <IconButton
          size="small"
          color="error"
          data-testid="remove-camera-button"
          aria-label={`Remove ${cameraName}`}
          sx={{ ml: "auto" }}
          onClick={(event) => {
            event.stopPropagation();
            setOpen(true);
          }}
        >
          <TrashCan size={18} />
        </IconButton>
      </Tooltip>
      <Dialog open={open} onClose={handleClose} maxWidth="xs" fullWidth>
        <DialogTitle>
          {isNvr ? "Remove NVR / DVR channel" : "Remove camera"}
        </DialogTitle>
        <DialogContent>
          <DialogContentText>
            Remove <strong>{cameraName}</strong> from TNS? Its stream
            configuration is deleted. Existing recordings stay on disk.
          </DialogContentText>
          {isNvr && nvrIdentifiers.length > 1 ? (
            <FormControlLabel
              sx={{ mt: 1 }}
              control={
                <Checkbox
                  checked={removeAllNvr}
                  onChange={(event) => setRemoveAllNvr(event.target.checked)}
                  data-testid="remove-all-nvr-checkbox"
                />
              }
              label={`Remove all ${nvrIdentifiers.length} NVR / DVR channels`}
            />
          ) : null}
        </DialogContent>
        <DialogActions>
          <Button onClick={handleClose}>Cancel</Button>
          <Button
            color="error"
            variant="contained"
            disabled={removeCameras.isPending}
            data-testid="confirm-remove-camera"
            onClick={handleConfirm}
          >
            {removeAllNvr ? "Remove all" : "Remove"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
