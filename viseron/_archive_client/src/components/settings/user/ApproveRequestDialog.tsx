import { CheckmarkOutline, TrashCan } from "@carbon/icons-react";
import {
  Box,
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  Divider,
  FormControl,
  InputLabel,
  ListItemText,
  MenuItem,
  Select,
  SelectChangeEvent,
  Stack,
  Typography,
} from "@mui/material";
import { useState } from "react";

import { useApproveAccessRequest, useRejectAccessRequest } from "lib/api/auth";
import { useCamerasAll } from "lib/api/cameras";
import * as types from "lib/types";

const CAMERA_SELECT_LABEL = "Cameras - Empty gives access to all cameras";

interface ApproveRequestDialogProps {
  request: types.AccessRequest;
  onClose: () => void;
}

export function ApproveRequestDialog({
  request,
  onClose,
}: ApproveRequestDialogProps) {
  const approveMutation = useApproveAccessRequest();
  const rejectMutation = useRejectAccessRequest();
  const camerasAll = useCamerasAll();

  const [role, setRole] = useState<"write" | "read">(
    request.role === "write" ? "write" : "read",
  );
  const [assignedCameras, setAssignedCameras] = useState<string[]>([]);

  const handleCameraChange = (event: SelectChangeEvent<string[]>) => {
    if (
      event.target.value.includes("<select-all-cameras>") &&
      assignedCameras.length === Object.keys(camerasAll.combinedData).length
    ) {
      setAssignedCameras([]);
      return;
    }

    if (event.target.value.includes("<select-all-cameras>")) {
      const allCameraIds = Object.values(camerasAll.combinedData).map(
        (camera) => camera.identifier,
      );
      setAssignedCameras(allCameraIds);
      return;
    }
    setAssignedCameras(event.target.value as string[]);
  };

  const handleApprove = () => {
    approveMutation.mutate(
      {
        requestId: request.id,
        role,
        assigned_cameras: assignedCameras.length > 0 ? assignedCameras : null,
      },
      {
        onSuccess: () => {
          onClose();
        },
      },
    );
  };

  const handleReject = () => {
    rejectMutation.mutate(request.id, {
      onSuccess: () => {
        onClose();
      },
    });
  };

  return (
    <Dialog open onClose={onClose} fullWidth maxWidth="sm">
      <DialogTitle sx={{ fontWeight: 700 }}>
        Review Access Request: {request.name}
      </DialogTitle>
      <DialogContent dividers>
        <Stack spacing={2.5}>
          {/* User Submitted Metadata */}
          <Box
            sx={{
              p: 2,
              borderRadius: 2,
              backgroundColor: "background.default",
              border: "1px solid",
              borderColor: "divider",
            }}
          >
            <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 1 }}>
              Applicant Information
            </Typography>
            <Stack spacing={0.5}>
              <Typography variant="body2">
                <strong>Username:</strong> @{request.username}
              </Typography>
              <Typography variant="body2">
                <strong>Display Name:</strong> {request.name}
              </Typography>
              <Typography variant="body2">
                <strong>Email:</strong> {request.email || "Not specified"}
              </Typography>
              <Typography variant="body2">
                <strong>Phone:</strong> {request.phone || "Not specified"}
              </Typography>
              <Typography variant="body2">
                <strong>Requested Role:</strong>{" "}
                {request.role === "write"
                  ? "Live View + Playback"
                  : "Live View"}
              </Typography>
            </Stack>
          </Box>

          <Divider />

          {/* Super Admin Override & Role Assignment */}
          <FormControl fullWidth size="small">
            <InputLabel>Granted Role</InputLabel>
            <Select
              label="Granted Role"
              value={role}
              onChange={(e) =>
                setRole(e.target.value as "write" | "read")
              }
            >
              <MenuItem value="write">Live View + Playback</MenuItem>
              <MenuItem value="read">Live View Only</MenuItem>
            </Select>
          </FormControl>

          {/* Camera Access Permissions */}
          <FormControl fullWidth size="small">
            <InputLabel>{CAMERA_SELECT_LABEL}</InputLabel>
            <Select
              multiple
              label={CAMERA_SELECT_LABEL}
              value={assignedCameras}
              onChange={handleCameraChange}
              renderValue={(selected) =>
                (selected as string[])
                  .map(
                    (cameraId) =>
                      camerasAll.combinedData[cameraId]?.name || cameraId,
                  )
                  .join(", ")
              }
            >
              <MenuItem value="<select-all-cameras>">
                <Checkbox
                  checked={
                    assignedCameras.length ===
                    Object.keys(camerasAll.combinedData).length
                  }
                  indeterminate={
                    assignedCameras.length > 0 &&
                    assignedCameras.length <
                      Object.keys(camerasAll.combinedData).length
                  }
                />
                <ListItemText primary="Select All Cameras" />
              </MenuItem>
              {Object.values(camerasAll.combinedData).map((camera) => (
                <MenuItem key={camera.identifier} value={camera.identifier}>
                  <Checkbox
                    checked={assignedCameras.includes(camera.identifier)}
                  />
                  <ListItemText primary={camera.name} />
                </MenuItem>
              ))}
            </Select>
          </FormControl>
        </Stack>
      </DialogContent>

      <DialogActions sx={{ px: 3, py: 2, justifyContent: "space-between" }}>
        <Button
          color="error"
          variant="outlined"
          startIcon={<TrashCan size={16} />}
          onClick={handleReject}
          disabled={rejectMutation.isPending || approveMutation.isPending}
        >
          Reject Request
        </Button>

        <Box sx={{ display: "flex", gap: 1.5 }}>
          <Button onClick={onClose} color="inherit">
            Cancel
          </Button>
          <Button
            variant="contained"
            color="success"
            startIcon={<CheckmarkOutline size={16} />}
            onClick={handleApprove}
            disabled={approveMutation.isPending || rejectMutation.isPending}
          >
            {approveMutation.isPending ? "Activating..." : "Approve & Grant Access"}
          </Button>
        </Box>
      </DialogActions>
    </Dialog>
  );
}
