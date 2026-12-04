import { View, ViewOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { FormEvent, useMemo, useState } from "react";

import { AddCameraPayload, useAddCamera } from "lib/api/cameras";

interface AddCameraDialogProps {
  open: boolean;
  onClose: () => void;
  existingCameraIds?: string[];
}

function slugifyCameraId(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function nextDefaultCameraId(existingIds: string[]): string {
  const existing = new Set(existingIds.map((id) => id.toLowerCase()));
  let idx = existingIds.length + 1;
  while (existing.has(`camera_${idx}`)) {
    idx += 1;
  }
  return `camera_${idx}`;
}

export function AddCameraDialog({
  open,
  onClose,
  existingCameraIds = [],
}: AddCameraDialogProps) {
  const addCamera = useAddCamera();
  const suggestedId = useMemo(
    () => nextDefaultCameraId(existingCameraIds),
    [existingCameraIds],
  );

  const [name, setName] = useState("");
  const [identifier, setIdentifier] = useState("");
  const [idEditedManually, setIdEditedManually] = useState(false);
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [streamFormat, setStreamFormat] =
    useState<AddCameraPayload["stream_format"]>("rtsp");
  const [path, setPath] = useState("/video/live?channel=1&subtype=0");
  const [substreamPath, setSubstreamPath] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [enableGo2rtc, setEnableGo2rtc] = useState(true);
  const [motionDetector, setMotionDetector] =
    useState<AddCameraPayload["motion_detector"]>("background_subtractor");
  const [enableYolo, setEnableYolo] = useState(false);

  const effectiveId = idEditedManually
    ? identifier
    : slugifyCameraId(name) || suggestedId;

  const isIdValid = /^[a-z0-9_]+$/.test(effectiveId);
  const parsedPort = Number.parseInt(port, 10);
  const isPortValid =
    Number.isInteger(parsedPort) && parsedPort >= 1 && parsedPort <= 65535;
  const isDuplicateId = existingCameraIds.includes(effectiveId);

  const canSubmit =
    name.trim().length > 0 &&
    host.trim().length > 0 &&
    path.trim().length > 0 &&
    isIdValid &&
    isPortValid &&
    !isDuplicateId &&
    !addCamera.isPending;

  const previewUrl = useMemo(() => {
    if (!host.trim()) {
      return "";
    }
    const scheme = streamFormat === "mjpeg" ? "http" : streamFormat;
    const normPath = path.trim().startsWith("/")
      ? path.trim()
      : `/${path.trim()}`;
    const authPart = username.trim()
      ? `${encodeURIComponent(username.trim())}${password ? ":••••••" : ""}@`
      : "";
    return `${scheme}://${authPart}${host.trim()}:${isPortValid ? parsedPort : 554}${normPath}`;
  }, [host, isPortValid, parsedPort, password, path, streamFormat, username]);

  const resetForm = () => {
    setName("");
    setIdentifier("");
    setIdEditedManually(false);
    setHost("");
    setPort("554");
    setStreamFormat("rtsp");
    setPath("/video/live?channel=1&subtype=0");
    setSubstreamPath("");
    setUsername("");
    setPassword("");
    setShowPassword(false);
    setEnableGo2rtc(true);
    setMotionDetector("background_subtractor");
    setEnableYolo(false);
  };

  const handleClose = () => {
    if (!addCamera.isPending) {
      onClose();
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) {
      return;
    }
    addCamera.mutate(
      {
        identifier: effectiveId,
        name: name.trim(),
        host: host.trim(),
        port: parsedPort,
        path: path.trim().startsWith("/") ? path.trim() : `/${path.trim()}`,
        stream_format: streamFormat,
        username: username.trim(),
        password,
        substream_path: substreamPath.trim(),
        enable_go2rtc: enableGo2rtc,
        motion_detector: motionDetector,
        enable_yolo: enableYolo,
      },
      {
        onSuccess: () => {
          resetForm();
          onClose();
        },
      },
    );
  };

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="sm" fullWidth>
      <form onSubmit={handleSubmit}>
        <DialogTitle>Add Camera</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Camera Name"
                  placeholder="e.g. Entrance Cam"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  fullWidth
                  required
                  autoFocus
                  size="small"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Camera ID"
                  placeholder={suggestedId}
                  value={effectiveId}
                  onChange={(e) => {
                    setIdEditedManually(true);
                    setIdentifier(e.target.value.toLowerCase());
                  }}
                  fullWidth
                  required
                  size="small"
                  error={!isIdValid || isDuplicateId}
                  helperText={
                    isDuplicateId
                      ? "Camera ID already exists"
                      : !isIdValid
                        ? "Use lowercase letters, numbers, underscores"
                        : "Unique config key (e.g. camera_2)"
                  }
                />
              </Grid>

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Host / IP Address"
                  placeholder="e.g. 192.168.11.24"
                  value={host}
                  onChange={(e) => setHost(e.target.value)}
                  fullWidth
                  required
                  size="small"
                />
              </Grid>
              <Grid size={{ xs: 6, sm: 3 }}>
                <TextField
                  label="Port"
                  type="number"
                  value={port}
                  onChange={(e) => setPort(e.target.value)}
                  fullWidth
                  required
                  size="small"
                  error={!isPortValid}
                />
              </Grid>
              <Grid size={{ xs: 6, sm: 3 }}>
                <TextField
                  select
                  label="Format"
                  value={streamFormat}
                  onChange={(e) =>
                    setStreamFormat(
                      e.target.value as AddCameraPayload["stream_format"],
                    )
                  }
                  fullWidth
                  size="small"
                >
                  <MenuItem value="rtsp">RTSP</MenuItem>
                  <MenuItem value="rtmp">RTMP</MenuItem>
                  <MenuItem value="mjpeg">MJPEG</MenuItem>
                </TextField>
              </Grid>

              <Grid size={{ xs: 12 }}>
                <TextField
                  label="Stream Path"
                  placeholder="/video/live?channel=2&subtype=0"
                  value={path}
                  onChange={(e) => setPath(e.target.value)}
                  fullWidth
                  required
                  size="small"
                  helperText="Change channel=2, channel=3, etc. for NVR channels"
                />
              </Grid>

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Username"
                  placeholder="admin"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  fullWidth
                  size="small"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Password"
                  type={showPassword ? "text" : "password"}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  fullWidth
                  size="small"
                  slotProps={{
                    input: {
                      endAdornment: (
                        <InputAdornment position="end">
                          <IconButton
                            aria-label="Toggle password visibility"
                            onClick={() => setShowPassword((prev) => !prev)}
                            edge="end"
                            size="small"
                          >
                            {showPassword ? (
                              <ViewOff size={16} />
                            ) : (
                              <View size={16} />
                            )}
                          </IconButton>
                        </InputAdornment>
                      ),
                    },
                  }}
                />
              </Grid>

              <Grid size={{ xs: 12 }}>
                <TextField
                  label="Substream Path (Optional)"
                  placeholder="/video/live?channel=2&subtype=1"
                  value={substreamPath}
                  onChange={(e) => setSubstreamPath(e.target.value)}
                  fullWidth
                  size="small"
                  helperText="Optional low-res stream for detection & multi-camera performance"
                />
              </Grid>
            </Grid>

            <Divider />

            <Grid container spacing={2} alignItems="center">
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  select
                  label="Motion Detector"
                  value={motionDetector}
                  onChange={(e) =>
                    setMotionDetector(
                      e.target.value as AddCameraPayload["motion_detector"],
                    )
                  }
                  fullWidth
                  size="small"
                >
                  <MenuItem value="background_subtractor">
                    Background Subtractor
                  </MenuItem>
                  <MenuItem value="mog2">MOG2</MenuItem>
                  <MenuItem value="none">None</MenuItem>
                </TextField>
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <Stack spacing={0.5}>
                  <FormControlLabel
                    control={
                      <Switch
                        checked={enableGo2rtc}
                        onChange={(e) => setEnableGo2rtc(e.target.checked)}
                        size="small"
                      />
                    }
                    label="Enable Live View (go2rtc)"
                  />
                  <FormControlLabel
                    control={
                      <Switch
                        checked={enableYolo}
                        onChange={(e) => setEnableYolo(e.target.checked)}
                        size="small"
                      />
                    }
                    label="Enable AI Detection (YOLO)"
                  />
                </Stack>
              </Grid>
            </Grid>

            {previewUrl ? (
              <Box
                sx={{
                  p: 1,
                  borderRadius: 1,
                  bgcolor: "action.hover",
                  wordBreak: "break-all",
                }}
              >
                <Typography variant="caption" color="text.secondary">
                  Stream URL: {previewUrl}
                </Typography>
              </Box>
            ) : null}
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={handleClose} disabled={addCamera.isPending}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={!canSubmit}>
            {addCamera.isPending ? "Adding..." : "Add Camera"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
