import { Renew, Search, View, ViewOff } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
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
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { FormEvent, useMemo, useState } from "react";

import { AddCameraPayload, useAddCamera } from "lib/api/cameras";
import {
  OnvifDiscoveredDevice,
  OnvifProfileInfo,
  OnvifProfilesResponse,
  extractOnvifErrorMessage,
  useDiscoverOnvif,
  useFetchOnvifProfiles,
} from "lib/api/onvif";
import { useRecordingSettings } from "lib/api/recording";

interface AddCameraDialogProps {
  open: boolean;
  onClose: () => void;
  existingCameraIds?: string[];
}

type OnvifPortMode = "auto" | "manual";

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

function formatProfileOptionLabel(profile: OnvifProfileInfo): string {
  const parts: string[] = [profile.name || profile.token];
  if (profile.width && profile.height) {
    parts.push(`${profile.width}x${profile.height}`);
  }
  if (profile.encoding) {
    parts.push(profile.encoding);
  }
  if (profile.fps) {
    parts.push(`${profile.fps}fps`);
  }
  if (profile.has_ptz) {
    parts.push("PTZ");
  }
  return parts.join(" · ");
}

function formatDeviceChipLabel(device: OnvifDiscoveredDevice): string {
  const primary = (device.name || device.hardware || device.host).trim();
  const endpoint = `${device.host}:${device.port}`;
  if (primary === device.host) {
    return endpoint;
  }
  return `${primary} (${endpoint})`;
}

export function AddCameraDialog({
  open,
  onClose,
  existingCameraIds = [],
}: AddCameraDialogProps) {
  const addCamera = useAddCamera();
  const discoverOnvif = useDiscoverOnvif();
  const fetchProfiles = useFetchOnvifProfiles();
  const settingsQuery = useRecordingSettings(open);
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
  const [enableOnvif, setEnableOnvif] = useState(true);
  const [onvifPortMode, setOnvifPortMode] = useState<OnvifPortMode>("auto");
  const [onvifManualPort, setOnvifManualPort] = useState("80");
  const [discoveredDevices, setDiscoveredDevices] = useState<
    OnvifDiscoveredDevice[]
  >([]);
  const [hasScannedOnvif, setHasScannedOnvif] = useState(false);
  const [discoverError, setDiscoverError] = useState<string | null>(null);
  const [onvifProfilesResult, setOnvifProfilesResult] =
    useState<OnvifProfilesResponse | null>(null);
  const [selectedMainProfile, setSelectedMainProfile] = useState("");
  const [selectedSubProfile, setSelectedSubProfile] = useState("");
  const [profilesError, setProfilesError] = useState<string | null>(null);

  const [motionDetectorOverride, setMotionDetectorOverride] = useState<
    AddCameraPayload["motion_detector"] | null
  >(null);
  const [enableYoloOverride, setEnableYoloOverride] = useState<boolean | null>(
    null,
  );
  const [triggerMotionRecordingOverride, setTriggerMotionRecordingOverride] =
    useState<boolean | null>(null);
  const [continuousRecordingOverride, setContinuousRecordingOverride] =
    useState<boolean | null>(null);

  const recordingDefaults = settingsQuery.data;
  const motionDetector =
    motionDetectorOverride ??
    recordingDefaults?.motion_detector.engine ??
    "background_subtractor";
  const enableYolo =
    enableYoloOverride ?? recordingDefaults?.yolo.enabled ?? false;
  const defaultTriggerMotionRecording = recordingDefaults
    ? recordingDefaults.motion_detector.engine !== "none" &&
      recordingDefaults.motion_detector.trigger_event_recording
    : true;
  const triggerMotionRecording =
    motionDetector !== "none" &&
    (triggerMotionRecordingOverride ?? defaultTriggerMotionRecording);
  const continuousRecording =
    continuousRecordingOverride ??
    recordingDefaults?.recorder.continuous_recording ??
    false;
  const globalContinuousStorageEnabled =
    recordingDefaults?.storage.continuous.enabled ?? false;

  const effectiveId = idEditedManually
    ? identifier
    : slugifyCameraId(name) || suggestedId;

  const isIdValid = /^[a-z0-9_]+$/.test(effectiveId);
  const parsedPort = Number.parseInt(port, 10);
  const isPortValid =
    Number.isInteger(parsedPort) && parsedPort >= 1 && parsedPort <= 65535;
  const trimmedManualOnvifPort = onvifManualPort.trim();
  const parsedOnvifPort = Number.parseInt(trimmedManualOnvifPort, 10);
  const isOnvifPortValid =
    /^\d+$/.test(trimmedManualOnvifPort) &&
    Number.isInteger(parsedOnvifPort) &&
    parsedOnvifPort >= 1 &&
    parsedOnvifPort <= 65535;
  const isDuplicateId = existingCameraIds.includes(effectiveId);

  const canSubmit =
    name.trim().length > 0 &&
    host.trim().length > 0 &&
    path.trim().length > 0 &&
    isIdValid &&
    isPortValid &&
    (!enableOnvif || onvifPortMode === "auto" || isOnvifPortValid) &&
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

  const resetRecordingOverrides = () => {
    setMotionDetectorOverride(null);
    setEnableYoloOverride(null);
    setTriggerMotionRecordingOverride(null);
    setContinuousRecordingOverride(null);
  };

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
    setEnableOnvif(true);
    setOnvifPortMode("auto");
    setOnvifManualPort("80");
    setDiscoveredDevices([]);
    setHasScannedOnvif(false);
    setDiscoverError(null);
    setOnvifProfilesResult(null);
    setSelectedMainProfile("");
    setSelectedSubProfile("");
    setProfilesError(null);
    discoverOnvif.reset();
    fetchProfiles.reset();
    resetRecordingOverrides();
  };

  const handleClose = () => {
    if (!addCamera.isPending) {
      resetRecordingOverrides();
      onClose();
    }
  };

  const handleScanLan = () => {
    setDiscoverError(null);
    discoverOnvif.mutate(
      {},
      {
        onSuccess: (data) => {
          setDiscoveredDevices(data.devices || []);
          setHasScannedOnvif(true);
        },
        onError: (error) => {
          setHasScannedOnvif(false);
          setDiscoverError(
            extractOnvifErrorMessage(
              error,
              "Unable to scan the LAN for ONVIF devices.",
            ),
          );
        },
      },
    );
  };

  const handleSelectDiscoveredDevice = (device: OnvifDiscoveredDevice) => {
    setHost(device.host);
    if (device.port > 0) {
      setOnvifPortMode("manual");
      setOnvifManualPort(String(device.port));
    }
    const candidateName = (
      device.name ||
      device.hardware ||
      device.hostname ||
      device.host
    ).trim();
    if (!name.trim() && candidateName) {
      setName(candidateName);
    }
    if (idEditedManually && !identifier.trim() && candidateName) {
      setIdentifier(slugifyCameraId(candidateName) || suggestedId);
    }
    if (onvifProfilesResult && onvifProfilesResult.host !== device.host) {
      setOnvifProfilesResult(null);
      setSelectedMainProfile("");
      setSelectedSubProfile("");
    }
    setProfilesError(null);
  };

  const handleFetchOnvifProfiles = () => {
    if (!host.trim() || fetchProfiles.isPending) {
      return;
    }
    if (onvifPortMode === "manual" && !isOnvifPortValid) {
      setProfilesError("Enter a valid ONVIF port between 1 and 65535.");
      return;
    }
    setProfilesError(null);
    fetchProfiles.mutate(
      {
        host: host.trim(),
        port: onvifPortMode === "auto" ? "auto" : parsedOnvifPort,
        username: username.trim(),
        password,
      },
      {
        onSuccess: (data) => {
          setOnvifProfilesResult(data);
          setProfilesError(null);
          if (data.resolved_port > 0) {
            setOnvifPortMode("manual");
            setOnvifManualPort(String(data.resolved_port));
          }
          setEnableOnvif(true);
          if (data.recommended_main_path) {
            setPath(data.recommended_main_path);
          }
          if (data.recommended_substream_path) {
            setSubstreamPath(data.recommended_substream_path);
          }

          const matchedMain =
            data.recommended_main_profile ||
            data.profiles.find(
              (p) => p.rtsp_path === data.recommended_main_path,
            )?.token ||
            data.profiles[0]?.token ||
            "";
          const matchedSub =
            data.recommended_substream_profile ||
            data.profiles.find(
              (p) => p.rtsp_path === data.recommended_substream_path,
            )?.token ||
            "";
          setSelectedMainProfile(matchedMain);
          setSelectedSubProfile(matchedSub);
        },
        onError: (error) => {
          const status = error.response?.status;
          const errCode = error.response?.data?.error;
          const message = extractOnvifErrorMessage(
            error,
            "Failed to probe ONVIF profiles.",
          );
          if (status === 401 || errCode === "onvif_auth_failed") {
            setProfilesError(
              `Authentication failed: ${message} Check the Username and Password fields above.`,
            );
          } else {
            setProfilesError(
              `ONVIF connection failed: ${message} Verify the Host/IP or try switching ONVIF Port between Auto and Manual.`,
            );
          }
        },
      },
    );
  };

  const handleMainProfileSelect = (token: string) => {
    setSelectedMainProfile(token);
    const chosen = onvifProfilesResult?.profiles.find((p) => p.token === token);
    if (chosen?.rtsp_path) {
      setPath(chosen.rtsp_path);
    }
  };

  const handleSubProfileSelect = (token: string) => {
    setSelectedSubProfile(token);
    if (!token) {
      setSubstreamPath("");
      return;
    }
    const chosen = onvifProfilesResult?.profiles.find((p) => p.token === token);
    if (chosen?.rtsp_path) {
      setSubstreamPath(chosen.rtsp_path);
    }
  };

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) {
      return;
    }
    if (enableOnvif && onvifPortMode === "manual" && !isOnvifPortValid) {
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
        trigger_motion_recording:
          motionDetector !== "none" && triggerMotionRecording,
        continuous_recording: continuousRecording,
        enable_onvif: enableOnvif,
        onvif_port: onvifPortMode === "auto" ? "auto" : parsedOnvifPort,
      },
      {
        onSuccess: () => {
          resetForm();
          onClose();
        },
      },
    );
  };

  const streamableProfiles = useMemo(
    () =>
      (onvifProfilesResult?.profiles ?? []).filter((p) => Boolean(p.rtsp_path)),
    [onvifProfilesResult],
  );

  const deviceSummaryLabel = useMemo(() => {
    if (!onvifProfilesResult?.device_info) {
      return "";
    }
    const { manufacturer, model } = onvifProfilesResult.device_info;
    return [manufacturer, model].filter(Boolean).join(" ");
  }, [onvifProfilesResult]);

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="sm" fullWidth>
      <form onSubmit={handleSubmit}>
        <DialogTitle>Add Camera</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <Stack spacing={1}>
              <Stack
                direction="row"
                spacing={1}
                alignItems="center"
                justifyContent="space-between"
                flexWrap="wrap"
                useFlexGap
              >
                <Typography variant="subtitle2">
                  Camera Connection &amp; ONVIF Discovery
                </Typography>
                <Button
                  variant="outlined"
                  size="small"
                  onClick={handleScanLan}
                  disabled={discoverOnvif.isPending}
                  startIcon={
                    discoverOnvif.isPending ? (
                      <CircularProgress size={14} />
                    ) : (
                      <Search size={16} />
                    )
                  }
                >
                  {discoverOnvif.isPending
                    ? "Scanning LAN..."
                    : "Scan LAN (ONVIF)"}
                </Button>
              </Stack>

              {discoverError ? (
                <Alert severity="error" onClose={() => setDiscoverError(null)}>
                  {discoverError}
                </Alert>
              ) : null}

              {hasScannedOnvif && discoveredDevices.length === 0 ? (
                <Alert severity="info">
                  No ONVIF cameras responded on the local network. Enter the
                  camera Host / IP manually below to connect or fetch ONVIF
                  profiles.
                </Alert>
              ) : null}

              {discoveredDevices.length > 0 ? (
                <Box
                  sx={{
                    p: 1.25,
                    borderRadius: 1,
                    border: 1,
                    borderColor: "divider",
                    bgcolor: "action.hover",
                  }}
                >
                  <Typography
                    variant="caption"
                    color="text.secondary"
                    sx={{ display: "block", mb: 0.75 }}
                  >
                    Discovered ONVIF devices ({discoveredDevices.length}) —
                    click a device to auto-fill:
                  </Typography>
                  <Stack direction="row" spacing={1} flexWrap="wrap" useFlexGap>
                    {discoveredDevices.map((device) => {
                      const isSelected =
                        host.trim() === device.host &&
                        onvifPortMode === "manual" &&
                        onvifManualPort === String(device.port);
                      return (
                        <Chip
                          key={`${device.host}:${device.port}`}
                          label={formatDeviceChipLabel(device)}
                          clickable
                          size="small"
                          color={isSelected ? "primary" : "default"}
                          variant={isSelected ? "filled" : "outlined"}
                          onClick={() => handleSelectDiscoveredDevice(device)}
                        />
                      );
                    })}
                  </Stack>
                </Box>
              ) : null}
            </Stack>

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
                <Box
                  sx={{
                    p: 1.5,
                    borderRadius: 1,
                    border: 1,
                    borderColor: "divider",
                  }}
                >
                  <Stack spacing={1.25}>
                    <Grid container spacing={1.5} alignItems="flex-start">
                      <Grid
                        size={{
                          xs: 12,
                          sm: onvifPortMode === "manual" ? 4 : 6,
                        }}
                      >
                        <Tooltip title="Auto-probes common ONVIF ports [80, 8000, 8080, 8899], or select Manual to specify an ONVIF port.">
                          <TextField
                            select
                            label="ONVIF Port"
                            value={onvifPortMode}
                            onChange={(e) =>
                              setOnvifPortMode(e.target.value as OnvifPortMode)
                            }
                            fullWidth
                            size="small"
                            helperText="Auto tries 80, 8000, 8080, 8899"
                          >
                            <MenuItem value="auto">
                              Auto (80, 8000, 8080, 8899)
                            </MenuItem>
                            <MenuItem value="manual">Manual</MenuItem>
                          </TextField>
                        </Tooltip>
                      </Grid>

                      {onvifPortMode === "manual" ? (
                        <Grid size={{ xs: 12, sm: 3 }}>
                          <TextField
                            label="Manual ONVIF Port"
                            type="number"
                            value={onvifManualPort}
                            onChange={(e) => setOnvifManualPort(e.target.value)}
                            fullWidth
                            size="small"
                            error={!isOnvifPortValid}
                            helperText={
                              !isOnvifPortValid ? "Port 1-65535" : undefined
                            }
                          />
                        </Grid>
                      ) : null}

                      <Grid
                        size={{
                          xs: 12,
                          sm: onvifPortMode === "manual" ? 5 : 6,
                        }}
                      >
                        <Stack spacing={0.5}>
                          <Tooltip title="Stream through ONVIF: auto-detect RTSP main & substream URIs and enable ONVIF">
                            <span>
                              <Button
                                variant="outlined"
                                fullWidth
                                onClick={handleFetchOnvifProfiles}
                                disabled={
                                  !host.trim() || fetchProfiles.isPending
                                }
                                startIcon={
                                  fetchProfiles.isPending ? (
                                    <CircularProgress size={14} />
                                  ) : (
                                    <Renew size={16} />
                                  )
                                }
                                sx={{ height: 40 }}
                              >
                                {fetchProfiles.isPending
                                  ? "Fetching Profiles..."
                                  : "Fetch ONVIF Profiles"}
                              </Button>
                            </span>
                          </Tooltip>
                          <Typography variant="caption" color="text.secondary">
                            Stream through ONVIF: auto-detect RTSP main &amp;
                            substream URIs and enable ONVIF
                          </Typography>
                        </Stack>
                      </Grid>
                    </Grid>

                    {profilesError ? (
                      <Alert
                        severity="error"
                        onClose={() => setProfilesError(null)}
                      >
                        {profilesError}
                      </Alert>
                    ) : null}

                    {onvifProfilesResult ? (
                      <Stack spacing={1.25}>
                        <Alert severity="success">
                          Resolved ONVIF port:{" "}
                          {onvifProfilesResult.resolved_port}
                          {deviceSummaryLabel ? ` · ${deviceSummaryLabel}` : ""}
                          {onvifProfilesResult.ptz_supported
                            ? " · PTZ supported"
                            : ""}
                          {onvifProfilesResult.profiles.length > 0
                            ? ` · ${onvifProfilesResult.profiles.length} profile${onvifProfilesResult.profiles.length === 1 ? "" : "s"} detected`
                            : ""}
                        </Alert>

                        {streamableProfiles.length > 0 ? (
                          <Grid container spacing={1.5}>
                            <Grid size={{ xs: 12, sm: 6 }}>
                              <TextField
                                select
                                label="ONVIF Main Profile"
                                value={selectedMainProfile}
                                onChange={(e) =>
                                  handleMainProfileSelect(e.target.value)
                                }
                                fullWidth
                                size="small"
                              >
                                {streamableProfiles.map((prof) => (
                                  <MenuItem key={prof.token} value={prof.token}>
                                    {formatProfileOptionLabel(prof)}
                                  </MenuItem>
                                ))}
                              </TextField>
                            </Grid>
                            <Grid size={{ xs: 12, sm: 6 }}>
                              <TextField
                                select
                                label="ONVIF Substream Profile"
                                value={selectedSubProfile}
                                onChange={(e) =>
                                  handleSubProfileSelect(e.target.value)
                                }
                                fullWidth
                                size="small"
                              >
                                <MenuItem value="">None</MenuItem>
                                {streamableProfiles.map((prof) => (
                                  <MenuItem key={prof.token} value={prof.token}>
                                    {formatProfileOptionLabel(prof)}
                                  </MenuItem>
                                ))}
                              </TextField>
                            </Grid>
                          </Grid>
                        ) : (
                          <Alert severity="warning">
                            Connected on ONVIF port{" "}
                            {onvifProfilesResult.resolved_port}, but no RTSP
                            media profiles were returned. Enter the Stream Path
                            manually below.
                          </Alert>
                        )}
                      </Stack>
                    ) : null}
                  </Stack>
                </Box>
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
                  helperText="Change channel=2, channel=3, etc. for NVR channels, or auto-fill via Fetch ONVIF Profiles"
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

            <Stack spacing={1.5}>
              <Stack
                direction="row"
                spacing={1}
                alignItems="center"
                flexWrap="wrap"
              >
                <Typography variant="subtitle2">
                  Detection, ONVIF &amp; Recording
                </Typography>
                <Chip
                  size="small"
                  variant="outlined"
                  color="primary"
                  label="Synced with Recording & Storage defaults"
                />
                {recordingDefaults?.mode_label ? (
                  <Typography variant="caption" color="text.secondary">
                    Default mode: {recordingDefaults.mode_label}
                  </Typography>
                ) : null}
              </Stack>

              <Grid container spacing={2} alignItems="center">
                <Grid size={{ xs: 12, sm: 6 }}>
                  <TextField
                    select
                    label="Motion Detector"
                    value={motionDetector}
                    onChange={(e) =>
                      setMotionDetectorOverride(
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
                  <Stack spacing={0.25}>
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
                          checked={enableOnvif}
                          onChange={(e) => setEnableOnvif(e.target.checked)}
                          size="small"
                        />
                      }
                      label="Enable ONVIF (PTZ / Imaging / Device)"
                    />
                    <FormControlLabel
                      control={
                        <Switch
                          checked={enableYolo}
                          onChange={(e) =>
                            setEnableYoloOverride(e.target.checked)
                          }
                          size="small"
                        />
                      }
                      label="Enable AI Detection (YOLO)"
                    />
                    <FormControlLabel
                      control={
                        <Switch
                          checked={triggerMotionRecording}
                          disabled={motionDetector === "none"}
                          onChange={(e) =>
                            setTriggerMotionRecordingOverride(e.target.checked)
                          }
                          size="small"
                        />
                      }
                      label="Record on Motion"
                    />
                    <FormControlLabel
                      control={
                        <Switch
                          checked={continuousRecording}
                          onChange={(e) =>
                            setContinuousRecordingOverride(e.target.checked)
                          }
                          size="small"
                        />
                      }
                      label="24/7 Continuous Recording"
                    />
                  </Stack>
                </Grid>
              </Grid>

              {continuousRecording &&
              recordingDefaults &&
              !globalContinuousStorageEnabled ? (
                <Alert severity="info">
                  Continuous Storage retention is currently off in Settings →
                  Recording &amp; Storage. Enable it there (and restart TNS) for
                  24/7 continuous footage to be retained.
                </Alert>
              ) : null}
            </Stack>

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
