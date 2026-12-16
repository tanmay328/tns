import { useState } from "react";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Button from "@mui/material/Button";
import Typography from "@mui/material/Typography";
import Box from "@mui/material/Box";
import Stack from "@mui/material/Stack";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Alert from "@mui/material/Alert";
import { Checkmark, TrashCan, Video, Time } from "@carbon/icons-react";

import {
  useSaveSeparateRecording,
  useDiscardSeparateRecording,
} from "lib/api/camera";
import * as types from "lib/types";

export interface ManualRecordDialogProps {
  open: boolean;
  camera: types.Camera | types.FailedCamera;
  recordingData: {
    recording_id: number;
    preview_url: string;
    start_time?: string | null;
    end_time?: string | null;
  } | null;
  onClose: () => void;
}

export function ManualRecordDialog({
  open,
  camera,
  recordingData,
  onClose,
}: ManualRecordDialogProps) {
  const saveMutation = useSaveSeparateRecording();
  const discardMutation = useDiscardSeparateRecording();
  const [videoError, setVideoError] = useState(false);

  const isSaving = saveMutation.isPending;
  const isDiscarding = discardMutation.isPending;
  const isBusy = isSaving || isDiscarding;

  const handleSave = async () => {
    if (!recordingData) return;
    try {
      await saveMutation.mutateAsync({
        camera_identifier: camera.identifier,
        recording_id: recordingData.recording_id,
      });
      onClose();
    } catch {
      // Error handled by hook toast
    }
  };

  const handleDiscard = async () => {
    if (!recordingData) return;
    try {
      await discardMutation.mutateAsync({
        camera_identifier: camera.identifier,
        recording_id: recordingData.recording_id,
      });
      onClose();
    } catch {
      // Error handled by hook toast
    }
  };

  return (
    <Dialog
      open={open}
      onClose={isBusy ? undefined : onClose}
      maxWidth="md"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: 3,
          overflow: "hidden",
        },
      }}
    >
      <DialogTitle sx={{ pb: 1, display: "flex", alignItems: "center", justifyContent: "space-between" }}>
        <Stack direction="row" spacing={1.5} alignItems="center">
          <Video size={24} />
          <Typography variant="h6" fontWeight={700}>
            Manual Clip Recorded: {camera.name}
          </Typography>
        </Stack>
        <Chip
          label="Temporary Clip"
          size="small"
          color="warning"
          variant="outlined"
          sx={{ fontWeight: 600 }}
        />
      </DialogTitle>

      <DialogContent dividers sx={{ p: 2 }}>
        <Stack spacing={2}>
          <Typography variant="body2" color="text.secondary">
            Review the captured video below. Click <strong>Save</strong> to move it permanently into the{" "}
            <code>seprate recording</code> folder, or <strong>Discard</strong> to delete it.
          </Typography>

          {recordingData?.preview_url ? (
            <Box
              sx={{
                width: "100%",
                maxHeight: 420,
                backgroundColor: "black",
                borderRadius: 2,
                overflow: "hidden",
                display: "flex",
                justifyContent: "center",
                alignItems: "center",
              }}
            >
              <video
                src={recordingData.preview_url}
                controls
                autoPlay
                playsInline
                onError={() => setVideoError(true)}
                style={{
                  width: "100%",
                  maxHeight: 420,
                  objectFit: "contain",
                }}
              />
            </Box>
          ) : (
            <Alert severity="info">Processing video clip...</Alert>
          )}

          {videoError && (
            <Alert severity="warning">
              Direct video preview could not be loaded in browser. You can still save the clip to the{" "}
              <code>seprate recording</code> folder.
            </Alert>
          )}

          <Stack direction="row" spacing={2} alignItems="center">
            {recordingData?.start_time && (
              <Stack direction="row" spacing={0.5} alignItems="center">
                <Time size={16} />
                <Typography variant="caption" color="text.secondary">
                  Started: {new Date(recordingData.start_time).toLocaleTimeString()}
                </Typography>
              </Stack>
            )}
            <Typography variant="caption" color="text.secondary">
              Camera: {camera.name} ({camera.identifier})
            </Typography>
          </Stack>
        </Stack>
      </DialogContent>

      <DialogActions sx={{ p: 2, gap: 1 }}>
        <Button
          onClick={handleDiscard}
          color="error"
          variant="outlined"
          startIcon={isDiscarding ? <CircularProgress size={16} color="inherit" /> : <TrashCan size={18} />}
          disabled={isBusy}
        >
          Discard Clip
        </Button>
        <Box sx={{ flexGrow: 1 }} />
        <Button
          onClick={handleSave}
          color="success"
          variant="contained"
          startIcon={isSaving ? <CircularProgress size={16} color="inherit" /> : <Checkmark size={18} />}
          disabled={isBusy}
          sx={{
            fontWeight: 700,
            px: 3,
            backgroundColor: "#16a34a",
            "&:hover": { backgroundColor: "#15803d" },
          }}
        >
          Save to Separate Recording
        </Button>
      </DialogActions>
    </Dialog>
  );
}
