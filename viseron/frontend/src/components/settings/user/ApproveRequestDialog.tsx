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

import {
  ROLE_LABELS,
  useApproveAccessRequest,
  useRejectAccessRequest,
} from "lib/api/auth";
import {
  ExtraPermissions,
  type PermissionChoices,
  choicesFromUser,
} from "components/settings/user/ExtraPermissions";
import { useCamerasAll } from "lib/api/cameras";
import { overridesFromChoices } from "lib/permissions";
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
  const [choices, setChoices] = useState<PermissionChoices>(() =>
    choicesFromUser(request.role === "write" ? "write" : "read"),
  );

  const cameraList = Object.values(camerasAll.combinedData);

  const handleCameraChange = (event: SelectChangeEvent<string[]>) => {
    const value = event.target.value as string[];
    if (
      value.includes("<select-all-cameras>") &&
      assignedCameras.length === cameraList.length
    ) {
      setAssignedCameras([]);
      return;
    }

    if (value.includes("<select-all-cameras>")) {
      const allCameraIds = cameraList.map((camera) => camera.identifier);
      setAssignedCameras(allCameraIds);
      return;
    }
    setAssignedCameras(value);
  };

  const handleApprove = () => {
    approveMutation.mutate(
      {
        requestId: request.id,
        role,
        assigned_cameras: assignedCameras.length > 0 ? assignedCameras : null,
        permission_overrides: overridesFromChoices(role, choices),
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
                {ROLE_LABELS[request.role] || request.role}
              </Typography>
            </Stack>
          </Box>

          <Divider />

          {/* Super Admin Override & Role Assignment */}
          <FormControl fullWidth size="small">
            <InputLabel id="approve-granted-role-label">
              Granted Role
            </InputLabel>
            <Select
              labelId="approve-granted-role-label"
              label="Granted Role"
              value={role}
              onChange={(e) => {
                const nextRole = e.target.value as "write" | "read";
                setRole(nextRole);
                setChoices(choicesFromUser(nextRole));
              }}
            >
              <MenuItem value="write">{ROLE_LABELS.write}</MenuItem>
              <MenuItem value="read">{ROLE_LABELS.read}</MenuItem>
            </Select>
          </FormControl>
          <ExtraPermissions userRole={role} choices={choices} onChange={setChoices} />

          {/* Camera Access Permissions */}
          <FormControl fullWidth size="small">
            <InputLabel id="approve-cameras-label">
              {CAMERA_SELECT_LABEL}
            </InputLabel>
            <Select
              labelId="approve-cameras-label"
              multiple
              label={CAMERA_SELECT_LABEL}
              value={assignedCameras}
              onChange={handleCameraChange}
              renderValue={(selected) =>
                selected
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
                    cameraList.length > 0 &&
                    assignedCameras.length === cameraList.length
                  }
                  indeterminate={
                    assignedCameras.length > 0 &&
                    assignedCameras.length < cameraList.length
                  }
                />
                <ListItemText primary="Select All Cameras" />
              </MenuItem>
              {cameraList.map((camera) => (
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
            {approveMutation.isPending
              ? "Activating..."
              : "Approve & Grant Access"}
          </Button>
        </Box>
      </DialogActions>
    </Dialog>
  );
}
