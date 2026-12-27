import {
  ArrowRight,
  CheckmarkFilled,
  Search,
  Undo,
  WarningAlt,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Autocomplete from "@mui/material/Autocomplete";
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
import List from "@mui/material/List";
import ListItem from "@mui/material/ListItem";
import ListItemIcon from "@mui/material/ListItemIcon";
import ListItemText from "@mui/material/ListItemText";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Step from "@mui/material/Step";
import StepLabel from "@mui/material/StepLabel";
import Stepper from "@mui/material/Stepper";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";

import {
  ConnectCandidate,
  ConnectStep,
  useConnectStep,
} from "components/camera/ConnectStep";
import { StreamPreview } from "components/camera/StreamPreview";
import { CameraDevice } from "lib/api/cameras";
import {
  ChannelSource,
  DirectCameraConnection,
  useChannelSources,
  useMigrateToDirect,
  useUndoMigration,
} from "lib/api/direct";
import { extractOnvifErrorMessage, useDiscoverOnvif } from "lib/api/onvif";
import { namedCameras } from "lib/helpers/cameraNames";

const STEPS = ["Locate cameras", "Sign in", "Confirm", "Done"];

function LocateRow({
  channel,
  address,
  options,
  duplicate,
  selected,
  answers,
  onChange,
  onSelect,
}: {
  channel: ChannelSource;
  address: string;
  options: string[];
  duplicate: boolean;
  selected: boolean;
  answers: boolean;
  onChange: (address: string) => void;
  onSelect: (selected: boolean) => void;
}) {
  const reported = channel.source_ip !== null && address === channel.source_ip;
  return (
    <Stack
      direction={{ xs: "column", sm: "row" }}
      spacing={2}
      alignItems={{ xs: "stretch", sm: "center" }}
      sx={{ p: 1.5 }}
      data-testid={`locate-row-${channel.identifier}`}
    >
      <Checkbox
        size="small"
        checked={selected}
        disabled={!address.trim()}
        onChange={(e) => onSelect(e.target.checked)}
        slotProps={{ input: { "aria-label": `Move ${channel.name}` } }}
        sx={{ alignSelf: { xs: "flex-start", sm: "center" } }}
      />
      <Box sx={{ width: { xs: "100%", sm: 140 }, flexShrink: 0 }}>
        <StreamPreview
          target={{ identifier: channel.identifier }}
          alt={`Current picture of ${channel.name}`}
        />
      </Box>
      <Box sx={{ flex: 1, minWidth: 0 }}>
        <Typography variant="body2" fontWeight={600} noWrap>
          {channel.name}
        </Typography>
        <Typography variant="caption" color="text.secondary">
          {[
            channel.channel !== null ? `Channel ${channel.channel}` : "",
            channel.model ?? "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </Typography>
        {channel.source_ip && !reported ? (
          <Typography variant="caption" color="text.secondary" display="block">
            {`The recorder reports ${channel.source_ip}`}
          </Typography>
        ) : null}
      </Box>
      <Autocomplete
        freeSolo
        options={options}
        inputValue={address}
        onInputChange={(_event, value) => onChange(value)}
        sx={{ width: { xs: "100%", sm: 220 } }}
        renderInput={(params) => (
          <TextField
            {...params}
            label={`Camera IP for ${channel.name}`}
            size="small"
            error={duplicate}
            helperText={duplicate ? "Used for another channel" : undefined}
          />
        )}
      />
      <Box sx={{ minWidth: 110 }}>
        {!selected ? (
          <Chip size="small" variant="outlined" label="Stays on NVR" />
        ) : reported || answers ? (
          <Chip
            size="small"
            variant="outlined"
            color={answers ? "success" : "warning"}
            label={answers ? "Reachable" : "No answer yet"}
          />
        ) : (
          <Chip size="small" variant="outlined" color="info" label="Manual" />
        )}
      </Box>
    </Stack>
  );
}

export function MigrateToDirectDialog({
  device,
  onClose,
}: {
  device: CameraDevice;
  onClose: () => void;
}) {
  const sources = useChannelSources(device.host);
  const discover = useDiscoverOnvif();
  const migrate = useMigrateToDirect();
  const undo = useUndoMigration();

  const [step, setStep] = useState(0);
  const [addresses, setAddresses] = useState<Record<string, string>>({});
  const [skipped, setSkipped] = useState<ReadonlySet<string>>(new Set());

  const channels = useMemo(() => sources.data?.channels ?? [], [sources.data]);
  const discovered = (discover.data?.devices ?? [])
    .map(({ host }) => host)
    .filter((host) => host !== device.host);
  const answers = (channel: ChannelSource, host: string) =>
    (channel.reachable && host === channel.source_ip) ||
    discovered.includes(host);
  // A camera in another network cannot be reached from here, so its address is
  // shown but not filled in. One in this network may only have been slow.
  const addressOf = (channel: ChannelSource) =>
    addresses[channel.identifier] ??
    (channel.reachable || channel.on_local_subnet
      ? (channel.source_ip ?? "")
      : "");
  const addressed = channels
    .map((channel) => ({ channel, host: addressOf(channel).trim() }))
    .filter(({ host }) => host);
  const paired = addressed.filter(
    ({ channel }) => !skipped.has(channel.identifier),
  );
  const setSelected = (identifier: string, selected: boolean) =>
    setSkipped((previous) => {
      const next = new Set(previous);
      if (selected) {
        next.delete(identifier);
      } else {
        next.add(identifier);
      }
      return next;
    });
  const isDuplicate = (host: string) =>
    paired.filter((item) => item.host === host).length > 1;
  const hasDuplicates = paired.some(({ host }) => isDuplicate(host));
  const unreachable = channels.filter(
    (channel) => channel.source_ip && !answers(channel, channel.source_ip),
  );
  const elsewhere = unreachable.filter((channel) => !channel.on_local_subnet);
  const slow = unreachable.filter((channel) => channel.on_local_subnet);

  const candidates: ConnectCandidate[] = paired.map(({ channel, host }) => ({
    key: channel.identifier,
    title: channel.name,
    host,
    onvifPort: null,
    brandHint: channel.model ?? "",
  }));
  const connection = useConnectStep(candidates);

  const moves = connection.connected.flatMap(({ key, title }) => {
    const stream = connection.outcomes[key]?.stream;
    if (!stream) {
      return [];
    }
    const camera: DirectCameraConnection = {
      identifier: key,
      host: stream.host,
      port: stream.rtspPort,
      path: stream.mainPath,
      substream_path: stream.subPath,
      username: stream.username,
      password: stream.password,
      enable_onvif: stream.connection === "onvif",
      onvif_port: stream.onvifPort ?? "auto",
      connection: stream.connection,
      device: {
        ...stream.device,
        onvif_uuid: discover.data?.devices.find(
          ({ host }) => host === stream.host,
        )?.onvif_uuid,
      },
    };
    return [{ title, camera }];
  });

  const nameOf = (identifier: string) =>
    channels.find((channel) => channel.identifier === identifier)?.name ??
    identifier;
  const busy = migrate.isPending || undo.isPending;
  const lostMotion = (migrate.data?.migrated ?? []).filter(
    (camera) => camera.onvif_motion_removed,
  );

  return (
    <Dialog
      open
      onClose={(_event, reason) => {
        if (reason !== "backdropClick" && !busy) {
          onClose();
        }
      }}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle>{`Move ${device.name} cameras to direct connection`}</DialogTitle>
      <DialogContent dividers>
        <Stepper activeStep={step} alternativeLabel sx={{ mb: 3 }}>
          {STEPS.map((label) => (
            <Step key={label}>
              <StepLabel>{label}</StepLabel>
            </Step>
          ))}
        </Stepper>
        {step === 0 ? (
          <Stack spacing={2}>
            <Typography variant="body2" color="text.secondary">
              TNS will stream from each camera itself instead of through the
              recorder. Camera names, recordings and settings stay the same.
              Untick a camera to leave it on the recorder.
            </Typography>
            {sources.isPending ? (
              <Stack
                direction="row"
                spacing={1.5}
                alignItems="center"
                justifyContent="center"
                sx={{ py: 4 }}
              >
                <CircularProgress size={20} />
                <Typography variant="body2">
                  Asking the recorder where its cameras are...
                </Typography>
              </Stack>
            ) : null}
            {sources.isError ? (
              <Alert
                severity="error"
                action={
                  <Button color="inherit" onClick={() => sources.refetch()}>
                    Retry
                  </Button>
                }
              >
                {extractOnvifErrorMessage(
                  sources.error,
                  "Could not read the recorder's cameras",
                )}
              </Alert>
            ) : null}
            {sources.data && !sources.data.supported ? (
              <Alert severity="info">
                This recorder does not report its camera addresses. Enter each
                camera&apos;s IP, or scan the network and pick from the list.
              </Alert>
            ) : null}
            {elsewhere.length > 0 ? (
              <Alert severity="warning">
                {`${namedCameras(elsewhere.map(({ name }) => name))} ${elsewhere.length === 1 ? "is" : "are"} in a network this PC cannot reach.`}{" "}
                They are probably plugged into the recorder&apos;s own network
                ports. To connect directly, move their cables to a network
                switch (PoE if they have no other power) that this PC is also
                on.
              </Alert>
            ) : null}
            {slow.length > 0 ? (
              <Alert
                severity="info"
                action={
                  <Button
                    color="inherit"
                    size="small"
                    disabled={sources.isFetching}
                    onClick={() => sources.refetch()}
                  >
                    {sources.isFetching ? "Checking..." : "Check again"}
                  </Button>
                }
              >
                {`${namedCameras(slow.map(({ name }) => name))} ${slow.length === 1 ? "has" : "have"} not answered yet.`}{" "}
                You can still continue: TNS tries again when it signs in.
              </Alert>
            ) : null}
            {channels.length > 0 ? (
              <>
                <Stack
                  direction="row"
                  spacing={2}
                  alignItems="center"
                  justifyContent="space-between"
                  flexWrap="wrap"
                  useFlexGap
                >
                  <FormControlLabel
                    sx={{ ml: 0 }}
                    control={
                      <Checkbox
                        size="small"
                        checked={
                          addressed.length > 0 &&
                          paired.length === addressed.length
                        }
                        indeterminate={
                          paired.length > 0 && paired.length < addressed.length
                        }
                        disabled={addressed.length === 0}
                        onChange={(e) =>
                          setSkipped(
                            new Set(
                              e.target.checked
                                ? []
                                : channels.map(({ identifier }) => identifier),
                            ),
                          )
                        }
                      />
                    }
                    label={
                      <Typography variant="body2">
                        {`${paired.length} of ${channels.length} selected`}
                      </Typography>
                    }
                  />
                  <Button
                    size="small"
                    variant="outlined"
                    startIcon={<Search size={16} />}
                    disabled={discover.isPending}
                    onClick={() =>
                      discover.mutate({ include_rtsp_hosts: true })
                    }
                  >
                    {discover.isPending
                      ? "Scanning..."
                      : discover.data
                        ? `Scan again (${discovered.length} found)`
                        : "Scan network for cameras"}
                  </Button>
                </Stack>
                {discover.isError ? (
                  <Alert severity="error">
                    {extractOnvifErrorMessage(
                      discover.error,
                      "The search failed",
                    )}
                  </Alert>
                ) : null}
                <Paper
                  variant="outlined"
                  sx={{ maxHeight: 420, overflowY: "auto" }}
                >
                  <Stack divider={<Divider />}>
                    {channels.map((channel) => (
                      <LocateRow
                        key={channel.identifier}
                        channel={channel}
                        address={addressOf(channel)}
                        options={discovered}
                        duplicate={
                          addressOf(channel).trim() !== "" &&
                          isDuplicate(addressOf(channel).trim())
                        }
                        selected={paired.some(
                          (item) => item.channel === channel,
                        )}
                        answers={answers(channel, addressOf(channel).trim())}
                        onSelect={(selected) =>
                          setSelected(channel.identifier, selected)
                        }
                        onChange={(address) => {
                          setAddresses((previous) => ({
                            ...previous,
                            [channel.identifier]: address,
                          }));
                          setSelected(channel.identifier, true);
                        }}
                      />
                    ))}
                  </Stack>
                </Paper>
              </>
            ) : null}
          </Stack>
        ) : null}
        {step === 1 ? (
          <ConnectStep step={connection} candidates={candidates} />
        ) : null}
        {step === 2 ? (
          <Stack spacing={2}>
            <Alert severity="info">
              Check that both pictures show the same place before you continue.
            </Alert>
            {moves.map(({ title, camera }) => (
              <Paper key={camera.identifier} variant="outlined" sx={{ p: 1.5 }}>
                <Typography variant="body2" fontWeight={600} sx={{ mb: 1 }}>
                  {title}
                </Typography>
                <Stack direction="row" spacing={1.5} alignItems="center">
                  <Box sx={{ flex: 1 }}>
                    <StreamPreview
                      target={{ identifier: camera.identifier }}
                      alt={`${title} through the recorder`}
                    />
                    <Typography variant="caption" color="text.secondary">
                      {`Now: ${device.host}`}
                    </Typography>
                  </Box>
                  <ArrowRight size={20} />
                  <Box sx={{ flex: 1 }}>
                    <StreamPreview
                      target={{
                        host: camera.host,
                        port: camera.port,
                        path: camera.substream_path || camera.path,
                        username: camera.username,
                        password: camera.password,
                      }}
                      alt={`${title} directly from the camera`}
                    />
                    <Typography variant="caption" color="text.secondary">
                      {`Direct: ${camera.host}`}
                    </Typography>
                  </Box>
                </Stack>
              </Paper>
            ))}
          </Stack>
        ) : null}
        {step === 3 && migrate.data ? (
          <Stack spacing={2}>
            {undo.data ? (
              <Alert severity={undo.data.failed.length ? "warning" : "success"}>
                {`${undo.data.restored.length} back on the recorder.`}
                {undo.data.failed.map(({ identifier, reason }) => (
                  <Box key={identifier}>
                    {`${nameOf(identifier)}: ${reason}`}
                  </Box>
                ))}
              </Alert>
            ) : (
              <Alert
                severity={migrate.data.migrated.length ? "success" : "warning"}
                action={
                  migrate.data.migrated.length ? (
                    <Button
                      color="inherit"
                      size="small"
                      startIcon={<Undo size={16} />}
                      disabled={undo.isPending}
                      onClick={() =>
                        undo.mutate(
                          migrate.data.migrated.map(
                            ({ identifier }) => identifier,
                          ),
                        )
                      }
                    >
                      {undo.isPending ? "Undoing..." : "Undo"}
                    </Button>
                  ) : null
                }
              >
                {migrate.data.migrated.length
                  ? `${migrate.data.migrated.length} moved to direct connection.`
                  : "No cameras were moved."}
              </Alert>
            )}
            {!undo.data && lostMotion.length > 0 ? (
              <Alert severity="warning">
                {`Motion detection is now off for ${lostMotion.map(({ name }) => name).join(", ")}, because it relied on ONVIF. Choose another motion detector in Settings → Recording.`}
              </Alert>
            ) : null}
            {!undo.data ? (
              <Paper variant="outlined">
                <List dense>
                  {migrate.data.migrated.map((camera) => (
                    <ListItem key={camera.identifier}>
                      <ListItemIcon
                        sx={{ minWidth: 36, color: "success.main" }}
                      >
                        <CheckmarkFilled size={20} />
                      </ListItemIcon>
                      <ListItemText
                        primary={camera.name}
                        secondary={camera.host}
                      />
                    </ListItem>
                  ))}
                  {migrate.data.failed.map(({ identifier, reason }) => (
                    <ListItem key={identifier}>
                      <ListItemIcon
                        sx={{ minWidth: 36, color: "warning.main" }}
                      >
                        <WarningAlt size={20} />
                      </ListItemIcon>
                      <ListItemText
                        primary={nameOf(identifier)}
                        secondary={`Still on the recorder: ${reason}`}
                      />
                    </ListItem>
                  ))}
                </List>
              </Paper>
            ) : null}
          </Stack>
        ) : null}
      </DialogContent>
      <DialogActions>
        {step === 3 ? (
          <Button
            variant="contained"
            onClick={onClose}
            disabled={undo.isPending}
          >
            Done
          </Button>
        ) : (
          <>
            <Button onClick={onClose} disabled={busy}>
              Cancel
            </Button>
            <Box sx={{ flexGrow: 1 }} />
            {step > 0 ? (
              <Button onClick={() => setStep(step - 1)} disabled={busy}>
                Back
              </Button>
            ) : null}
            {step === 0 ? (
              <Button
                variant="contained"
                disabled={paired.length === 0 || hasDuplicates}
                onClick={() => setStep(1)}
              >
                {`Continue with ${paired.length}`}
              </Button>
            ) : null}
            {step === 1 ? (
              <Button
                variant="contained"
                disabled={connection.isBusy || moves.length === 0}
                onClick={() => setStep(2)}
              >
                {`Review ${moves.length}`}
              </Button>
            ) : null}
            {step === 2 ? (
              <Button
                variant="contained"
                disabled={busy}
                onClick={() =>
                  migrate.mutate(
                    moves.map(({ camera }) => camera),
                    { onSuccess: () => setStep(3) },
                  )
                }
              >
                {migrate.isPending
                  ? "Moving..."
                  : `Move ${moves.length} camera${moves.length === 1 ? "" : "s"}`}
              </Button>
            ) : null}
          </>
        )}
      </DialogActions>
    </Dialog>
  );
}
