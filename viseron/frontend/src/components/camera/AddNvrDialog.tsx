import { Renew, View, ViewOff } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Checkbox from "@mui/material/Checkbox";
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
import Typography from "@mui/material/Typography";
import { FormEvent, useMemo, useState } from "react";

import {
  BulkNvrPayload,
  FALLBACK_NVR_PRESETS,
  ProbedChannelResult,
  useAddNvrBulk,
  useNvrPresets,
  useProbeNvrChannels,
} from "lib/api/nvr";
import { useRecordingSettings } from "lib/api/recording";

interface AddNvrDialogProps {
  open: boolean;
  onClose: () => void;
  existingCameraIds?: string[];
}

const CHANNEL_COUNT_PRESETS = [4, 8, 16, 32];

function slugifyPrefix(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
}

function renderTemplatePreview(template: string, channel: number): string {
  const trimmed = template.trim();
  if (!trimmed) return "";
  const rendered = trimmed.replace(/\{ch(?::0(\d+)d)?\}/g, (_match, width) =>
    width
      ? String(channel).padStart(Number.parseInt(width, 10), "0")
      : String(channel),
  );
  return rendered.startsWith("/") ? rendered : `/${rendered}`;
}

export function AddNvrDialog({
  open,
  onClose,
  existingCameraIds = [],
}: AddNvrDialogProps) {
  const presetsQuery = useNvrPresets(open);
  const presets = presetsQuery.data?.presets ?? FALLBACK_NVR_PRESETS;
  const settingsQuery = useRecordingSettings(open);
  const probeMutation = useProbeNvrChannels();
  const addNvrMutation = useAddNvrBulk();

  const [nvrName, setNvrName] = useState("");
  const [prefix, setPrefix] = useState("");
  const [prefixEdited, setPrefixEdited] = useState(false);
  const [brandId, setBrandId] = useState("hikvision");
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [streamFormat, setStreamFormat] =
    useState<BulkNvrPayload["stream_format"]>("rtsp");
  const [pathTemplate, setPathTemplate] = useState(
    "/Streaming/Channels/{ch}01",
  );
  const [subPathTemplate, setSubPathTemplate] = useState(
    "/Streaming/Channels/{ch}02",
  );
  const [useSubstream, setUseSubstream] = useState(true);
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [startChannel, setStartChannel] = useState("1");
  const [endChannel, setEndChannel] = useState("4");
  const [selectedChannels, setSelectedChannels] = useState<number[]>([
    1, 2, 3, 4,
  ]);
  const [channelNames, setChannelNames] = useState<Record<number, string>>({});
  const [probeMap, setProbeMap] = useState<Record<number, ProbedChannelResult>>(
    {},
  );
  const [authFailed, setAuthFailed] = useState(false);

  const [motionDetectorOverride, setMotionDetectorOverride] = useState<
    BulkNvrPayload["motion_detector"] | null
  >(null);
  const [enableGo2rtc, setEnableGo2rtc] = useState(true);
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

  const activePreset = useMemo(
    () => presets.find((p) => p.id === brandId) ?? presets[0],
    [brandId, presets],
  );

  const effectivePrefix = prefixEdited
    ? prefix
    : slugifyPrefix(nvrName) || "nvr";
  const isPrefixValid = /^[a-z0-9_]+$/.test(effectivePrefix);

  const parsedPort = Number.parseInt(port, 10);
  const isPortValid =
    Number.isInteger(parsedPort) && parsedPort >= 1 && parsedPort <= 65535;

  const parsedStart = Math.max(
    1,
    Math.min(64, Number.parseInt(startChannel, 10) || 1),
  );
  const parsedEnd = Math.max(
    parsedStart,
    Math.min(64, Number.parseInt(endChannel, 10) || parsedStart),
  );

  const rangeChannels = useMemo(() => {
    const list: number[] = [];
    for (let ch = parsedStart; ch <= parsedEnd; ch += 1) {
      list.push(ch);
    }
    return list;
  }, [parsedStart, parsedEnd]);

  const existingSet = useMemo(
    () => new Set(existingCameraIds.map((id) => id.toLowerCase())),
    [existingCameraIds],
  );

  const activeSelectedInRange = useMemo(
    () =>
      selectedChannels.filter((ch) => {
        if (ch < parsedStart || ch > parsedEnd) return false;
        return !existingSet.has(`${effectivePrefix}_ch${ch}`);
      }),
    [effectivePrefix, existingSet, parsedEnd, parsedStart, selectedChannels],
  );

  const previewUrl = useMemo(() => {
    if (!host.trim() || !pathTemplate.trim()) return "";
    const scheme = streamFormat === "mjpeg" ? "http" : streamFormat;
    const samplePath = renderTemplatePreview(pathTemplate, parsedStart);
    const authPart = username.trim()
      ? `${encodeURIComponent(username.trim())}${password ? ":••••••" : ""}@`
      : "";
    return `${scheme}://${authPart}${host.trim()}:${isPortValid ? parsedPort : 554}${samplePath}`;
  }, [
    host,
    isPortValid,
    parsedPort,
    parsedStart,
    password,
    pathTemplate,
    streamFormat,
    username,
  ]);

  const applyChannelRange = (start: number, end: number) => {
    setStartChannel(String(start));
    setEndChannel(String(end));
    const list: number[] = [];
    for (let ch = start; ch <= end; ch += 1) {
      list.push(ch);
    }
    setSelectedChannels(list);
    setProbeMap({});
    setAuthFailed(false);
  };

  const handleBrandChange = (newBrandId: string) => {
    setBrandId(newBrandId);
    const found = presets.find((p) => p.id === newBrandId);
    if (found) {
      setPathTemplate(found.main_path_template);
      setSubPathTemplate(found.sub_path_template);
      setUseSubstream(Boolean(found.sub_path_template));
      setPort(String(found.default_port));
      setStreamFormat(found.default_stream_format);
      setProbeMap({});
      setAuthFailed(false);
    }
  };

  const toggleChannel = (ch: number) => {
    setSelectedChannels((prev) =>
      prev.includes(ch) ? prev.filter((item) => item !== ch) : [...prev, ch],
    );
  };

  const canProbe =
    host.trim().length > 0 &&
    pathTemplate.trim().length > 0 &&
    isPortValid &&
    rangeChannels.length > 0 &&
    rangeChannels.length <= 32 &&
    !probeMutation.isPending &&
    !addNvrMutation.isPending;

  const handleProbe = () => {
    if (!canProbe) return;
    setAuthFailed(false);
    probeMutation.mutate(
      {
        host: host.trim(),
        port: parsedPort,
        stream_format: streamFormat,
        path_template: pathTemplate.trim(),
        username: username.trim(),
        password,
        channels: rangeChannels,
        timeout_seconds: 5,
      },
      {
        onSuccess: (res) => {
          const nextMap: Record<number, ProbedChannelResult> = {};
          const onlineChs: number[] = [];
          res.channels.forEach((item) => {
            nextMap[item.channel] = item;
            if (item.status === "online") {
              onlineChs.push(item.channel);
            }
          });
          setProbeMap(nextMap);
          setAuthFailed(res.auth_failed);
          if (onlineChs.length > 0) {
            setSelectedChannels(onlineChs);
          }
        },
      },
    );
  };

  const resetRecordingOverrides = () => {
    setMotionDetectorOverride(null);
    setEnableYoloOverride(null);
    setTriggerMotionRecordingOverride(null);
    setContinuousRecordingOverride(null);
  };

  const resetForm = () => {
    setNvrName("");
    setPrefix("");
    setPrefixEdited(false);
    setHost("");
    setPassword("");
    setShowPassword(false);
    setChannelNames({});
    setProbeMap({});
    setAuthFailed(false);
    setEnableGo2rtc(true);
    resetRecordingOverrides();
    applyChannelRange(1, 4);
  };

  const canSubmit =
    nvrName.trim().length > 0 &&
    host.trim().length > 0 &&
    pathTemplate.trim().length > 0 &&
    isPrefixValid &&
    isPortValid &&
    activeSelectedInRange.length > 0 &&
    !addNvrMutation.isPending;

  const handleSubmit = (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) return;
    const sorted = [...activeSelectedInRange].sort((a, b) => a - b);
    addNvrMutation.mutate(
      {
        nvr_name: nvrName.trim(),
        identifier_prefix: effectivePrefix,
        brand: brandId,
        host: host.trim(),
        port: parsedPort,
        stream_format: streamFormat,
        path_template: pathTemplate.trim(),
        substream_path_template: subPathTemplate.trim(),
        use_substream: useSubstream && subPathTemplate.trim().length > 0,
        username: username.trim(),
        password,
        channels: sorted.map((ch) => ({
          channel: ch,
          name: (channelNames[ch] || "").trim() || `${nvrName.trim()} Ch ${ch}`,
          identifier: `${effectivePrefix}_ch${ch}`,
        })),
        enable_go2rtc: enableGo2rtc,
        motion_detector: motionDetector,
        enable_yolo: enableYolo,
        trigger_motion_recording:
          motionDetector !== "none" && triggerMotionRecording,
        continuous_recording: continuousRecording,
      },
      {
        onSuccess: () => {
          resetForm();
          onClose();
        },
      },
    );
  };

  const handleClose = () => {
    if (!addNvrMutation.isPending && !probeMutation.isPending) {
      resetRecordingOverrides();
      onClose();
    }
  };

  const probedCount = Object.keys(probeMap).length;
  const onlineCount = Object.values(probeMap).filter(
    (item) => item.status === "online",
  ).length;

  return (
    <Dialog open={open} onClose={handleClose} maxWidth="md" fullWidth>
      <form onSubmit={handleSubmit}>
        <DialogTitle>Add NVR / DVR (Multi-Channel)</DialogTitle>
        <DialogContent dividers>
          <Stack spacing={2}>
            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="NVR / DVR Name"
                  placeholder="e.g. Office Hikvision NVR"
                  value={nvrName}
                  onChange={(e) => setNvrName(e.target.value)}
                  fullWidth
                  required
                  autoFocus
                  size="small"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="ID Prefix"
                  value={effectivePrefix}
                  onChange={(e) => {
                    setPrefixEdited(true);
                    setPrefix(e.target.value.toLowerCase());
                  }}
                  fullWidth
                  required
                  size="small"
                  error={!isPrefixValid}
                  helperText={
                    isPrefixValid
                      ? `Creates ${effectivePrefix}_ch1, ${effectivePrefix}_ch2...`
                      : "Use lowercase letters, numbers, underscores"
                  }
                />
              </Grid>

              <Grid size={{ xs: 12 }}>
                <TextField
                  select
                  label="NVR / DVR Company (Brand Preset)"
                  value={brandId}
                  onChange={(e) => handleBrandChange(e.target.value)}
                  fullWidth
                  size="small"
                  helperText={activePreset?.notes}
                >
                  {presets.map((preset) => (
                    <MenuItem key={preset.id} value={preset.id}>
                      {preset.label}
                    </MenuItem>
                  ))}
                </TextField>
              </Grid>

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="NVR Host / IP Address"
                  placeholder="e.g. 192.168.1.100"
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
                      e.target.value as BulkNvrPayload["stream_format"],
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
                            aria-label="Toggle NVR password visibility"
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

              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Main Stream Path Template"
                  value={pathTemplate}
                  onChange={(e) => setPathTemplate(e.target.value)}
                  fullWidth
                  required
                  size="small"
                  helperText="Use {ch} (1, 2...) or {ch:02d} (01, 02...)"
                />
              </Grid>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Substream Path Template (Optional)"
                  value={subPathTemplate}
                  onChange={(e) => setSubPathTemplate(e.target.value)}
                  fullWidth
                  size="small"
                  helperText="Recommended for 8/16/32-channel NVRs"
                />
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
                  Ch {parsedStart} Preview: {previewUrl}
                </Typography>
              </Box>
            ) : null}

            <Divider />

            <Stack spacing={1.5}>
              <Stack
                direction={{ xs: "column", sm: "row" }}
                spacing={1.5}
                alignItems={{ xs: "stretch", sm: "center" }}
                justifyContent="space-between"
              >
                <Stack
                  direction="row"
                  spacing={1}
                  alignItems="center"
                  flexWrap="wrap"
                >
                  <Typography variant="subtitle2">Channels:</Typography>
                  {CHANNEL_COUNT_PRESETS.map((count) => (
                    <Chip
                      key={count}
                      label={`${count} ch`}
                      size="small"
                      color={
                        parsedStart === 1 && parsedEnd === count
                          ? "primary"
                          : "default"
                      }
                      onClick={() => applyChannelRange(1, count)}
                    />
                  ))}
                  <TextField
                    label="From"
                    type="number"
                    size="small"
                    value={startChannel}
                    onChange={(e) => {
                      const val = Number.parseInt(e.target.value, 10);
                      setStartChannel(e.target.value);
                      if (Number.isInteger(val) && val >= 1 && val <= 64) {
                        applyChannelRange(val, Math.max(val, parsedEnd));
                      }
                    }}
                    sx={{ width: 76 }}
                  />
                  <TextField
                    label="To"
                    type="number"
                    size="small"
                    value={endChannel}
                    onChange={(e) => {
                      const val = Number.parseInt(e.target.value, 10);
                      setEndChannel(e.target.value);
                      if (
                        Number.isInteger(val) &&
                        val >= parsedStart &&
                        val <= 64
                      ) {
                        applyChannelRange(parsedStart, val);
                      }
                    }}
                    sx={{ width: 76 }}
                  />
                </Stack>

                <Button
                  variant="outlined"
                  size="small"
                  startIcon={
                    probeMutation.isPending ? (
                      <CircularProgress size={14} />
                    ) : (
                      <Renew size={16} />
                    )
                  }
                  disabled={!canProbe}
                  onClick={handleProbe}
                >
                  {probeMutation.isPending
                    ? "Probing..."
                    : "Probe Online Channels"}
                </Button>
              </Stack>

              {authFailed ? (
                <Alert severity="error">
                  NVR returned 401 Unauthorized. Check your username and
                  password before adding channels.
                </Alert>
              ) : null}

              {probedCount > 0 && !authFailed ? (
                <Alert severity={onlineCount > 0 ? "success" : "warning"}>
                  Found {onlineCount} online channel
                  {onlineCount === 1 ? "" : "s"} out of {probedCount} probed.
                  {onlineCount === 0
                    ? " Try a different Brand Preset or verify the NVR IP/port."
                    : " Online channels have been auto-selected below."}
                </Alert>
              ) : null}

              <Stack direction="row" spacing={1} alignItems="center">
                <Button
                  size="small"
                  onClick={() => setSelectedChannels(rangeChannels)}
                >
                  Select All ({rangeChannels.length})
                </Button>
                {onlineCount > 0 ? (
                  <Button
                    size="small"
                    onClick={() =>
                      setSelectedChannels(
                        Object.values(probeMap)
                          .filter((r) => r.status === "online")
                          .map((r) => r.channel),
                      )
                    }
                  >
                    Select Online ({onlineCount})
                  </Button>
                ) : null}
                <Button size="small" onClick={() => setSelectedChannels([])}>
                  Clear
                </Button>
              </Stack>

              <Box
                sx={{
                  maxHeight: 220,
                  overflowY: "auto",
                  border: 1,
                  borderColor: "divider",
                  borderRadius: 1,
                  p: 1,
                }}
              >
                <Grid container spacing={1}>
                  {rangeChannels.map((ch) => {
                    const chId = `${effectivePrefix}_ch${ch}`;
                    const alreadyExists = existingSet.has(chId);
                    const checked =
                      !alreadyExists && selectedChannels.includes(ch);
                    const probe = probeMap[ch];
                    const defaultLabel = nvrName.trim()
                      ? `${nvrName.trim()} Ch ${ch}`
                      : `Channel ${ch}`;

                    return (
                      <Grid size={{ xs: 12, sm: 6 }} key={ch}>
                        <Stack
                          direction="row"
                          spacing={1}
                          alignItems="center"
                          sx={{
                            p: 0.5,
                            borderRadius: 1,
                            bgcolor: checked
                              ? "action.selected"
                              : "transparent",
                          }}
                        >
                          <Checkbox
                            size="small"
                            checked={checked}
                            disabled={alreadyExists}
                            onChange={() => toggleChannel(ch)}
                            slotProps={{
                              input: {
                                "aria-label": `Select channel ${ch}`,
                              },
                            }}
                          />
                          <TextField
                            size="small"
                            variant="standard"
                            disabled={alreadyExists}
                            placeholder={defaultLabel}
                            value={channelNames[ch] ?? ""}
                            onChange={(e) =>
                              setChannelNames((prev) => ({
                                ...prev,
                                [ch]: e.target.value,
                              }))
                            }
                            sx={{ flexGrow: 1 }}
                          />
                          {alreadyExists ? (
                            <Chip label="Exists" size="small" />
                          ) : probe ? (
                            <Chip
                              size="small"
                              color={
                                probe.status === "online"
                                  ? "success"
                                  : probe.status === "auth_error"
                                    ? "error"
                                    : "default"
                              }
                              label={
                                probe.status === "online"
                                  ? probe.width && probe.height
                                    ? `${probe.width}x${probe.height}`
                                    : "Online"
                                  : probe.status === "auth_error"
                                    ? "401"
                                    : "Offline"
                              }
                            />
                          ) : (
                            <Typography
                              variant="caption"
                              color="text.secondary"
                            >
                              Ch {ch}
                            </Typography>
                          )}
                        </Stack>
                      </Grid>
                    );
                  })}
                </Grid>
              </Box>
            </Stack>

            <Divider />

            <Stack spacing={1.5}>
              <Stack
                direction="row"
                spacing={1}
                alignItems="center"
                flexWrap="wrap"
              >
                <Typography variant="subtitle2">
                  Detection &amp; Recording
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
                <Grid size={{ xs: 12, sm: 5 }}>
                  <TextField
                    select
                    label="Motion Detector"
                    value={motionDetector}
                    onChange={(e) =>
                      setMotionDetectorOverride(
                        e.target.value as BulkNvrPayload["motion_detector"],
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
                <Grid size={{ xs: 12, sm: 7 }}>
                  <Stack spacing={0.25}>
                    <FormControlLabel
                      control={
                        <Switch
                          checked={
                            useSubstream && subPathTemplate.trim().length > 0
                          }
                          disabled={subPathTemplate.trim().length === 0}
                          onChange={(e) => setUseSubstream(e.target.checked)}
                          size="small"
                        />
                      }
                      label="Use Substream for Detection (recommended for multi-channel)"
                    />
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
          </Stack>
        </DialogContent>
        <DialogActions>
          <Button
            onClick={handleClose}
            disabled={addNvrMutation.isPending || probeMutation.isPending}
          >
            Cancel
          </Button>
          <Button type="submit" variant="contained" disabled={!canSubmit}>
            {addNvrMutation.isPending
              ? "Adding Channels..."
              : `Add ${activeSelectedInRange.length} Channel${activeSelectedInRange.length === 1 ? "" : "s"}`}
          </Button>
        </DialogActions>
      </form>
    </Dialog>
  );
}
