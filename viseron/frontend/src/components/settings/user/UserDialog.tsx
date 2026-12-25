import {
  Button,
  Checkbox,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  InputLabel,
  ListItemText,
  MenuItem,
  Select,
  SelectChangeEvent,
  TextField,
} from "@mui/material";
import { useState } from "react";

import ChangePasswordDialog from "components/settings/user/ChangePasswordDialog";
import {
  ExtraPermissions,
  type PermissionChoices,
  choicesFromUser,
} from "components/settings/user/ExtraPermissions";
import { useAuthContext } from "context/AuthContext";
import { ROLE_LABELS, useAuthDelete, useAuthUpdateUser } from "lib/api/auth";
import { useCamerasAll } from "lib/api/cameras";
import { overridesFromChoices } from "lib/permissions";
import * as types from "lib/types";

const CAMERA_SELECT_LABEL = "Cameras - Empty gives access to all cameras";

interface UserDialogProps {
  user: types.AuthUserResponse;
  onClose: () => void;
}

function UserDialog({ user, onClose }: UserDialogProps) {
  const { user: currentUser } = useAuthContext();
  const authUpdateUser = useAuthUpdateUser();
  const authDelete = useAuthDelete();
  const camerasAll = useCamerasAll();

  const [name, setName] = useState(user.name);
  const [username, setUsername] = useState(user.username);
  const [role, setRole] = useState(user.role);
  const [choices, setChoices] = useState<PermissionChoices>(() =>
    choicesFromUser(user.role, user.permission_overrides),
  );
  const [assignedCameras, setAssignedCameras] = useState(
    user.assigned_cameras || [],
  );
  const [isChangePasswordOpen, setIsChangePasswordOpen] = useState(false);

  const handleSave = () => {
    authUpdateUser.mutate(
      {
        id: user.id,
        name,
        username,
        role,
        assigned_cameras: assignedCameras,
        preferences: user.preferences,
        permission_overrides: overridesFromChoices(role, choices),
      },
      {
        onSuccess: () => {
          onClose();
        },
      },
    );
  };

  const handleDeleteUser = () => {
    authDelete.mutate(user, {
      onSuccess: () => {
        onClose();
      },
    });
  };

  const handleOpenChangePassword = () => {
    setIsChangePasswordOpen(true);
  };

  const handleCloseChangePassword = () => {
    setIsChangePasswordOpen(false);
  };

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

  return (
    <>
      <Dialog open onClose={onClose} fullWidth maxWidth="sm">
        <DialogTitle>{name}</DialogTitle>
        <DialogContent>
          <TextField
            margin="dense"
            label="Display Name"
            fullWidth
            value={name}
            onChange={(e) => setName(e.target.value)}
          />
          <TextField
            margin="dense"
            label="Username"
            fullWidth
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
          <FormControl fullWidth margin="dense">
            <InputLabel id="user-dialog-role-label">Role</InputLabel>
            <Select
              labelId="user-dialog-role-label"
              label="Role"
              value={role}
              onChange={(e) => {
                const nextRole = e.target.value as types.AuthUserResponse["role"];
                setRole(nextRole);
                setChoices(choicesFromUser(nextRole));
              }}
            >
              <MenuItem value="admin">{ROLE_LABELS.admin}</MenuItem>
              <MenuItem value="write">{ROLE_LABELS.write}</MenuItem>
              <MenuItem value="read">{ROLE_LABELS.read}</MenuItem>
            </Select>
          </FormControl>
          <ExtraPermissions userRole={role} choices={choices} onChange={setChoices} />
          <FormControl fullWidth margin="dense">
            <InputLabel id="user-dialog-cameras-label">
              {CAMERA_SELECT_LABEL}
            </InputLabel>
            <Select
              labelId="user-dialog-cameras-label"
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
                <ListItemText primary="Select all cameras" />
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
        </DialogContent>
        <DialogActions>
          <Button
            onClick={handleDeleteUser}
            color="error"
            disabled={!!(currentUser && currentUser.username === user.username)}
          >
            Delete User
          </Button>
          <Button onClick={handleOpenChangePassword} color="primary">
            Change Password
          </Button>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            onClick={handleSave}
            variant="contained"
            disabled={authUpdateUser.isPending}
          >
            Save
          </Button>
        </DialogActions>
      </Dialog>
      {isChangePasswordOpen && (
        <ChangePasswordDialog onClose={handleCloseChangePassword} user={user} />
      )}
    </>
  );
}

export default UserDialog;
