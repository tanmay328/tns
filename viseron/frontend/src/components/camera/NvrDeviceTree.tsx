import {
  ChevronDown,
  DataBase,
  Network_2 as NetworkIcon,
  Password,
  TrashCan,
} from "@carbon/icons-react";
import Accordion from "@mui/material/Accordion";
import AccordionDetails from "@mui/material/AccordionDetails";
import AccordionSummary from "@mui/material/AccordionSummary";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import Grid from "@mui/material/Grid";
import Stack from "@mui/material/Stack";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { ReactNode, useState } from "react";

import {
  CameraDevice,
  DeviceStatus,
  UpdateDeviceCredentialsPayload,
  useUpdateDeviceCredentials,
} from "lib/api/cameras";

export interface DeviceGroup {
  device: CameraDevice | null;
  channelIds: string[];
}

export function groupChannelsByDevice(
  devices: CameraDevice[] | undefined,
  visibleIds: string[],
): DeviceGroup[] {
  const visible = new Set(visibleIds);
  const assigned = new Set<string>();
  const groups: DeviceGroup[] = [];
  (devices ?? []).forEach((device) => {
    const channelIds = device.channels
      .map((channel) => channel.identifier)
      .filter((id) => visible.has(id) && !assigned.has(id));
    if (channelIds.length === 0) {
      return;
    }
    channelIds.forEach((id) => assigned.add(id));
    groups.push({ device, channelIds });
  });
  const leftovers = visibleIds.filter((id) => !assigned.has(id));
  if (leftovers.length > 0) {
    groups.push({ device: null, channelIds: leftovers });
  }
  return groups;
}

export function describeDeviceHealth(device: CameraDevice): string {
  const healthy = device.counts.online + device.counts.idle;
  return `${healthy}/${device.counts.total} online`;
}

export function buildDeviceCredentialsPayload(
  host: string,
  form: { newHost: string; username: string; password: string },
): UpdateDeviceCredentialsPayload {
  const payload: UpdateDeviceCredentialsPayload = { host };
  const newHost = form.newHost.trim();
  if (newHost && newHost.toLowerCase() !== host.toLowerCase()) {
    payload.new_host = newHost;
  }
  const username = form.username.trim();
  if (username) {
    payload.username = username;
  }
  if (form.password) {
    payload.password = form.password;
  }
  return payload;
}

const STATUS_COLOR: Record<DeviceStatus, "success" | "warning" | "error"> = {
  online: "success",
  degraded: "warning",
  offline: "error",
};

function DeviceCredentialsDialog({
  device,
  onClose,
}: {
  device: CameraDevice | null;
  onClose: () => void;
}) {
  const updateDevice = useUpdateDeviceCredentials();
  const [form, setForm] = useState({ newHost: "", username: "", password: "" });

  if (!device) {
    return null;
  }
  const payload = buildDeviceCredentialsPayload(device.host, form);
  const hasChange = Object.keys(payload).length > 1;

  const handleClose = () => {
    setForm({ newHost: "", username: "", password: "" });
    onClose();
  };

  return (
    <Dialog open onClose={handleClose} maxWidth="xs" fullWidth>
      <DialogTitle>Update {device.name}</DialogTitle>
      <DialogContent>
        <DialogContentText sx={{ mb: 2 }}>
          Applies to all {device.counts.total} channels on {device.host}. Leave
          a field blank to keep its current value.
        </DialogContentText>
        <Stack spacing={2}>
          <TextField
            label="New IP address / hostname"
            size="small"
            placeholder={device.host}
            value={form.newHost}
            onChange={(e) => setForm({ ...form, newHost: e.target.value })}
          />
          <TextField
            label="Username"
            size="small"
            autoComplete="off"
            value={form.username}
            onChange={(e) => setForm({ ...form, username: e.target.value })}
          />
          <TextField
            label="Password"
            size="small"
            type="password"
            autoComplete="new-password"
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
          />
        </Stack>
      </DialogContent>
      <DialogActions>
        <Button onClick={handleClose}>Cancel</Button>
        <Button
          variant="contained"
          disabled={!hasChange || updateDevice.isPending}
          data-testid="confirm-device-credentials"
          onClick={() =>
            updateDevice.mutate(payload, { onSuccess: () => handleClose() })
          }
        >
          {updateDevice.isPending ? "Applying..." : "Apply to all channels"}
        </Button>
      </DialogActions>
    </Dialog>
  );
}

export function NvrDeviceTree({
  groups,
  canManage,
  renderChannel,
  onRemoveDevice,
  onMoveToDirect,
}: {
  groups: DeviceGroup[];
  canManage: boolean;
  renderChannel: (identifier: string) => ReactNode;
  onRemoveDevice: (device: CameraDevice, channelIds: string[]) => void;
  onMoveToDirect: (device: CameraDevice) => void;
}) {
  const [editing, setEditing] = useState<CameraDevice | null>(null);

  return (
    <Stack spacing={1.5}>
      {groups.map(({ device, channelIds }) => {
        const key = device?.id ?? "ungrouped";
        const isNvr = device?.role === "nvr" && Boolean(device.host);
        return (
          <Accordion
            key={key}
            defaultExpanded
            disableGutters
            variant="outlined"
            data-testid={`device-group-${key}`}
            sx={{ borderRadius: 2, "&:before": { display: "none" } }}
          >
            <AccordionSummary expandIcon={<ChevronDown size={20} />}>
              <Stack
                direction="row"
                spacing={1.5}
                alignItems="center"
                flexWrap="wrap"
                useFlexGap
                sx={{ width: "100%", pr: 1 }}
              >
                <DataBase size={20} />
                <Typography sx={{ fontWeight: 600 }}>
                  {device?.name ?? "Other channels"}
                </Typography>
                {device && device.host && device.host !== device.name ? (
                  <Typography variant="body2" color="text.secondary">
                    {device.host}
                  </Typography>
                ) : null}
                {device ? (
                  <Chip
                    size="small"
                    color={STATUS_COLOR[device.status]}
                    variant="outlined"
                    label={describeDeviceHealth(device)}
                  />
                ) : null}
                {device && device.counts.failed > 0 ? (
                  <Chip
                    size="small"
                    color="error"
                    label={`${device.counts.failed} failed`}
                  />
                ) : null}
                <Box sx={{ flexGrow: 1 }} />
                {canManage && device && isNvr ? (
                  <Stack
                    direction="row"
                    spacing={1}
                    onClick={(e) => e.stopPropagation()}
                    onFocus={(e) => e.stopPropagation()}
                  >
                    <Button
                      size="small"
                      variant="outlined"
                      startIcon={<Password size={16} />}
                      onClick={() => setEditing(device)}
                    >
                      Credentials / IP
                    </Button>
                    <Button
                      size="small"
                      variant="outlined"
                      startIcon={<NetworkIcon size={16} />}
                      onClick={() => onMoveToDirect(device)}
                    >
                      Move to direct
                    </Button>
                    <Button
                      size="small"
                      variant="outlined"
                      color="error"
                      startIcon={<TrashCan size={16} />}
                      onClick={() => onRemoveDevice(device, channelIds)}
                    >
                      Remove
                    </Button>
                  </Stack>
                ) : null}
              </Stack>
            </AccordionSummary>
            <AccordionDetails>
              <Grid container direction="row" spacing={1}>
                {channelIds.map((identifier) => (
                  <Grid
                    key={identifier}
                    size={{ xs: 12, sm: 12, md: 6, lg: 6, xl: 4 }}
                  >
                    {renderChannel(identifier)}
                  </Grid>
                ))}
              </Grid>
            </AccordionDetails>
          </Accordion>
        );
      })}
      <DeviceCredentialsDialog
        key={editing?.id ?? "none"}
        device={editing}
        onClose={() => setEditing(null)}
      />
    </Stack>
  );
}
