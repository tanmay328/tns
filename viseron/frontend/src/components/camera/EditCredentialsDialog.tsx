import { Password, View, ViewOff } from "@carbon/icons-react";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Grid from "@mui/material/Grid";
import IconButton from "@mui/material/IconButton";
import InputAdornment from "@mui/material/InputAdornment";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { FormEvent, useEffect, useState } from "react";

import { useAuthContext } from "context/AuthContext";
import {
  CameraCredentials,
  UpdateCredentialsPayload,
  useCameraCredentials,
  useCameraDevices,
  useUpdateCameraCredentials,
} from "lib/api/cameras";
import { inferSubstreamPath } from "lib/streamUtils";

interface EditCredentialsDialogProps {
  open: boolean;
  onClose: () => void;
  cameraIdentifier: string;
  cameraName: string;
}

function EditCredentialsForm({
  open,
  onClose,
  cameraIdentifier,
  cameraName,
  details,
}: EditCredentialsDialogProps & { details: CameraCredentials }) {
  const update = useUpdateCameraCredentials(cameraIdentifier);
  const [host, setHost] = useState(details.host);
  const [port, setPort] = useState(String(details.port));
  const [streamFormat, setStreamFormat] = useState<
    UpdateCredentialsPayload["stream_format"]
  >(details.stream_format);
  const [path, setPath] = useState(details.path);
  const [substreamPath, setSubstreamPath] = useState(
    details.substream_path ||
      (details.stream_format !== "mjpeg"
        ? inferSubstreamPath(details.path)
        : ""),
  );
  const [substreamEditedManually, setSubstreamEditedManually] = useState(
    Boolean(details.substream_path),
  );
  const [username, setUsername] = useState(details.username);
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const devices = useCameraDevices(open);
  const info = devices.data?.find((device) =>
    device.channels.some((channel) => channel.identifier === cameraIdentifier),
  )?.info;
  const identity = [
    [info?.manufacturer, info?.model].filter(Boolean).join(" "),
    info?.serial && `Serial ${info.serial}`,
    info?.mac && `MAC ${info.mac}`,
  ]
    .filter(Boolean)
    .join(" · ");

  const parsedPort = Number.parseInt(port, 10);
  const isPortValid =
    Number.isInteger(parsedPort) && parsedPort >= 1 && parsedPort <= 65535;
  const canSubmit =
    host.trim().length > 0 &&
    path.trim().length > 0 &&
    isPortValid &&
    !update.isPending;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) return;
    update.mutate(
      {
        host: host.trim(),
        port: parsedPort,
        path: path.trim(),
        substream_path: substreamPath.trim(),
        stream_format: streamFormat,
        username: username.trim(),
        password,
      },
      { onSuccess: onClose },
    );
  };

  return (
    <Dialog
      open={open}
      onClose={() => !update.isPending && onClose()}
      maxWidth="sm"
      fullWidth
    >
      <form onSubmit={handleSubmit}>
        <DialogTitle>Edit Credentials — {cameraName}</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            {identity ? (
              <Typography variant="body2" color="text.secondary">
                {identity}
              </Typography>
            ) : null}
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Host / IP Address"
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
                      e.target
                        .value as UpdateCredentialsPayload["stream_format"],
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
                  value={path}
                  onChange={(e) => {
                    const nextPath = e.target.value;
                    setPath(nextPath);
                    if (!substreamEditedManually && streamFormat !== "mjpeg") {
                      setSubstreamPath(inferSubstreamPath(nextPath));
                    }
                  }}
                  fullWidth
                  required
                  size="small"
                  helperText="Change channel=2, channel=3, etc. for NVR channels"
                />
              </Grid>
              <Grid size={{ xs: 12 }}>
                <TextField
                  label="Substream Path (Optional)"
                  value={substreamPath}
                  onChange={(e) => {
                    setSubstreamEditedManually(true);
                    setSubstreamPath(e.target.value);
                  }}
                  fullWidth
                  size="small"
                  placeholder="/Streaming/Channels/102"
                  helperText="Auto-filled for Auto SD/HD Live Grid & low-CPU AI/motion detection"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  fullWidth
                  size="small"
                  autoFocus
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
                  placeholder={
                    details.has_password ? "Leave blank to keep current" : ""
                  }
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
            </Grid>
            <Typography variant="caption" color="text.secondary">
              Saved to the configuration (Settings → Configuration) and applied
              immediately.
            </Typography>
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button onClick={onClose} disabled={update.isPending}>
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={!canSubmit}>
            {update.isPending ? "Updating..." : "Update"}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}

function EditCredentialsDialog(props: EditCredentialsDialogProps) {
  const { open, onClose, cameraIdentifier, cameraName } = props;
  const query = useCameraCredentials(cameraIdentifier, open);
  useEffect(() => {
    // Close if details could not be loaded (e.g. camera not in config.yaml)
    if (open && query.isError) onClose();
  }, [open, query.isError, onClose]);

  if (!open) return null;
  if (!query.data) {
    return (
      <Dialog open maxWidth="xs" fullWidth onClose={onClose}>
        <DialogContent sx={{ display: "flex", justifyContent: "center" }}>
          <CircularProgress />
        </DialogContent>
      </Dialog>
    );
  }
  return (
    <EditCredentialsForm
      open={open}
      onClose={onClose}
      cameraIdentifier={cameraIdentifier}
      cameraName={cameraName}
      details={query.data}
    />
  );
}

export function EditCredentialsButton({
  cameraIdentifier,
  cameraName,
}: {
  cameraIdentifier: string;
  cameraName: string;
}) {
  const { auth, user } = useAuthContext();
  const [open, setOpen] = useState(false);
  if (auth.enabled && user?.role !== "admin") return null;
  return (
    <>
      <Tooltip title="Edit Credentials">
        <IconButton
          size="small"
          sx={{ p: 0.5 }}
          data-testid="camera-edit-credentials-button"
          onClick={() => setOpen(true)}
        >
          <Password
            style={{
              width: "clamp(15px, 2.2vw, 18px)",
              height: "clamp(15px, 2.2vw, 18px)",
            }}
          />
        </IconButton>
      </Tooltip>
      <EditCredentialsDialog
        open={open}
        onClose={() => setOpen(false)}
        cameraIdentifier={cameraIdentifier}
        cameraName={cameraName}
      />
    </>
  );
}
