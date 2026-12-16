import { useState, useMemo } from "react";
import { useParams, Link as RouterLink } from "react-router-dom";
import Box from "@mui/material/Box";
import Container from "@mui/material/Container";
import Typography from "@mui/material/Typography";
import Button from "@mui/material/Button";
import IconButton from "@mui/material/IconButton";
import Chip from "@mui/material/Chip";
import Grid from "@mui/material/Grid";
import Card from "@mui/material/Card";
import TextField from "@mui/material/TextField";
import Dialog from "@mui/material/Dialog";
import DialogTitle from "@mui/material/DialogTitle";
import DialogContent from "@mui/material/DialogContent";
import DialogActions from "@mui/material/DialogActions";
import Stack from "@mui/material/Stack";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import {
  Add,
  ArrowLeft,
  Camera as CameraIcon,
  Settings,
} from "@carbon/icons-react";

import { useRoom, useAddCameraToRoom } from "lib/api/rooms";
import { useCameras, useCamerasFailed } from "lib/api/cameras";
import { LivePlayer } from "components/player/liveplayer/LivePlayer";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import { BASE_PATH } from "lib/api/client";
import { useTitle } from "hooks/UseTitle";
import * as types from "lib/types";

export default function RoomView() {
  const { roomId } = useParams<{ roomId: string }>();
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";

  const { data: room, isLoading: isRoomLoading } = useRoom(roomId || "");
  const { data: cameras = {} } = useCameras({});
  const { data: failedCameras = {} } = useCamerasFailed({});
  const addCameraMutation = useAddCameraToRoom();

  useTitle(room ? `${room.name} - Room View` : "Room View");

  // Add Camera Modal State
  const [modalOpen, setModalOpen] = useState(false);
  const [camName, setCamName] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [streamPath, setStreamPath] = useState("/video/live?channel=1&subtype=0");

  const cameraCount = room?.camera_identifiers?.length || 0;
  const isCapacityFull = cameraCount >= 20;

  const handleOpenModal = () => {
    setCamName("");
    setHost("");
    setPort("554");
    setUsername("admin");
    setPassword("");
    setStreamPath("/video/live?channel=1&subtype=0");
    setModalOpen(true);
  };

  const handleCloseModal = () => {
    setModalOpen(false);
  };

  const handleAddCamera = () => {
    if (!roomId || !camName.trim() || !host.trim()) return;

    addCameraMutation.mutate(
      {
        roomId,
        name: camName.trim(),
        host: host.trim(),
        port: parseInt(port, 10) || 554,
        username: username.trim(),
        password: password.trim(),
        path: streamPath.trim(),
      },
      {
        onSuccess: () => {
          handleCloseModal();
        },
      }
    );
  };

  // Compile camera list for this room
  const roomCameras = useMemo(() => {
    if (!room?.camera_identifiers) return [];

    return room.camera_identifiers.map((id) => {
      if (cameras[id]) {
        return { camera: cameras[id], isFailed: false };
      }
      if (failedCameras[id]) {
        return { camera: failedCameras[id], isFailed: true };
      }
      // Offline / not yet connected camera placeholder
      const placeholder: types.FailedCamera = {
        identifier: id,
        name: id.replace(/_/g, " "),
        width: 1920,
        height: 1080,
        mainstream: {
          width: 1920,
          height: 1080,
        },
        live_stream_available: false,
        failed: true,
        retrying: false,
        error: "Camera stream unreachable or initializing",
      };
      return { camera: placeholder, isFailed: true };
    });
  }, [room, cameras, failedCameras]);

  if (isRoomLoading) {
    return (
      <Box
        sx={{
          display: "flex",
          justifyContent: "center",
          alignItems: "center",
          height: "80vh",
        }}
      >
        <CircularProgress />
      </Box>
    );
  }

  if (!room) {
    return (
      <Container maxWidth="md" sx={{ py: 6, textAlign: "center" }}>
        <Typography variant="h5" sx={{ fontWeight: 700, mb: 2 }}>
          Room Not Found
        </Typography>
        <Typography variant="body1" color="text.secondary" sx={{ mb: 3 }}>
          The requested room &apos;{roomId}&apos; does not exist or was deleted.
        </Typography>
        <Button
          variant="contained"
          component={RouterLink}
          to="/settings"
          startIcon={<ArrowLeft size={18} />}
        >
          Back to Settings
        </Button>
      </Container>
    );
  }

  return (
    <Box
      sx={{
        width: "100%",
        minHeight: "100%",
        p: { xs: 2, sm: 3, md: 4 },
        backgroundColor: theme.palette.background.default,
      }}
    >
      {/* Room Header */}
      <Box
        sx={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 2,
          mb: 3,
        }}
      >
        <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
          <IconButton
            component={RouterLink}
            to="/settings"
            sx={{
              bgcolor: isDark ? "rgba(255, 255, 255, 0.05)" : "rgba(0, 0, 0, 0.05)",
            }}
            title="Back to Settings"
          >
            <ArrowLeft size={20} />
          </IconButton>
          <Box>
            <Box sx={{ display: "flex", alignItems: "center", gap: 1.5 }}>
              <Typography variant="h4" sx={{ fontWeight: 800, letterSpacing: "-0.02em" }}>
                {room.name}
              </Typography>
              <Chip
                label={`${cameraCount} / 20 Cameras`}
                color={isCapacityFull ? "warning" : "primary"}
                size="small"
                sx={{ fontWeight: 700, fontSize: "0.8rem" }}
              />
            </Box>
            {room.description && (
              <Typography variant="body2" color="text.secondary" sx={{ mt: 0.5 }}>
                {room.description}
              </Typography>
            )}
          </Box>
        </Box>

        <Stack direction="row" spacing={1.5}>
          <Button
            variant="outlined"
            component={RouterLink}
            to="/settings"
            startIcon={<Settings size={18} />}
            sx={{ borderRadius: 2, textTransform: "none", fontWeight: 600 }}
          >
            Manage Rooms
          </Button>
          <Button
            variant="contained"
            startIcon={<Add size={18} />}
            disabled={isCapacityFull}
            onClick={handleOpenModal}
            sx={{
              borderRadius: 2,
              textTransform: "none",
              fontWeight: 600,
              bgcolor: "#0284c7",
              "&:hover": { bgcolor: "#0369a1" },
            }}
          >
            {isCapacityFull ? "Room Full (20/20)" : "Add Camera"}
          </Button>
        </Stack>
      </Box>

      {/* Camera Grid */}
      {roomCameras.length === 0 ? (
        <Card
          sx={{
            py: 8,
            px: 3,
            textAlign: "center",
            borderRadius: 3,
            border: `1px dashed ${
              isDark ? "rgba(255, 255, 255, 0.15)" : "rgba(0, 0, 0, 0.15)"
            }`,
            bgcolor: isDark ? "rgba(15, 23, 42, 0.4)" : "rgba(255, 255, 255, 0.5)",
          }}
        >
          <CameraIcon size={48} style={{ opacity: 0.4, marginBottom: 16 }} />
          <Typography variant="h6" sx={{ fontWeight: 700, mb: 1 }}>
            No Cameras in this Room Yet
          </Typography>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 3 }}>
            Add up to 20 live camera streams to monitor this room in high definition.
          </Typography>
          <Button
            variant="contained"
            startIcon={<Add size={18} />}
            onClick={handleOpenModal}
            sx={{
              bgcolor: "#0284c7",
              "&:hover": { bgcolor: "#0369a1" },
              borderRadius: 2,
              textTransform: "none",
              fontWeight: 600,
            }}
          >
            Add Camera to {room.name}
          </Button>
        </Card>
      ) : (
        <Grid container spacing={2}>
          {roomCameras.map(({ camera, isFailed }) => {
            const camId = camera.identifier;
            // Full-resolution main stream path
            const mainStreamSrc = `${BASE_PATH}/live?src=${camId}`;

            return (
              <Grid
                size={{
                  xs: 12,
                  sm: roomCameras.length === 1 ? 12 : 6,
                  lg: roomCameras.length <= 2 ? 6 : roomCameras.length <= 4 ? 6 : 4,
                  xl: roomCameras.length <= 4 ? 6 : 3,
                }}
                key={camId}
              >
                <Card
                  sx={{
                    borderRadius: 2.5,
                    overflow: "hidden",
                    border: `1px solid ${
                      isDark ? "rgba(255, 255, 255, 0.08)" : "rgba(0, 0, 0, 0.08)"
                    }`,
                    bgcolor: "#000000",
                    position: "relative",
                    aspectRatio: "16 / 9",
                    display: "flex",
                    flexDirection: "column",
                  }}
                >
                  {isFailed ? (
                    <Box sx={{ width: "100%", height: "100%" }}>
                      <FailedCameraCard failedCamera={camera as types.FailedCamera} />
                    </Box>
                  ) : (
                    <Box
                      sx={{
                        width: "100%",
                        height: "100%",
                        position: "relative",
                      }}
                    >
                      <LivePlayer
                        camera={camera}
                        src={mainStreamSrc}
                        style={{
                          width: "100%",
                          height: "100%",
                          objectFit: "contain",
                          backgroundColor: "#000",
                        }}
                      />
                    </Box>
                  )}
                </Card>
              </Grid>
            );
          })}
        </Grid>
      )}

      {/* Add Camera Modal */}
      <Dialog
        open={modalOpen}
        onClose={handleCloseModal}
        maxWidth="sm"
        fullWidth
        PaperProps={{
          sx: {
            borderRadius: 3,
            bgcolor: isDark ? "#0f172a" : "#ffffff",
          },
        }}
      >
        <DialogTitle sx={{ fontWeight: 700 }}>
          Add Camera to {room.name}
        </DialogTitle>
        <DialogContent>
          <Typography variant="body2" color="text.secondary" sx={{ mb: 2.5 }}>
            Configure the camera&apos;s RTSP connection. The system will register it in the surveillance engine and stream the full-resolution main feed.
          </Typography>

          <Stack spacing={2}>
            <TextField
              label="Camera Display Name"
              required
              fullWidth
              value={camName}
              onChange={(e) => setCamName(e.target.value)}
              placeholder="e.g. Back Entrance Cam 3"
            />

            <Grid container spacing={2}>
              <Grid size={{ xs: 8 }}>
                <TextField
                  label="Camera IP / Host"
                  required
                  fullWidth
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  placeholder="e.g. 192.168.1.100"
                />
              </Grid>
              <Grid size={{ xs: 4 }}>
                <TextField
                  label="RTSP Port"
                  fullWidth
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                  placeholder="554"
                />
              </Grid>
            </Grid>

            <Grid container spacing={2}>
              <Grid size={{ xs: 6 }}>
                <TextField
                  label="RTSP Username"
                  fullWidth
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="admin"
                />
              </Grid>
              <Grid size={{ xs: 6 }}>
                <TextField
                  label="RTSP Password"
                  type="password"
                  fullWidth
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                />
              </Grid>
            </Grid>

            <TextField
              label="Main Stream Path"
              fullWidth
              value={streamPath}
              onChange={(e) => setStreamPath(e.target.value)}
              placeholder="/video/live?channel=1&subtype=0 or /live/main"
              helperText="Full resolution main stream path on your IP camera"
            />
          </Stack>
        </DialogContent>
        <DialogActions sx={{ p: 2.5, pt: 0 }}>
          <Button onClick={handleCloseModal} color="inherit">
            Cancel
          </Button>
          <Button
            variant="contained"
            disabled={!camName.trim() || !host.trim() || addCameraMutation.isPending}
            onClick={handleAddCamera}
            sx={{
              bgcolor: "#0284c7",
              "&:hover": { bgcolor: "#0369a1" },
              fontWeight: 600,
            }}
          >
            {addCameraMutation.isPending ? "Adding Camera..." : "Add Camera"}
          </Button>
        </DialogActions>
      </Dialog>
    </Box>
  );
}
