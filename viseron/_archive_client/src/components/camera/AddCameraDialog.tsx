import { Radar, VideoAdd } from "@carbon/icons-react";
import {
  Alert,
  Box,
  Button,
  Chip,
  CircularProgress,
  Dialog,
  DialogActions,
  DialogContent,
  DialogTitle,
  FormControl,
  FormControlLabel,
  Grid,
  InputLabel,
  MenuItem,
  Select,
  Stack,
  Switch,
  TextField,
  Typography,
} from "@mui/material";
import { useTheme } from "@mui/material/styles";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { useCameraStore } from "components/camera/useCameraStore";
import { useToast } from "hooks/UseToast";
import { DiscoveredDevice, useDiscoverDevices } from "lib/api/nvr";
import {
  useAddCameraToRoom,
  useCreateRoom,
  useRooms,
} from "lib/api/rooms";

interface AddCameraDialogProps {
  open: boolean;
  onClose: () => void;
  defaultRoomId?: string;
}

export function AddCameraDialog({
  open,
  onClose,
  defaultRoomId,
}: AddCameraDialogProps) {
  const theme = useTheme();
  const toast = useToast();
  const queryClient = useQueryClient();
  const isDark = theme.palette.mode === "dark";

  const { data: rooms = [] } = useRooms();
  const addCameraMutation = useAddCameraToRoom();
  const createRoomMutation = useCreateRoom();
  const discoverMutation = useDiscoverDevices();
  const [discovered, setDiscovered] = useState<DiscoveredDevice[]>([]);
  const [hasScanned, setHasScanned] = useState(false);

  const [camName, setCamName] = useState("");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [streamPath, setStreamPath] = useState("/video/live?channel=1&subtype=0");
  const [assignToRoom, setAssignToRoom] = useState<boolean>(Boolean(defaultRoomId));
  const [selectedRoomId, setSelectedRoomId] = useState<string>(
    defaultRoomId || (rooms.length > 0 ? rooms[0].id : "main_room")
  );
  const [newRoomName, setNewRoomName] = useState("");
  const [exactError, setExactError] = useState<string | null>(null);
  const isSubmitting =
    addCameraMutation.isPending || createRoomMutation.isPending;

  const resetForm = () => {
    setCamName("");
    setHost("");
    setPort("554");
    setUsername("admin");
    setPassword("");
    setStreamPath("/video/live?channel=1&subtype=0");
    setAssignToRoom(Boolean(defaultRoomId));
    setNewRoomName("");
    setExactError(null);
  };

  const handleClose = () => {
    resetForm();
    onClose();
  };

  const handleSubmit = async () => {
    if (!camName.trim() || !host.trim()) {
      setExactError("Please enter a Camera Display Name and IP / Host address.");
      return;
    }

    setExactError(null);
    let roomId = "__none__";

    if (assignToRoom) {
      if (selectedRoomId === "__create_new__" || rooms.length === 0) {
        if (!newRoomName.trim()) {
          setExactError("Please enter a name for the new room.");
          return;
        }
        try {
          const createdRoom = await createRoomMutation.mutateAsync({
            name: newRoomName.trim(),
          });
          roomId = createdRoom.id;
        } catch (err: any) {
          const msg =
            err?.response?.data?.error ||
            err?.response?.data?.reason ||
            err?.message ||
            "Failed to create new room.";
          setExactError(msg);
          return;
        }
      } else {
        roomId =
          selectedRoomId || (rooms.length > 0 ? rooms[0].id : "main_room");
      }
    }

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
        onSuccess: (data) => {
          toast.success(
            `Camera '${camName.trim()}' added successfully! Connecting feed...`
          );
          if (data?.camera_identifier) {
            useCameraStore.getState().ensureCameraSelected(data.camera_identifier);
          }
          queryClient.invalidateQueries({ queryKey: ["cameras"] });
          queryClient.invalidateQueries({ queryKey: ["cameras", "failed"] });
          queryClient.invalidateQueries({ queryKey: ["rooms"] });
          queryClient.invalidateQueries({ queryKey: ["/logger/logs"] });
          queryClient.invalidateQueries({ queryKey: ["system", "health"] });
          handleClose();
        },
        onError: (err: any) => {
          const message =
            err?.response?.data?.error ||
            err?.response?.data?.reason ||
            err?.message ||
            "Failed to add camera. Check connection parameters.";
          setExactError(message);
          toast.error("Failed to connect camera. See diagnosis below.");
        },
      }
    );
  };

  return (
    <Dialog
      open={open}
      onClose={handleClose}
      maxWidth="sm"
      fullWidth
      PaperProps={{
        sx: {
          borderRadius: 2.5,
          bgcolor: isDark ? "#0f172a" : "#ffffff",
          backgroundImage: "none",
          border: `1px solid ${isDark ? "#1e293b" : "#e2e8f0"}`,
        },
      }}
    >
      <DialogTitle sx={{ fontWeight: 700, pb: 1 }}>
        <Stack direction="row" alignItems="center" spacing={1.5}>
          <VideoAdd size={24} />
          <Typography variant="h6" fontWeight={700}>
            Add Surveillance Camera
          </Typography>
        </Stack>
      </DialogTitle>
      <DialogContent>
        {exactError && (
          <Alert
            severity="error"
            sx={{ mb: 2, borderRadius: 2 }}
            onClose={() => setExactError(null)}
          >
            <Typography variant="subtitle2" sx={{ fontWeight: 700, mb: 0.3 }}>
              Connection Error Diagnosis:
            </Typography>
            <Typography variant="body2" sx={{ wordBreak: "break-word" }}>
              {exactError}
            </Typography>
          </Alert>
        )}

        <Stack direction="row" alignItems="center" justifyContent="space-between" spacing={1} sx={{ mb: 2 }}>
          <Typography variant="body2" color="text.secondary">
            Scan your current Wi-Fi/LAN or enter IP camera details manually.
          </Typography>
          <Button
            size="small"
            variant="outlined"
            startIcon={
              discoverMutation.isPending ? (
                <CircularProgress size={14} color="inherit" />
              ) : (
                <Radar size={16} />
              )
            }
            disabled={discoverMutation.isPending}
            onClick={() => {
              discoverMutation.mutate(undefined, {
                onSuccess: (res) => {
                  setDiscovered(res.devices || []);
                  setHasScanned(true);
                },
                onError: (err: any) => {
                  toast.error(err?.message || "Failed to scan Wi-Fi network");
                },
              });
            }}
            sx={{ flexShrink: 0, fontWeight: 600 }}
          >
            {discoverMutation.isPending ? "Scanning..." : "Scan Wi-Fi / LAN"}
          </Button>
        </Stack>

        {hasScanned && (
          <Box sx={{ mb: 2, p: 1.5, borderRadius: 1.5, border: "1px solid", borderColor: "divider" }}>
            <Typography variant="caption" sx={{ fontWeight: 700, display: "block", mb: 1 }}>
              {discovered.length > 0
                ? `Found ${discovered.length} device(s) on network — click to select:`
                : "No cameras/NVRs auto-detected on this Wi-Fi subnet. Enter IP manually below."}
            </Typography>
            {discovered.length > 0 && (
              <Stack direction="row" flexWrap="wrap" gap={1}>
                {discovered.map((d) => (
                  <Chip
                    key={d.ip}
                    label={`${d.ip}:${d.port} (${d.device_type})`}
                    size="small"
                    color={host === d.ip ? "primary" : "default"}
                    variant={host === d.ip ? "filled" : "outlined"}
                    clickable
                    onClick={() => {
                      setHost(d.ip);
                      setPort(String(d.port || 554));
                      if (!camName.trim()) {
                        setCamName(`Camera ${d.ip}`);
                      }
                    }}
                  />
                ))}
              </Stack>
            )}
          </Box>
        )}

        <Stack spacing={2}>
          <TextField
            label="Camera Display Name"
            required
            fullWidth
            size="small"
            value={camName}
            onChange={(e) => setCamName(e.target.value)}
            placeholder="e.g. Front Gate Cam 1"
            autoFocus
          />

          <Grid container spacing={2}>
            <Grid size={{ xs: 8 }}>
              <TextField
                label="Camera IP / Host"
                required
                fullWidth
                size="small"
                value={host}
                onChange={(e) => setHost(e.target.value)}
                placeholder="192.168.1.100"
              />
            </Grid>
            <Grid size={{ xs: 4 }}>
              <TextField
                label="RTSP Port"
                fullWidth
                size="small"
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
                size="small"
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
                size="small"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••"
              />
            </Grid>
          </Grid>

          <TextField
            label="Main Stream Path"
            fullWidth
            size="small"
            value={streamPath}
            onChange={(e) => setStreamPath(e.target.value)}
            placeholder="/video/live?channel=1&subtype=0 or /live/main"
            helperText="RTSP stream URI path on your IP camera or NVR channel"
          />

          <Box
            sx={{
              p: 1.5,
              borderRadius: 2,
              border: `1px solid ${isDark ? "rgba(255,255,255,0.08)" : "rgba(0,0,0,0.08)"}`,
              bgcolor: isDark ? "rgba(255,255,255,0.02)" : "rgba(0,0,0,0.015)",
            }}
          >
            <FormControlLabel
              control={
                <Switch
                  checked={assignToRoom}
                  onChange={(e) => setAssignToRoom(e.target.checked)}
                  color="primary"
                />
              }
              label={
                <Typography variant="body2" fontWeight={600}>
                  Assign to a Room
                </Typography>
              }
            />

            {assignToRoom && (
              <Stack spacing={1.5} sx={{ mt: 1.5 }}>
                <FormControl fullWidth size="small">
                  <InputLabel id="assign-room-label">Select Room</InputLabel>
                  <Select
                    labelId="assign-room-label"
                    value={selectedRoomId || rooms[0]?.id || "__create_new__"}
                    label="Select Room"
                    onChange={(e) => setSelectedRoomId(e.target.value)}
                  >
                    {rooms.map((r) => (
                      <MenuItem key={r.id} value={r.id}>
                        {r.name}
                      </MenuItem>
                    ))}
                    <MenuItem value="__create_new__" sx={{ fontWeight: 700, color: "primary.main" }}>
                      + Create New Room
                    </MenuItem>
                  </Select>
                </FormControl>

                {(selectedRoomId === "__create_new__" || rooms.length === 0) && (
                  <TextField
                    label="New Room Name *"
                    fullWidth
                    size="small"
                    value={newRoomName}
                    onChange={(e) => setNewRoomName(e.target.value)}
                    placeholder="e.g. Warehouse Floor 1"
                  />
                )}
              </Stack>
            )}
          </Box>
        </Stack>
      </DialogContent>
      <DialogActions sx={{ p: 2.5, pt: 0.5 }}>
        <Button onClick={handleClose} color="inherit" disabled={isSubmitting}>
          Cancel
        </Button>
        <Button
          variant="contained"
          disabled={
            !camName.trim() ||
            !host.trim() ||
            (assignToRoom &&
              (selectedRoomId === "__create_new__" || rooms.length === 0) &&
              !newRoomName.trim()) ||
            isSubmitting
          }
          onClick={handleSubmit}
          sx={{
            bgcolor: "#0284c7",
            "&:hover": { bgcolor: "#0369a1" },
            fontWeight: 600,
            px: 3,
          }}
        >
          {isSubmitting ? "Adding Camera..." : "Add Camera"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}
