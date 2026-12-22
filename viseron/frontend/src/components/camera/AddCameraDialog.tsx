import { ChevronDown, Renew, Search, View, ViewOff } from "@carbon/icons-react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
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
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import {
  FormEvent,
  HTMLAttributes,
  Key,
  createElement,
  useMemo,
  useState,
} from "react";

import { AddCameraPayload, useAddCamera } from "lib/api/cameras";
import {
  OnvifDiscoveredDevice,
  OnvifProfileInfo,
  OnvifProfilesResponse,
  buildOnvifDiscoverPayload,
  extractOnvifErrorMessage,
  useDiscoverOnvif,
  useFetchOnvifProfiles,
} from "lib/api/onvif";
import { useRecordingSettings } from "lib/api/recording";
import { inferSubstreamPath } from "lib/streamUtils";

interface AddCameraDialogProps {
  open: boolean;
  onClose: () => void;
  existingCameraIds?: string[];
}

type ConnectionMode = "onvif" | "manual";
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

function formatDiscoveredDeviceLabel(device: OnvifDiscoveredDevice): string {
  const primary = (device.name || device.hardware || device.host).trim();
  const portSuffix =
    device.port && device.port !== 80 ? ` (ONVIF :${device.port})` : "";
  if (primary !== device.host) {
    return `${primary} — ${device.host}${portSuffix}`;
  }
  return `${device.host}${portSuffix}`;
}

function filterOnvifProfiles(
  options: OnvifProfileInfo[],
  inputValue: string,
  selected: OnvifProfileInfo | null,
): OnvifProfileInfo[] {
  const q = inputValue.trim().toLowerCase();
  if (
    !q ||
    (selected && q === formatProfileOptionLabel(selected).toLowerCase())
  ) {
    return options;
  }
  return options.filter((prof) =>
    [
      prof.name,
      prof.token,
      prof.width && prof.height ? `${prof.width}x${prof.height}` : "",
      prof.encoding ?? "",
      prof.rtsp_path,
    ].some((field) => field.toLowerCase().includes(q)),
  );
}

function renderOnvifProfileOption(
  optionProps: HTMLAttributes<HTMLLIElement> & { key?: Key },
  option: OnvifProfileInfo,
) {
  return createElement(
    "li",
    optionProps,
    <Stack spacing={0.15} sx={{ py: 0.25 }}>
      <Typography variant="body2" fontWeight={500}>
        {formatProfileOptionLabel(option)}
      </Typography>
      <Typography variant="caption" color="text.secondary">
        {option.rtsp_port && option.rtsp_port !== 554
          ? `${option.rtsp_path} · RTSP :${option.rtsp_port}`
          : option.rtsp_path}
      </Typography>
    </Stack>,
  );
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

  const [connectionMode, setConnectionMode] = useState<ConnectionMode>("onvif");
  const [name, setName] = useState("");
  const [nameAutoFilled, setNameAutoFilled] = useState(false);
  const [identifier, setIdentifier] = useState("");
  const [idEditedManually, setIdEditedManually] = useState(false);
  const [host, setHost] = useState("");
  const [port, setPort] = useState("554");
  const [streamFormat, setStreamFormat] =
    useState<AddCameraPayload["stream_format"]>("rtsp");
  const [path, setPath] = useState("/video/live?channel=1&subtype=0");
  const [substreamPath, setSubstreamPath] = useState(
    "/video/live?channel=1&subtype=1",
  );
  const [substreamEditedManually, setSubstreamEditedManually] = useState(false);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [enableOnvif, setEnableOnvif] = useState(true);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [onvifPortMode, setOnvifPortMode] = useState<OnvifPortMode>("auto");
  const [onvifManualPort, setOnvifManualPort] = useState("80");
  const [discoveredDevices, setDiscoveredDevices] = useState<
    OnvifDiscoveredDevice[]
  >([]);
  const [scanSubnets, setScanSubnets] = useState("");
  const [selectedDiscoveredDevice, setSelectedDiscoveredDevice] =
    useState<OnvifDiscoveredDevice | null>(null);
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
  const motionDetector = motionDetectorOverride ?? "none";
  const enableYolo = enableYoloOverride ?? false;
  const triggerMotionRecording =
    motionDetector !== "none" && (triggerMotionRecordingOverride ?? false);
  const continuousRecording = continuousRecordingOverride ?? false;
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

  const streamableProfiles = useMemo(
    () =>
      (onvifProfilesResult?.profiles ?? []).filter((p) => Boolean(p.rtsp_path)),
    [onvifProfilesResult],
  );

  const selectedMainProfileObj = useMemo(
    () =>
      streamableProfiles.find((p) => p.token === selectedMainProfile) ?? null,
    [selectedMainProfile, streamableProfiles],
  );

  const selectedSubProfileObj = useMemo(
    () =>
      streamableProfiles.find((p) => p.token === selectedSubProfile) ?? null,
    [selectedSubProfile, streamableProfiles],
  );

  const effectivePath =
    connectionMode === "onvif"
      ? (selectedMainProfileObj?.rtsp_path ?? "").trim()
      : path.trim();

  const effectiveSubPath =
    connectionMode === "onvif"
      ? (selectedSubProfileObj?.rtsp_path ?? "").trim()
      : substreamPath.trim();

  const effectivePort =
    connectionMode === "onvif"
      ? selectedMainProfileObj?.rtsp_port &&
        selectedMainProfileObj.rtsp_port > 0
        ? selectedMainProfileObj.rtsp_port
        : onvifProfilesResult?.recommended_rtsp_port &&
            onvifProfilesResult.recommended_rtsp_port > 0
          ? onvifProfilesResult.recommended_rtsp_port
          : 554
      : isPortValid
        ? parsedPort
        : 554;

  const canSubmit =
    connectionMode === "onvif"
      ? name.trim().length > 0 &&
        host.trim().length > 0 &&
        onvifProfilesResult !== null &&
        effectivePath.length > 0 &&
        isIdValid &&
        (!enableOnvif || onvifPortMode === "auto" || isOnvifPortValid) &&
        !isDuplicateId &&
        !addCamera.isPending
      : name.trim().length > 0 &&
        host.trim().length > 0 &&
        effectivePath.length > 0 &&
        isIdValid &&
        isPortValid &&
        (!enableOnvif || onvifPortMode === "auto" || isOnvifPortValid) &&
        !isDuplicateId &&
        !addCamera.isPending;

  const previewUrl = useMemo(() => {
    const trimmedHost = host.trim();
    if (!trimmedHost || !effectivePath) {
      return "";
    }
    const scheme =
      connectionMode === "onvif"
        ? "rtsp"
        : streamFormat === "mjpeg"
          ? "http"
          : streamFormat;
    const normPath = effectivePath.startsWith("/")
      ? effectivePath
      : `/${effectivePath}`;
    const authPart = username.trim()
      ? `${encodeURIComponent(username.trim())}${password ? ":••••••" : ""}@`
      : "";
    return `${scheme}://${authPart}${trimmedHost}:${effectivePort}${normPath}`;
  }, [
    connectionMode,
    effectivePath,
    effectivePort,
    host,
    password,
    streamFormat,
    username,
  ]);

  const substreamPreviewUrl = useMemo(() => {
    const trimmedHost = host.trim();
    if (!trimmedHost || !effectiveSubPath) {
      return "";
    }
    const scheme =
      connectionMode === "onvif"
        ? "rtsp"
        : streamFormat === "mjpeg"
          ? "http"
          : streamFormat;
    const normPath = effectiveSubPath.startsWith("/")
      ? effectiveSubPath
      : `/${effectiveSubPath}`;
    const authPart = username.trim()
      ? `${encodeURIComponent(username.trim())}${password ? ":••••••" : ""}@`
      : "";
    const subPort =
      connectionMode === "onvif"
        ? selectedSubProfileObj?.rtsp_port &&
          selectedSubProfileObj.rtsp_port > 0
          ? selectedSubProfileObj.rtsp_port
          : effectivePort
        : effectivePort;
    return `${scheme}://${authPart}${trimmedHost}:${subPort}${normPath}`;
  }, [
    connectionMode,
    effectivePort,
    effectiveSubPath,
    host,
    password,
    selectedSubProfileObj,
    streamFormat,
    username,
  ]);

  const resetRecordingOverrides = () => {
    setMotionDetectorOverride(null);
    setEnableYoloOverride(null);
    setTriggerMotionRecordingOverride(null);
    setContinuousRecordingOverride(null);
    setAdvancedOpen(false);
  };

  const resetForm = () => {
    setConnectionMode("onvif");
    setName("");
    setNameAutoFilled(false);
    setIdentifier("");
    setIdEditedManually(false);
    setHost("");
    setPort("554");
    setStreamFormat("rtsp");
    setPath("/video/live?channel=1&subtype=0");
    setSubstreamPath("/video/live?channel=1&subtype=1");
    setSubstreamEditedManually(false);
    setUsername("");
    setPassword("");
    setShowPassword(false);
    setEnableOnvif(true);
    setOnvifPortMode("auto");
    setOnvifManualPort("80");
    setDiscoveredDevices([]);
    setScanSubnets("");
    setSelectedDiscoveredDevice(null);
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

  const handleConnectionModeChange = (
    _event: unknown,
    nextMode: ConnectionMode | null,
  ) => {
    if (!nextMode || nextMode === connectionMode) {
      return;
    }
    setConnectionMode(nextMode);
    setProfilesError(null);
    setDiscoverError(null);
  };

  const handleScanLan = () => {
    setDiscoverError(null);
    setSelectedDiscoveredDevice(null);
    discoverOnvif.mutate(buildOnvifDiscoverPayload(scanSubnets, host), {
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
    });
  };

  const handleSelectDiscoveredDevice = (
    device: OnvifDiscoveredDevice | null,
  ) => {
    setSelectedDiscoveredDevice(device);
    if (!device) {
      return;
    }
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
    if ((!name.trim() || nameAutoFilled) && candidateName) {
      setName(candidateName);
      setNameAutoFilled(true);
    }
    if (idEditedManually && !identifier.trim() && candidateName) {
      setIdentifier(slugifyCameraId(candidateName) || suggestedId);
    }
    setOnvifProfilesResult(null);
    setSelectedMainProfile("");
    setSelectedSubProfile("");
    setProfilesError(null);
    setPort("554");
    fetchProfiles.reset();
  };

  const handleHostChange = (nextHost: string) => {
    setHost(nextHost);
    const trimmed = nextHost.trim();
    if (selectedDiscoveredDevice && trimmed !== selectedDiscoveredDevice.host) {
      setSelectedDiscoveredDevice(null);
    }
    if (onvifProfilesResult && trimmed !== onvifProfilesResult.host) {
      setOnvifProfilesResult(null);
      setSelectedMainProfile("");
      setSelectedSubProfile("");
      setProfilesError(null);
      fetchProfiles.reset();
    }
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

          const validProfiles = (data.profiles ?? []).filter((p) =>
            Boolean(p.rtsp_path),
          );
          const matchedMain =
            validProfiles.find((p) => p.token === data.recommended_main_profile)
              ?.token ||
            validProfiles.find(
              (p) => p.rtsp_path === data.recommended_main_path,
            )?.token ||
            validProfiles[0]?.token ||
            "";
          const matchedSub =
            validProfiles.find(
              (p) => p.token === data.recommended_substream_profile,
            )?.token ||
            validProfiles.find(
              (p) => p.rtsp_path === data.recommended_substream_path,
            )?.token ||
            "";
          setSelectedMainProfile(matchedMain);
          setSelectedSubProfile(matchedSub);

          const chosenMain = validProfiles.find((p) => p.token === matchedMain);
          if (chosenMain?.rtsp_path) {
            setPath(chosenMain.rtsp_path);
          }
          const chosenSub = validProfiles.find((p) => p.token === matchedSub);
          setSubstreamPath(chosenSub?.rtsp_path ?? "");
          const nextPort =
            chosenMain?.rtsp_port && chosenMain.rtsp_port > 0
              ? chosenMain.rtsp_port
              : data.recommended_rtsp_port && data.recommended_rtsp_port > 0
                ? data.recommended_rtsp_port
                : null;
          if (nextPort) {
            setPort(String(nextPort));
          }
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

  const handleMainProfileSelect = (profile: OnvifProfileInfo | null) => {
    setSelectedMainProfile(profile?.token ?? "");
    if (profile?.rtsp_path) {
      setPath(profile.rtsp_path);
    }
    if (profile?.rtsp_port && profile.rtsp_port > 0) {
      setPort(String(profile.rtsp_port));
    }
  };

  const handleSubProfileSelect = (profile: OnvifProfileInfo | null) => {
    setSelectedSubProfile(profile?.token ?? "");
    setSubstreamPath(profile?.rtsp_path ?? "");
  };

  const handleSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (!canSubmit) {
      return;
    }
    if (enableOnvif && onvifPortMode === "manual" && !isOnvifPortValid) {
      return;
    }
    const normalizedPath = effectivePath.startsWith("/")
      ? effectivePath
      : `/${effectivePath}`;
    try {
      await addCamera.mutateAsync({
        identifier: effectiveId,
        name: name.trim(),
        host: host.trim(),
        port: effectivePort,
        path: normalizedPath,
        stream_format: connectionMode === "onvif" ? "rtsp" : streamFormat,
        username: username.trim(),
        password,
        substream_path: effectiveSubPath,
        enable_go2rtc: true,
        motion_detector: motionDetector,
        enable_yolo: enableYolo,
        trigger_motion_recording:
          motionDetector !== "none" && triggerMotionRecording,
        continuous_recording: continuousRecording,
        enable_onvif: enableOnvif,
        onvif_port: onvifPortMode === "auto" ? "auto" : parsedOnvifPort,
      });
      resetForm();
      onClose();
    } catch {
      // Failure toast is handled by useAddCamera onError.
    }
  };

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
            <ToggleButtonGroup
              value={connectionMode}
              exclusive
              size="small"
              fullWidth
              color="primary"
              aria-label="Camera connection mode"
              onChange={handleConnectionModeChange}
              sx={{
                "& .MuiToggleButton-root": {
                  textTransform: "none",
                  fontWeight: 600,
                },
              }}
            >
              <ToggleButton value="onvif">ONVIF</ToggleButton>
              <ToggleButton value="manual">Manual RTSP</ToggleButton>
            </ToggleButtonGroup>

            {connectionMode === "onvif" ? (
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

                <TextField
                  label="Target Subnet / IP (optional)"
                  placeholder="e.g. 192.168.11.0/24 or 192.168.11.75"
                  value={scanSubnets}
                  onChange={(e) => setScanSubnets(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleScanLan();
                    }
                  }}
                  fullWidth
                  size="small"
                  helperText="Leave blank to auto-scan local LAN, ARP neighbors, and known camera subnets."
                />

                {discoverError ? (
                  <Alert
                    severity="error"
                    onClose={() => setDiscoverError(null)}
                  >
                    {discoverError}
                  </Alert>
                ) : null}

                {hasScannedOnvif && discoveredDevices.length === 0 ? (
                  <Alert severity="info">
                    No ONVIF cameras responded on the local network. Enter the
                    camera Host / IP manually below to fetch ONVIF profiles, or
                    switch to Manual RTSP.
                  </Alert>
                ) : null}

                {discoveredDevices.length > 0 ? (
                  <Autocomplete<OnvifDiscoveredDevice>
                    size="small"
                    options={discoveredDevices}
                    value={selectedDiscoveredDevice}
                    onChange={(_event, nextDevice) =>
                      handleSelectDiscoveredDevice(nextDevice)
                    }
                    isOptionEqualToValue={(option, value) =>
                      option.host === value.host && option.port === value.port
                    }
                    getOptionLabel={formatDiscoveredDeviceLabel}
                    filterOptions={(options, { inputValue }) => {
                      const q = inputValue.trim().toLowerCase();
                      if (
                        !q ||
                        (selectedDiscoveredDevice &&
                          q ===
                            formatDiscoveredDeviceLabel(
                              selectedDiscoveredDevice,
                            ).toLowerCase())
                      ) {
                        return options;
                      }
                      return options.filter((dev) =>
                        [
                          dev.host,
                          dev.name ?? "",
                          dev.hardware ?? "",
                          dev.hostname ?? "",
                          dev.location ?? "",
                          String(dev.port),
                        ].some((field) => field.toLowerCase().includes(q)),
                      );
                    }}
                    renderOption={(optionProps, option) =>
                      createElement(
                        "li",
                        optionProps,
                        <Stack spacing={0.15} sx={{ py: 0.25 }}>
                          <Typography variant="body2" fontWeight={500}>
                            {(
                              option.name ||
                              option.hardware ||
                              option.host
                            ).trim()}
                          </Typography>
                          <Typography variant="caption" color="text.secondary">
                            {`IP: ${option.host} · ONVIF port ${option.port}${option.hardware ? ` · ${option.hardware}` : ""}`}
                          </Typography>
                        </Stack>,
                      )
                    }
                    renderInput={(params) => (
                      <TextField
                        {...params}
                        label={`Discovered ONVIF Devices (${discoveredDevices.length})`}
                        placeholder="Search by IP, name, or model..."
                        size="small"
                      />
                    )}
                  />
                ) : null}
              </Stack>
            ) : null}

            <Grid container spacing={2}>
              <Grid size={{ xs: 12, sm: 6 }}>
                <TextField
                  label="Camera Name"
                  placeholder="e.g. Entrance Cam"
                  value={name}
                  onChange={(e) => {
                    setName(e.target.value);
                    setNameAutoFilled(false);
                  }}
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

              <Grid
                size={{
                  xs: 12,
                  sm: connectionMode === "onvif" ? 12 : 6,
                }}
              >
                <TextField
                  label="Host / IP Address"
                  placeholder="e.g. 192.168.11.24"
                  value={host}
                  onChange={(e) => handleHostChange(e.target.value)}
                  fullWidth
                  required
                  size="small"
                />
              </Grid>

              {connectionMode === "manual" ? (
                <>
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
                </>
              ) : null}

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

              {connectionMode === "onvif" ? (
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
                                setOnvifPortMode(
                                  e.target.value as OnvifPortMode,
                                )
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
                              onChange={(e) =>
                                setOnvifManualPort(e.target.value)
                              }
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
                            <Typography
                              variant="caption"
                              color="text.secondary"
                            >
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

                      {!onvifProfilesResult && !profilesError ? (
                        <Alert severity="info">
                          Click &apos;Fetch ONVIF Profiles&apos; above to select
                          an ONVIF stream profile, or switch to Manual RTSP.
                        </Alert>
                      ) : null}

                      {onvifProfilesResult ? (
                        <Stack spacing={1.25}>
                          <Alert severity="success">
                            Resolved ONVIF port:{" "}
                            {onvifProfilesResult.resolved_port}
                            {deviceSummaryLabel
                              ? ` · ${deviceSummaryLabel}`
                              : ""}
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
                                <Autocomplete<OnvifProfileInfo>
                                  size="small"
                                  options={streamableProfiles}
                                  value={selectedMainProfileObj}
                                  onChange={(_event, nextProfile) =>
                                    handleMainProfileSelect(nextProfile)
                                  }
                                  isOptionEqualToValue={(option, value) =>
                                    option.token === value.token
                                  }
                                  getOptionLabel={formatProfileOptionLabel}
                                  filterOptions={(options, { inputValue }) =>
                                    filterOnvifProfiles(
                                      options,
                                      inputValue,
                                      selectedMainProfileObj,
                                    )
                                  }
                                  renderOption={renderOnvifProfileOption}
                                  renderInput={(params) => (
                                    <TextField
                                      {...params}
                                      label="ONVIF Main Profile"
                                      placeholder="Search profile by name, resolution, path..."
                                      size="small"
                                    />
                                  )}
                                />
                              </Grid>
                              <Grid size={{ xs: 12, sm: 6 }}>
                                <Autocomplete<OnvifProfileInfo>
                                  size="small"
                                  options={streamableProfiles}
                                  value={selectedSubProfileObj}
                                  onChange={(_event, nextProfile) =>
                                    handleSubProfileSelect(nextProfile)
                                  }
                                  isOptionEqualToValue={(option, value) =>
                                    option.token === value.token
                                  }
                                  getOptionLabel={formatProfileOptionLabel}
                                  filterOptions={(options, { inputValue }) =>
                                    filterOnvifProfiles(
                                      options,
                                      inputValue,
                                      selectedSubProfileObj,
                                    )
                                  }
                                  renderOption={renderOnvifProfileOption}
                                  renderInput={(params) => (
                                    <TextField
                                      {...params}
                                      label="ONVIF Substream Profile"
                                      placeholder="Optional — search or clear for None..."
                                      size="small"
                                    />
                                  )}
                                />
                              </Grid>
                            </Grid>
                          ) : (
                            <Alert severity="warning">
                              Connected on ONVIF port{" "}
                              {onvifProfilesResult.resolved_port}, but no RTSP
                              media profiles were returned. Switch to Manual
                              RTSP to enter the Stream Path manually.
                            </Alert>
                          )}
                        </Stack>
                      ) : null}
                    </Stack>
                  </Box>
                </Grid>
              ) : (
                <>
                  <Grid size={{ xs: 12 }}>
                    <TextField
                      label="Stream Path"
                      placeholder="/video/live?channel=2&subtype=0"
                      value={path}
                      onChange={(e) => {
                        const nextPath = e.target.value;
                        setPath(nextPath);
                        if (!substreamEditedManually) {
                          setSubstreamPath(inferSubstreamPath(nextPath));
                        }
                      }}
                      fullWidth
                      required
                      size="small"
                      helperText="Change channel=2, channel=3, etc. for NVR channels, or use ONVIF mode to auto-detect"
                    />
                  </Grid>

                  <Grid size={{ xs: 12 }}>
                    <TextField
                      label="Substream Path (Optional)"
                      placeholder="/video/live?channel=2&subtype=1"
                      value={substreamPath}
                      onChange={(e) => {
                        setSubstreamEditedManually(true);
                        setSubstreamPath(e.target.value);
                      }}
                      fullWidth
                      size="small"
                      helperText="Auto-filled for Auto SD/HD Live Grid & low-CPU detection (clear if single-stream camera)"
                    />
                  </Grid>
                </>
              )}
            </Grid>

            <Divider />

            <Stack spacing={1.25}>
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

              <Accordion
                variant="outlined"
                expanded={advancedOpen}
                onChange={(_event, expanded) => setAdvancedOpen(expanded)}
                slotProps={{ transition: { unmountOnExit: true } }}
                data-testid="advanced-recording-ai-accordion"
              >
                <AccordionSummary expandIcon={<ChevronDown size={18} />}>
                  <Typography variant="subtitle2">
                    Advanced Recording &amp; AI
                  </Typography>
                </AccordionSummary>
                <AccordionDetails>
                  <Stack spacing={1.5}>
                    <Grid container spacing={2} alignItems="center">
                      <Grid size={{ xs: 12, sm: 6 }}>
                        <TextField
                          select
                          label="Motion Detector"
                          value={motionDetector}
                          onChange={(e) =>
                            setMotionDetectorOverride(
                              e.target
                                .value as AddCameraPayload["motion_detector"],
                            )
                          }
                          fullWidth
                          size="small"
                        >
                          <MenuItem value="onvif">
                            ONVIF Camera / NVR Hardware Events (Ultra-Low CPU,
                            Auto-Fallback to MOG2)
                          </MenuItem>
                          <MenuItem value="mog2">
                            MOG2 (Local Hardware-Accelerated Video Analysis)
                          </MenuItem>
                          <MenuItem value="background_subtractor">
                            Background Subtractor (Local Video Analysis)
                          </MenuItem>
                          <MenuItem value="none">None</MenuItem>
                        </TextField>
                      </Grid>
                      <Grid size={{ xs: 12, sm: 6 }}>
                        <Stack spacing={0.25}>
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
                                  setTriggerMotionRecordingOverride(
                                    e.target.checked,
                                  )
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
                                  setContinuousRecordingOverride(
                                    e.target.checked,
                                  )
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
                        Continuous Storage retention is currently off in
                        Settings → Recording &amp; Storage. Enable it there (and
                        restart TNS) for 24/7 continuous footage to be retained.
                      </Alert>
                    ) : null}
                  </Stack>
                </AccordionDetails>
              </Accordion>

              <Typography variant="caption" color="text.secondary">
                Everything starts Off for instant Live View — enable Recording,
                Motion, or AI anytime here or in Settings → Recording
              </Typography>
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
                <Typography
                  variant="caption"
                  color="text.secondary"
                  sx={{ display: "block" }}
                >
                  Stream URL: {previewUrl}
                </Typography>
                {substreamPreviewUrl ? (
                  <Typography
                    variant="caption"
                    color="text.secondary"
                    sx={{ display: "block", mt: 0.25 }}
                  >
                    Substream URL: {substreamPreviewUrl}
                  </Typography>
                ) : null}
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
