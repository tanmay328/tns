import { Edit, GlobalFilters, TrashCan } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import Grid from "@mui/material/Grid";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import React, { useState } from "react";
import { useShallow } from "zustand/react/shallow";

import { OnvifPtzController } from "components/actions/ptz/OnvifPtzController";
import { useCameraStore } from "components/camera/useCameraStore";
import { CustomFab } from "components/player/CustomControls";
import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import { useAuthContext } from "context/AuthContext";
import {
  fetchCameraCredentials,
  useUpdateCameraCredentials,
} from "lib/api/camera";
import { useDeleteCameraFromRoom, useRooms } from "lib/api/rooms";
import * as types from "lib/types";

interface PlayerMenuProps {
  onMenuOpen: (event: React.MouseEvent<HTMLElement>) => void;
  camera: types.Camera | types.FailedCamera;
}

export function PlayerMenu({ onMenuOpen, camera }: PlayerMenuProps) {
  const { auth, user } = useAuthContext();

  // Determine which PTZ controller to render based on ptz_support
  const renderPtzController = () => {
    if (auth.enabled && user?.role !== "admin") {
      return null;
    }

    if (!("ptz_support" in camera) || !camera.ptz_support) {
      return null;
    }

    // Render PTZ controller based on ptz_support type
    if (camera.ptz_support.startsWith("onvif")) {
      return (
        <OnvifPtzController
          cameraIdentifier={camera.identifier}
          ptzSupport={camera.ptz_support}
        />
      );
    }
    // Future PTZ controller types can be added here
    // if (camera.ptz_support.startsWith("other_ptz_type")) {
    //   return <OtherPtzController cameraIdentifier={camera.identifier} />;
    // }
    return null;
  };

  return (
    <>
      <CustomFab onClick={onMenuOpen} title="Player settings">
        <GlobalFilters />
      </CustomFab>
      {renderPtzController()}
    </>
  );
}

interface PlayerMenuItemsProps {
  camera: types.Camera | types.FailedCamera;
}

export function PlayerMenuItems({ camera }: PlayerMenuItemsProps) {
  const { auth, user } = useAuthContext();
  const isAdmin = !auth.enabled || user?.role === "admin";
  const updateCreds = useUpdateCameraCredentials();
  const deleteCam = useDeleteCameraFromRoom();
  const { data: rooms = [] } = useRooms();
  const [credOpen, setCredOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [credLoading, setCredLoading] = useState(false);
  const [camName, setCamName] = useState(camera.name || camera.identifier);
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [streamPath, setStreamPath] = useState("/");

  const handleConfirmDelete = () => {
    const ownerRoom = rooms.find((r) =>
      r.camera_identifiers.includes(camera.identifier),
    );
    const roomId = ownerRoom?.id || rooms[0]?.id || "main_room";
    deleteCam.mutate(
      {
        roomId,
        cameraIdentifier: camera.identifier,
      },
      {
        onSuccess: () => {
          useCameraStore.getState().removeCamera(camera.identifier);
          setDeleteOpen(false);
        },
      },
    );
  };

  const handleOpenCredentials = async () => {
    setCredOpen(true);
    setCredLoading(true);
    try {
      const data = await fetchCameraCredentials(camera.identifier);
      setCamName(data.name || camera.name || camera.identifier);
      setHost(data.host || "");
      setPort(String(data.port || 554));
      setUsername(data.username || "");
      setPassword(data.password || "");
      setStreamPath(data.path || "/");
    } catch {
      // Allow manual entry even if fetch fails
    } finally {
      setCredLoading(false);
    }
  };

  const handleSaveCredentials = () => {
    if (!host.trim()) return;
    updateCreds.mutate(
      {
        cameraIdentifier: camera.identifier,
        name: camName.trim() || camera.name || camera.identifier,
        host: host.trim(),
        port: parseInt(port, 10) || 554,
        username: username.trim(),
        password: password.trim(),
        path: streamPath.trim() || "/",
      },
      {
        onSuccess: () => setCredOpen(false),
      },
    );
  };

  const {
    mjpegPlayer,
    setMjpegPlayer,
    drawObjects,
    setDrawObjects,
    drawMotion,
    setDrawMotion,
    drawObjectMask,
    setDrawObjectMask,
    drawMotionMask,
    setDrawMotionMask,
    drawZones,
    setDrawZones,
    drawPostProcessorMask,
    setDrawPostProcessorMask,
  } = usePlayerSettingsStore(
    useShallow((state) => ({
      // mjpegPlayer defaults to true if live_stream_available is false, otherwise false
      mjpegPlayer: !camera.live_stream_available
        ? true
        : (state.mjpegPlayerMap[camera.identifier] ?? false),
      setMjpegPlayer: state.setMjpegPlayer,
      drawObjects: state.drawObjectsMap[camera.identifier] ?? false,
      setDrawObjects: state.setDrawObjects,
      drawMotion: state.drawMotionMap[camera.identifier] ?? false,
      setDrawMotion: state.setDrawMotion,
      drawObjectMask: state.drawObjectMaskMap[camera.identifier] ?? false,
      setDrawObjectMask: state.setDrawObjectMask,
      drawMotionMask: state.drawMotionMaskMap[camera.identifier] ?? false,
      setDrawMotionMask: state.setDrawMotionMask,
      drawZones: state.drawZonesMap[camera.identifier] ?? false,
      setDrawZones: state.setDrawZones,
      drawPostProcessorMask:
        state.drawPostProcessorMaskMap[camera.identifier] ?? false,
      setDrawPostProcessorMask: state.setDrawPostProcessorMask,
    })),
  );

  return (
    <>
      {/* Parent MenuItem - Use MJPEG Player */}
      <MenuItem
        onClick={() => {
          setMjpegPlayer(camera.identifier, !mjpegPlayer);
        }}
        disabled={!camera.live_stream_available}
        sx={{
          fontWeight: "bold",
          backgroundColor: mjpegPlayer ? "action.selected" : "transparent",
          minHeight: "auto",
          py: 0,
        }}
      >
        <ListItemIcon>
          <Checkbox checked={mjpegPlayer} />
        </ListItemIcon>
        <ListItemText id="toggle-player-type" primary="Use MJPEG Player" />
      </MenuItem>

      {/* Sub MenuItems - only show when MJPEG Player is enabled */}
      {mjpegPlayer && (
        <>
          <MenuItem
            onClick={() => {
              setDrawObjects(camera.identifier, !drawObjects);
              if (!drawObjects) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawObjects ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawObjects} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-objects" primary="Draw objects" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawMotion(camera.identifier, !drawMotion);
              if (!drawMotion) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawMotion ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawMotion} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-motion" primary="Draw motion" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawObjectMask(camera.identifier, !drawObjectMask);
              if (!drawObjectMask) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawObjectMask ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawObjectMask} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-object-mask" primary="Draw object mask" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawMotionMask(camera.identifier, !drawMotionMask);
              if (!drawMotionMask) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawMotionMask ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawMotionMask} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-motion-mask" primary="Draw motion mask" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawZones(camera.identifier, !drawZones);
              if (!drawZones) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawZones ? "action.hover" : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, mr: 0 }}>
              <Checkbox checked={drawZones} size="small" />
            </ListItemIcon>
            <ListItemText id="draw-zones" primary="Draw zones" />
          </MenuItem>
          <MenuItem
            onClick={() => {
              setDrawPostProcessorMask(
                camera.identifier,
                !drawPostProcessorMask,
              );
              if (!drawPostProcessorMask) {
                setMjpegPlayer(camera.identifier, true);
              }
            }}
            disabled={!mjpegPlayer}
            sx={{
              ml: 3,
              borderLeft: "2px solid",
              borderLeftColor: "divider",
              backgroundColor: drawPostProcessorMask
                ? "action.hover"
                : "transparent",
              minHeight: "auto",
              py: 0,
              pl: 0,
            }}
          >
            <ListItemIcon sx={{ minWidth: 0, ml: 0 }}>
              <Checkbox checked={drawPostProcessorMask} size="small" />
            </ListItemIcon>
            <ListItemText
              id="draw-post-processor-mask"
              primary="Draw post processor mask"
            />
          </MenuItem>
        </>
      )}
      {isAdmin && (
        <>
          <Divider sx={{ my: 0.5 }} />
          <MenuItem
            onClick={handleOpenCredentials}
            sx={{ minHeight: "auto", py: 0.5 }}
          >
            <ListItemIcon>
              <Edit size={16} />
            </ListItemIcon>
            <ListItemText primary="Edit Credentials" />
          </MenuItem>
          <Dialog
            open={credOpen}
            onClose={() => !updateCreds.isPending && setCredOpen(false)}
            maxWidth="xs"
            fullWidth
          >
            <DialogTitle sx={{ fontWeight: 700 }}>
              Edit Camera Credentials
            </DialogTitle>
            <DialogContent>
              {credLoading ? (
                <Stack alignItems="center" sx={{ py: 3 }}>
                  <CircularProgress size={24} />
                </Stack>
              ) : (
                <Stack spacing={2} sx={{ mt: 1 }}>
                  <TextField
                    label="Camera Name"
                    size="small"
                    fullWidth
                    value={camName}
                    onChange={(e) => setCamName(e.target.value)}
                  />
                  <Grid container spacing={1.5}>
                    <Grid size={{ xs: 8 }}>
                      <TextField
                        label="IP / Host"
                        size="small"
                        fullWidth
                        required
                        value={host}
                        onChange={(e) => setHost(e.target.value)}
                      />
                    </Grid>
                    <Grid size={{ xs: 4 }}>
                      <TextField
                        label="Port"
                        size="small"
                        fullWidth
                        value={port}
                        onChange={(e) => setPort(e.target.value)}
                      />
                    </Grid>
                  </Grid>
                  <Grid container spacing={1.5}>
                    <Grid size={{ xs: 6 }}>
                      <TextField
                        label="Username"
                        size="small"
                        fullWidth
                        value={username}
                        onChange={(e) => setUsername(e.target.value)}
                      />
                    </Grid>
                    <Grid size={{ xs: 6 }}>
                      <TextField
                        label="Password"
                        type="password"
                        size="small"
                        fullWidth
                        value={password}
                        onChange={(e) => setPassword(e.target.value)}
                      />
                    </Grid>
                  </Grid>
                  <TextField
                    label="RTSP Stream Path"
                    size="small"
                    fullWidth
                    value={streamPath}
                    onChange={(e) => setStreamPath(e.target.value)}
                  />
                </Stack>
              )}
            </DialogContent>
            <DialogActions sx={{ px: 3, pb: 2 }}>
              <Button
                onClick={() => setCredOpen(false)}
                disabled={updateCreds.isPending}
              >
                Cancel
              </Button>
              <Button
                variant="contained"
                onClick={handleSaveCredentials}
                disabled={credLoading || updateCreds.isPending || !host.trim()}
              >
                {updateCreds.isPending ? "Saving..." : "Save & Reconnect"}
              </Button>
            </DialogActions>
          </Dialog>
          <MenuItem
            onClick={() => setDeleteOpen(true)}
            sx={{ minHeight: "auto", py: 0.5, color: "error.main" }}
          >
            <ListItemIcon sx={{ color: "error.main" }}>
              <TrashCan size={16} />
            </ListItemIcon>
            <ListItemText primary="Remove Camera" />
          </MenuItem>
          <Dialog
            open={deleteOpen}
            onClose={() => !deleteCam.isPending && setDeleteOpen(false)}
            maxWidth="xs"
            fullWidth
          >
            <DialogTitle sx={{ fontWeight: 700 }}>Remove Camera</DialogTitle>
            <DialogContent>
              <Typography variant="body2">
                Are you sure you want to remove{" "}
                <strong>{camera.name || camera.identifier}</strong>? This will
                remove it from the grid, room, and configuration.
              </Typography>
            </DialogContent>
            <DialogActions sx={{ px: 3, pb: 2 }}>
              <Button
                onClick={() => setDeleteOpen(false)}
                disabled={deleteCam.isPending}
              >
                Cancel
              </Button>
              <Button
                variant="contained"
                color="error"
                onClick={handleConfirmDelete}
                disabled={deleteCam.isPending}
              >
                {deleteCam.isPending ? "Removing..." : "Remove"}
              </Button>
            </DialogActions>
          </Dialog>
        </>
      )}
    </>
  );
}
