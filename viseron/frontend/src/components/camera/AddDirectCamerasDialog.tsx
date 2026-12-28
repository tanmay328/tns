import { CheckmarkFilled, Search, WarningAlt } from "@carbon/icons-react";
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
import FormControlLabel from "@mui/material/FormControlLabel";
import Grid from "@mui/material/Grid";
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemButton from "@mui/material/ListItemButton";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import MenuItem from "@mui/material/MenuItem";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Step from "@mui/material/Step";
import StepLabel from "@mui/material/StepLabel";
import Stepper from "@mui/material/Stepper";
import TextField from "@mui/material/TextField";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";

import { ActivatedCameras } from "components/camera/ActivateCamerasDialog";
import {
  ConnectCandidate,
  ConnectStep,
  useConnectStep,
} from "components/camera/ConnectStep";
import {
  RecordingAiOptions,
  RecordingAiValues,
} from "components/camera/RecordingAiOptions";
import { StreamPreview } from "components/camera/StreamPreview";
import { CameraDevice, useCameraDevices } from "lib/api/cameras";
import {
  BulkAddResponse,
  BulkCamera,
  useAddCamerasBulk,
  useRecorderCameras,
} from "lib/api/direct";
import {
  OnvifDiscoveredDevice,
  extractOnvifErrorMessage,
  useDiscoverOnvif,
} from "lib/api/onvif";
import { uniqueCameraId } from "lib/cameraIds";
import {
  ConnectedStream,
  describeStream,
  looksLikeRecorder,
  parseTypedTargets,
} from "lib/directCameras";
import { namedCameras } from "lib/helpers/cameraNames";

const STEPS = ["Find cameras", "Sign in", "Review", "Done"];

type FindMode = "scan" | "ips";

interface FoundCamera {
  host: string;
  name: string;
  onvifPort: number | null;
  onvifUuid: string | null;
  answered: boolean;
  recorder: boolean;
}

interface ReviewEdits {
  name?: string;
  mainPath?: string;
  subPath?: string;
}

function toFoundCamera(device: OnvifDiscoveredDevice): FoundCamera {
  return {
    host: device.host,
    name: (device.name || device.hardware || device.host).trim(),
    onvifPort: device.onvif_available === false ? null : device.port || null,
    onvifUuid: device.onvif_uuid ?? null,
    answered: true,
    recorder: looksLikeRecorder(device),
  };
}

function unansweredCamera(host: string): FoundCamera {
  return {
    host,
    name: host,
    onvifPort: null,
    onvifUuid: null,
    answered: false,
    recorder: false,
  };
}

/** Name of the TNS device a found camera already belongs to, if any. */
export function findExistingDevice(
  devices: CameraDevice[] | undefined,
  camera: { host: string; onvifUuid?: string | null; serial?: string | null },
): string | null {
  const match = devices?.find(
    (device) =>
      device.host.toLowerCase() === camera.host.toLowerCase() ||
      (camera.onvifUuid && device.info?.onvif_uuid === camera.onvifUuid) ||
      (camera.serial && device.info?.serial === camera.serial),
  );
  return match?.name ?? null;
}

function defaultName(
  camera: FoundCamera,
  stream: ConnectedStream,
  isShared: (name: string) => boolean,
): string {
  const base =
    camera.name !== camera.host ? camera.name : stream.device.model || "Camera";
  return isShared(base) || base === "Camera"
    ? `${base} ${camera.host.split(".").pop()}`
    : base;
}

function FindStep({
  cameras,
  devices,
  selected,
  onSelect,
  onFound,
}: {
  cameras: FoundCamera[] | null;
  devices: CameraDevice[] | undefined;
  selected: ReadonlySet<string>;
  onSelect: (hosts: Set<string>) => void;
  onFound: (cameras: FoundCamera[]) => void;
}) {
  const discover = useDiscoverOnvif();
  const [mode, setMode] = useState<FindMode>("scan");
  const [ipText, setIpText] = useState("");
  const [filter, setFilter] = useState("");

  const visible = useMemo(() => {
    const query = filter.trim().toLowerCase();
    return (cameras ?? []).filter(
      (camera) =>
        !query ||
        camera.host.includes(query) ||
        camera.name.toLowerCase().includes(query),
    );
  }, [cameras, filter]);
  const onRecorder = useRecorderCameras(
    (devices ?? [])
      .filter((device) => device.role === "nvr")
      .map((device) => device.host),
  );
  const available = visible.filter(
    (camera) => !findExistingDevice(devices, camera),
  );
  const doubled = available.filter((camera) => onRecorder.has(camera.host));
  // Cameras the recorder already shows can be ticked one by one, not in bulk.
  const selectable = available.filter((camera) => !onRecorder.has(camera.host));
  const allSelected =
    selectable.length > 0 &&
    selectable.every((camera) => selected.has(camera.host));

  const handleFind = () => {
    const typed = mode === "ips" ? parseTypedTargets(ipText) : null;
    const typedOnly = (typed?.hosts ?? []).map(unansweredCamera);
    if (typed && typed.subnets.length === 0) {
      onFound(typedOnly);
      return;
    }
    discover.mutate(
      {
        include_rtsp_hosts: true,
        ...(typed ? { subnets: typed.subnets } : {}),
      },
      {
        onSuccess: ({ devices: answers }) => {
          const byHost = new Map<string, FoundCamera>();
          [...answers.map(toFoundCamera), ...typedOnly].forEach((camera) => {
            if (!byHost.has(camera.host)) {
              byHost.set(camera.host, camera);
            }
          });
          onFound([...byHost.values()]);
        },
      },
    );
  };

  const toggle = (hosts: string[], checked: boolean) => {
    const next = new Set(selected);
    hosts.forEach((host) => (checked ? next.add(host) : next.delete(host)));
    onSelect(next);
  };

  return (
    <Stack spacing={2}>
      <ToggleButtonGroup
        value={mode}
        exclusive
        size="small"
        color="primary"
        aria-label="How to find cameras"
        onChange={(_event, next: FindMode | null) => next && setMode(next)}
        sx={{ "& .MuiToggleButton-root": { textTransform: "none", px: 2 } }}
      >
        <ToggleButton value="scan">Scan network</ToggleButton>
        <ToggleButton value="ips">Enter IP addresses</ToggleButton>
      </ToggleButtonGroup>
      <Stack
        direction={{ xs: "column", sm: "row" }}
        spacing={1.5}
        alignItems={{ xs: "stretch", sm: "flex-start" }}
      >
        {mode === "ips" ? (
          <TextField
            label="IP addresses or ranges"
            size="small"
            fullWidth
            multiline
            maxRows={4}
            value={ipText}
            onChange={(e) => setIpText(e.target.value)}
            helperText="Single addresses, a range like 10.0.0.20-40, or a subnet like 10.0.0.0/24"
          />
        ) : (
          <Typography
            variant="body2"
            color="text.secondary"
            sx={{ flex: 1, alignSelf: "center" }}
          >
            Looks for cameras on the networks this PC is connected to.
          </Typography>
        )}
        <Button
          variant={cameras ? "outlined" : "contained"}
          startIcon={
            discover.isPending ? (
              <CircularProgress size={16} color="inherit" />
            ) : (
              <Search size={16} />
            )
          }
          disabled={discover.isPending || (mode === "ips" && !ipText.trim())}
          onClick={handleFind}
          sx={{ flexShrink: 0 }}
        >
          {discover.isPending
            ? "Searching..."
            : cameras
              ? "Search again"
              : "Find cameras"}
        </Button>
      </Stack>
      {discover.isError ? (
        <Alert severity="error">
          {extractOnvifErrorMessage(discover.error, "The search failed")}
        </Alert>
      ) : null}
      {cameras && cameras.length === 0 ? (
        <Alert severity="info">
          No cameras answered. Check that they are powered and on the same
          network as this PC, or enter their IP addresses.
        </Alert>
      ) : null}
      {cameras && cameras.length > 0 ? (
        <>
          <Stack
            direction="row"
            alignItems="center"
            justifyContent="space-between"
            spacing={2}
          >
            <FormControlLabel
              control={
                <Checkbox
                  size="small"
                  checked={allSelected}
                  indeterminate={
                    !allSelected &&
                    selectable.some((camera) => selected.has(camera.host))
                  }
                  disabled={selectable.length === 0}
                  onChange={(e) =>
                    toggle(
                      selectable.map((camera) => camera.host),
                      e.target.checked,
                    )
                  }
                />
              }
              label={`Select all (${selectable.length})`}
            />
            <TextField
              label="Filter"
              size="small"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
          </Stack>
          {doubled.length > 0 ? (
            <Alert severity="info">
              {`${namedCameras(doubled.map((camera) => camera.name || camera.host))} ${doubled.length === 1 ? "is" : "are"} already in TNS through your NVR / DVR.`}{" "}
              Adding them here would show and record them twice. To connect them
              directly, use Move to direct on the NVR / DVR instead.
            </Alert>
          ) : null}
          <Paper variant="outlined" sx={{ maxHeight: 340, overflowY: "auto" }}>
            <List dense disablePadding>
              {visible.map((camera) => {
                const existing = findExistingDevice(devices, camera);
                const recorderChannel = onRecorder.get(camera.host);
                return (
                  <ListItem
                    key={camera.host}
                    disablePadding
                    divider
                    secondaryAction={
                      <Chip
                        size="small"
                        variant="outlined"
                        color={
                          existing
                            ? "default"
                            : camera.recorder || recorderChannel
                              ? "warning"
                              : camera.answered
                                ? "success"
                                : "default"
                        }
                        label={
                          existing
                            ? `Already added: ${existing}`
                            : recorderChannel
                              ? `On the NVR as ${recorderChannel}`
                              : camera.recorder
                                ? "Looks like an NVR / DVR"
                                : !camera.answered
                                  ? "No answer yet"
                                  : camera.onvifPort
                                    ? "New"
                                    : "New · ONVIF off"
                        }
                      />
                    }
                  >
                    <ListItemButton
                      disabled={Boolean(existing)}
                      onClick={() =>
                        toggle([camera.host], !selected.has(camera.host))
                      }
                    >
                      <ListItemIcon sx={{ minWidth: 40 }}>
                        <Checkbox
                          edge="start"
                          size="small"
                          tabIndex={-1}
                          disableRipple
                          checked={selected.has(camera.host)}
                          slotProps={{
                            input: { "aria-label": `Select ${camera.host}` },
                          }}
                        />
                      </ListItemIcon>
                      <ListItemText
                        primary={camera.name}
                        secondary={
                          camera.name === camera.host ? null : camera.host
                        }
                      />
                    </ListItemButton>
                  </ListItem>
                );
              })}
            </List>
          </Paper>
        </>
      ) : null}
    </Stack>
  );
}

function ReviewCard({
  camera,
  profiles,
  details,
  onEdit,
}: {
  camera: BulkCamera;
  profiles: ConnectedStream["profiles"];
  details: string[];
  onEdit: (edits: ReviewEdits) => void;
}) {
  return (
    <Paper variant="outlined" sx={{ p: 1.5, height: "100%" }}>
      <Stack spacing={1.5}>
        <StreamPreview
          target={{
            host: camera.host,
            port: camera.port,
            path: camera.substream_path || camera.path,
            username: camera.username,
            password: camera.password,
          }}
          alt={`Picture from ${camera.host}`}
        />
        <TextField
          label="Camera name"
          size="small"
          fullWidth
          value={camera.name}
          error={!camera.name.trim()}
          helperText={`${camera.host} · ID ${camera.identifier}`}
          onChange={(e) => onEdit({ name: e.target.value })}
        />
        {profiles.length > 1 ? (
          <Stack direction="row" spacing={1}>
            <TextField
              select
              label="Main stream"
              size="small"
              fullWidth
              value={camera.path}
              onChange={(e) => onEdit({ mainPath: e.target.value })}
            >
              {profiles.map((profile) => (
                <MenuItem key={profile.token} value={profile.rtsp_path}>
                  {describeStream(profile) || profile.name}
                </MenuItem>
              ))}
            </TextField>
            <TextField
              select
              label="Sub stream"
              size="small"
              fullWidth
              value={camera.substream_path}
              onChange={(e) => onEdit({ subPath: e.target.value })}
            >
              <MenuItem value="">None</MenuItem>
              {profiles.map((profile) => (
                <MenuItem key={profile.token} value={profile.rtsp_path}>
                  {describeStream(profile) || profile.name}
                </MenuItem>
              ))}
            </TextField>
          </Stack>
        ) : null}
        <Stack direction="row" spacing={0.5} flexWrap="wrap" useFlexGap>
          {details.map((detail) => (
            <Chip key={detail} size="small" variant="outlined" label={detail} />
          ))}
        </Stack>
      </Stack>
    </Paper>
  );
}

function ResultStep({ result }: { result: BulkAddResponse }) {
  return (
    <Stack spacing={2}>
      <Alert severity={result.added.length > 0 ? "success" : "warning"}>
        {result.added.length > 0
          ? `Added ${result.added.length} camera${result.added.length === 1 ? "" : "s"}. Live view starts in a few seconds.`
          : "No cameras were added."}
      </Alert>
      <Paper variant="outlined" sx={{ maxHeight: 380, overflowY: "auto" }}>
        <List dense>
          {result.added.map((camera) => (
            <ListItem key={camera.identifier}>
              <ListItemIcon sx={{ minWidth: 36, color: "success.main" }}>
                <CheckmarkFilled size={20} />
              </ListItemIcon>
              <ListItemText primary={camera.name} secondary={camera.host} />
            </ListItem>
          ))}
          {result.skipped.map((camera) => (
            <ListItem key={`${camera.host}-${camera.identifier}`}>
              <ListItemIcon sx={{ minWidth: 36, color: "warning.main" }}>
                <WarningAlt size={20} />
              </ListItemIcon>
              <ListItemText
                primary={camera.name}
                secondary={`${camera.host} · Not added: ${camera.reason}`}
              />
            </ListItem>
          ))}
        </List>
      </Paper>
    </Stack>
  );
}

export function AddDirectCamerasDialog({
  onClose,
  onUseNvr,
  existingCameraIds,
  activated,
}: {
  onClose: () => void;
  onUseNvr: () => void;
  existingCameraIds: string[];
  /** Cameras that just got their first password; starts at signing in. */
  activated?: ActivatedCameras | null;
}) {
  const devices = useCameraDevices();
  const addCameras = useAddCamerasBulk();

  const [step, setStep] = useState(activated ? 1 : 0);
  const [cameras, setCameras] = useState<FoundCamera[] | null>(
    activated ? activated.hosts.map(unansweredCamera) : null,
  );
  const [selected, setSelected] = useState<ReadonlySet<string>>(
    new Set(activated?.hosts),
  );
  const [edits, setEdits] = useState<Record<string, ReviewEdits>>({});
  const [optionsOpen, setOptionsOpen] = useState(false);
  const [options, setOptions] = useState<RecordingAiValues>({
    motionDetector: "none",
    enableYolo: false,
    triggerMotionRecording: false,
    continuousRecording: true,
  });

  const chosen = useMemo(
    () => (cameras ?? []).filter((camera) => selected.has(camera.host)),
    [cameras, selected],
  );
  const candidates: ConnectCandidate[] = chosen.map((camera) => ({
    key: camera.host,
    title: camera.name,
    host: camera.host,
    onvifPort: camera.onvifPort,
    brandHint: camera.name === camera.host ? "" : camera.name,
  }));
  const connection = useConnectStep(candidates, activated?.password);

  const review = (() => {
    const taken = new Set(existingCameraIds);
    const nameCounts = new Map<string, number>();
    chosen.forEach(({ name }) =>
      nameCounts.set(name, (nameCounts.get(name) ?? 0) + 1),
    );
    return connection.connected.flatMap(({ host }) => {
      const found = chosen.find((camera) => camera.host === host);
      const stream = connection.outcomes[host]?.stream;
      if (!found || !stream) {
        return [];
      }
      const edit = edits[host] ?? {};
      const name =
        edit.name ??
        defaultName(found, stream, (base) => (nameCounts.get(base) ?? 0) > 1);
      const identifier = uniqueCameraId(name, taken);
      taken.add(identifier);
      const path = edit.mainPath ?? stream.mainPath;
      const profile = stream.profiles.find((item) => item.rtsp_path === path);
      const camera: BulkCamera = {
        identifier,
        name,
        host,
        port: profile?.rtsp_port || stream.rtspPort,
        path,
        substream_path: edit.subPath ?? stream.subPath,
        username: stream.username,
        password: stream.password,
        enable_onvif: stream.connection === "onvif",
        onvif_port: stream.onvifPort ?? "auto",
        connection: stream.connection,
        device: { ...stream.device, onvif_uuid: found.onvifUuid },
      };
      return [
        {
          camera,
          profiles: stream.profiles,
          // Same camera under a new address, e.g. after a DHCP change.
          existing: findExistingDevice(devices.data, {
            host,
            serial: stream.device.serial,
          }),
          details: [
            stream.connection === "onvif"
              ? "ONVIF"
              : `RTSP · ${stream.presetLabel ?? "custom"}`,
            stream.ptz ? "PTZ" : "",
            stream.device.model ?? "",
          ].filter(Boolean),
        },
      ];
    });
  })();
  const alreadyAdded = review.filter((item) => item.existing);
  const toAdd = review.filter((item) => !item.existing);
  const canAdd =
    toAdd.length > 0 && toAdd.every(({ camera }) => camera.name.trim());

  const handleAdd = () => {
    addCameras.mutate(
      {
        cameras: toAdd.map(({ camera }) => ({
          ...camera,
          name: camera.name.trim(),
        })),
        motion_detector: options.motionDetector,
        enable_yolo: options.enableYolo,
        trigger_motion_recording:
          options.motionDetector !== "none" && options.triggerMotionRecording,
        continuous_recording: options.continuousRecording,
      },
      { onSuccess: () => setStep(3) },
    );
  };

  return (
    <Dialog
      open
      onClose={(_event, reason) => {
        // A stray click outside must not throw away a long setup.
        if (reason !== "backdropClick" && !addCameras.isPending) {
          onClose();
        }
      }}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle>Add cameras directly</DialogTitle>
      <DialogContent dividers>
        <Stepper activeStep={step} alternativeLabel sx={{ mb: 3 }}>
          {STEPS.map((label) => (
            <Step key={label}>
              <StepLabel>{label}</StepLabel>
            </Step>
          ))}
        </Stepper>
        {step === 0 ? (
          <FindStep
            cameras={cameras}
            devices={devices.data}
            selected={selected}
            onSelect={setSelected}
            onFound={(found) => {
              setCameras(found);
              const hosts = new Set(found.map((camera) => camera.host));
              setSelected(
                (previous) =>
                  new Set([...previous].filter((host) => hosts.has(host))),
              );
            }}
          />
        ) : null}
        {step === 1 ? (
          <ConnectStep
            step={connection}
            candidates={candidates}
            onUseNvr={onUseNvr}
          />
        ) : null}
        {step === 2 ? (
          <Stack spacing={2}>
            {alreadyAdded.length > 0 ? (
              <Alert severity="info">
                {`Skipping ${alreadyAdded.map(({ camera, existing }) => `${camera.host} (already added as ${existing})`).join(", ")}.`}
              </Alert>
            ) : null}
            <Grid container spacing={2}>
              {toAdd.map(({ camera, profiles, details }) => (
                <Grid key={camera.host} size={{ xs: 12, sm: 6, md: 4 }}>
                  <ReviewCard
                    camera={camera}
                    profiles={profiles}
                    details={details}
                    onEdit={(change) =>
                      setEdits((previous) => ({
                        ...previous,
                        [camera.host]: { ...previous[camera.host], ...change },
                      }))
                    }
                  />
                </Grid>
              ))}
            </Grid>
            <Box>
              <RecordingAiOptions
                values={options}
                onChange={(change) =>
                  setOptions((previous) => ({ ...previous, ...change }))
                }
                expanded={optionsOpen}
                onExpandedChange={setOptionsOpen}
                connection="camera"
                ownDetection={toAdd.some(({ camera }) => camera.enable_onvif)}
                bitrates={toAdd.map(
                  ({ camera, profiles }) =>
                    profiles.find(({ rtsp_path }) => rtsp_path === camera.path)
                      ?.bitrate ?? null,
                )}
              />
            </Box>
          </Stack>
        ) : null}
        {step === 3 && addCameras.data ? (
          <ResultStep result={addCameras.data} />
        ) : null}
      </DialogContent>
      <DialogActions>
        {step === 3 ? (
          <Button variant="contained" onClick={onClose}>
            Done
          </Button>
        ) : (
          <>
            <Button onClick={onClose} disabled={addCameras.isPending}>
              Cancel
            </Button>
            <Box sx={{ flexGrow: 1 }} />
            {step > 0 ? (
              <Button
                onClick={() => setStep(step - 1)}
                disabled={addCameras.isPending}
              >
                Back
              </Button>
            ) : null}
            {step === 0 ? (
              <Button
                variant="contained"
                disabled={chosen.length === 0}
                onClick={() => setStep(1)}
              >
                {`Continue with ${chosen.length}`}
              </Button>
            ) : null}
            {step === 1 ? (
              <Button
                variant="contained"
                disabled={connection.isBusy || review.length === 0}
                onClick={() => setStep(2)}
              >
                {`Review ${review.length}`}
              </Button>
            ) : null}
            {step === 2 ? (
              <Button
                variant="contained"
                disabled={!canAdd || addCameras.isPending}
                onClick={handleAdd}
              >
                {addCameras.isPending
                  ? "Adding..."
                  : `Add ${toAdd.length} camera${toAdd.length === 1 ? "" : "s"}`}
              </Button>
            ) : null}
          </>
        )}
      </DialogActions>
    </Dialog>
  );
}
