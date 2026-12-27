import { Undo } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import { useState } from "react";

import { useAuthContext } from "context/AuthContext";
import { useToast } from "hooks/UseToast";
import { useCameraDevices } from "lib/api/cameras";
import { useUndoMigration } from "lib/api/direct";

interface MoveBackButtonProps {
  cameraIdentifier: string;
  cameraName: string;
  sourceType?: "camera" | "nvr";
}

/** Shown on a camera that was moved from its recorder to a direct connection. */
export function MoveBackButton({
  cameraIdentifier,
  cameraName,
  sourceType,
}: MoveBackButtonProps) {
  const { auth, user } = useAuthContext();
  const isAdmin = !auth.enabled || user?.role === "admin";
  const devices = useCameraDevices(isAdmin && sourceType === "camera");
  const moveBack = useUndoMigration();
  const toast = useToast();
  const [open, setOpen] = useState(false);

  const device = devices.data?.find(({ channels }) =>
    channels.some(({ identifier }) => identifier === cameraIdentifier),
  );
  if (!isAdmin || sourceType !== "camera" || !device?.can_move_back) {
    return null;
  }

  const recorder =
    device.migrated_from?.nvr_name || device.migrated_from?.host || "recorder";

  const handleConfirm = () =>
    moveBack.mutate([cameraIdentifier], {
      onSuccess: ({ failed }) => {
        setOpen(false);
        if (failed.length > 0) {
          toast.error(`${cameraName} was not moved: ${failed[0].reason}`);
        } else {
          toast.success(`${cameraName} is back on ${recorder}`);
        }
      },
    });

  return (
    <>
      <Tooltip title="Move back to the recorder">
        <IconButton
          size="small"
          data-testid="move-back-button"
          aria-label={`Move ${cameraName} back to the recorder`}
          sx={{ p: 0.5 }}
          onClick={(event) => {
            event.stopPropagation();
            setOpen(true);
          }}
        >
          <Undo size={18} />
        </IconButton>
      </Tooltip>
      <Dialog
        open={open}
        onClose={() => setOpen(false)}
        maxWidth="xs"
        fullWidth
      >
        <DialogTitle>Move back to the recorder</DialogTitle>
        <DialogContent>
          <DialogContentText>
            <strong>{cameraName}</strong> will stream through {recorder} again
            instead of directly from the camera. Its name, recordings and other
            settings stay the same.
          </DialogContentText>
        </DialogContent>
        <DialogActions>
          <Button onClick={() => setOpen(false)}>Cancel</Button>
          <Button
            variant="contained"
            disabled={moveBack.isPending}
            onClick={handleConfirm}
          >
            {moveBack.isPending ? "Moving..." : "Move back"}
          </Button>
        </DialogActions>
      </Dialog>
    </>
  );
}
