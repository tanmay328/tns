import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import Radio from "@mui/material/Radio";
import RadioGroup from "@mui/material/RadioGroup";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import TextField from "@mui/material/TextField";
import Typography from "@mui/material/Typography";
import { ReactNode, useMemo, useState } from "react";

import { CameraChecklist } from "components/camera/CameraChecklist";
import { JobProgress } from "components/camera/JobProgress";
import {
  NewCameraPassword,
  isNewPasswordValid,
} from "components/camera/NewCameraPassword";
import { Loading } from "components/loading/Loading";
import { CameraDevice, useCameraDevices } from "lib/api/cameras";
import { JobRequest, useProvisionJob } from "lib/api/provision";
import { isIpv4, nextAddresses } from "lib/ipv4";

export type DeviceTool = "password" | "network" | "time";

const TITLES: Record<DeviceTool, string> = {
  password: "Change camera password",
  network: "Change camera IP address",
  time: "Set camera clocks",
};

const WARNINGS: Record<DeviceTool, ReactNode> = {
  password:
    "This changes the password on the camera itself, then in TNS. If a recorder or another program also uses the camera, enter the new password there too.",
  network:
    "The camera restarts its network, so live view and recording stop for up to a minute. TNS follows it to the new address.",
  time: "The time shown in the picture changes too.",
};

interface PhysicalCamera {
  id: string;
  host: string;
  name: string;
  detail: string;
}

/** One row per physical camera: several TNS cameras can share one device. */
function toPhysicalCameras(devices: CameraDevice[] | undefined) {
  const byHost = new Map<string, PhysicalCamera>();
  devices
    ?.filter((device) => device.role === "standalone" && device.host)
    .forEach((device) => {
      const known = byHost.get(device.host);
      if (known) {
        known.name = `${known.name}, ${device.name}`;
        return;
      }
      byHost.set(device.host, {
        id: device.channels[0]?.identifier ?? device.id,
        host: device.host,
        name: device.name,
        detail: [device.host, device.info?.model, device.info?.serial]
          .filter(Boolean)
          .join(" · "),
      });
    });
  return [...byHost.values()];
}

function useNetworkForm(cameras: PhysicalCamera[], all: PhysicalCamera[]) {
  const [start, setStart] = useState("");
  const [prefix, setPrefix] = useState("24");
  const [gateway, setGateway] = useState("");
  const [dns, setDns] = useState("");
  const [allowOther, setAllowOther] = useState(false);
  const [edits, setEdits] = useState<Record<string, string>>({});

  const taken = new Set([...all.map((camera) => camera.host), gateway]);
  const suggested = nextAddresses(start.trim(), cameras.length, taken);
  const addresses = Object.fromEntries(
    cameras.map((camera, index) => [
      camera.id,
      edits[camera.id] ?? suggested[index] ?? "",
    ]),
  );
  const values = Object.values(addresses);
  const valid =
    values.length > 0 &&
    values.every(isIpv4) &&
    new Set(values).size === values.length &&
    isIpv4(gateway.trim()) &&
    (!dns.trim() || isIpv4(dns.trim())) &&
    Number(prefix) >= 8 &&
    Number(prefix) <= 30;
  const changeStart = (value: string) => {
    setStart(value);
    setEdits({});
  };
  return {
    start,
    changeStart,
    prefix,
    setPrefix,
    gateway,
    setGateway,
    dns,
    setDns,
    allowOther,
    setAllowOther,
    addresses,
    changeAddress: (id: string, value: string) =>
      setEdits((previous) => ({ ...previous, [id]: value.trim() })),
    valid,
  };
}

function NetworkFields({ form }: { form: ReturnType<typeof useNetworkForm> }) {
  return (
    <Stack spacing={1.5}>
      <Stack direction={{ xs: "column", sm: "row" }} spacing={1.5}>
        <TextField
          label="First new address"
          size="small"
          fullWidth
          value={form.start}
          error={Boolean(form.start) && !isIpv4(form.start.trim())}
          helperText="The next free ones follow"
          onChange={(e) => form.changeStart(e.target.value)}
        />
        <TextField
          label="Gateway"
          size="small"
          fullWidth
          value={form.gateway}
          error={Boolean(form.gateway) && !isIpv4(form.gateway.trim())}
          helperText="Usually the router"
          onChange={(e) => form.setGateway(e.target.value)}
        />
        <TextField
          label="Network size"
          size="small"
          fullWidth
          value={form.prefix}
          helperText="24 means 255.255.255.0"
          onChange={(e) => form.setPrefix(e.target.value.replace(/\D/g, ""))}
        />
        <TextField
          label="DNS (optional)"
          size="small"
          fullWidth
          value={form.dns}
          error={Boolean(form.dns) && !isIpv4(form.dns.trim())}
          onChange={(e) => form.setDns(e.target.value)}
        />
      </Stack>
      <FormControlLabel
        control={
          <Switch
            size="small"
            checked={form.allowOther}
            onChange={(e) => form.setAllowOther(e.target.checked)}
          />
        }
        label={
          <Typography variant="body2">
            Allow a network this computer is not connected to
          </Typography>
        }
      />
    </Stack>
  );
}

export function DeviceToolDialog({
  tool,
  onClose,
}: {
  tool: DeviceTool;
  onClose: () => void;
}) {
  const devices = useCameraDevices();
  const job = useProvisionJob();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [newPassword, setNewPassword] = useState({ password: "", repeat: "" });
  const [clockSource, setClockSource] = useState<"computer" | "ntp">(
    "computer",
  );
  const [ntpServer, setNtpServer] = useState("");
  const [setTimezone, setSetTimezone] = useState(true);

  const cameras = useMemo(
    () => toPhysicalCameras(devices.data),
    [devices.data],
  );
  const chosen = cameras.filter((camera) => selected.has(camera.id));
  const network = useNetworkForm(chosen, cameras);
  const identifiers = chosen.map((camera) => camera.id);

  const request: JobRequest | null = (() => {
    if (chosen.length === 0) {
      return null;
    }
    if (tool === "password") {
      return isNewPasswordValid(newPassword)
        ? {
            kind: "password",
            body: { identifiers, new_password: newPassword.password },
          }
        : null;
    }
    if (tool === "network") {
      return network.valid
        ? {
            kind: "network",
            body: {
              cameras: identifiers.map((identifier) => ({
                identifier,
                ip: network.addresses[identifier],
              })),
              prefix: Number(network.prefix),
              gateway: network.gateway.trim(),
              dns: network.dns.trim(),
              allow_other_network: network.allowOther,
            },
          }
        : null;
    }
    if (clockSource === "ntp" && !ntpServer.trim()) {
      return null;
    }
    return {
      kind: "time",
      body: {
        identifiers,
        ntp_server: clockSource === "ntp" ? ntpServer.trim() : null,
        set_timezone: setTimezone,
      },
    };
  })();

  return (
    <Dialog
      open
      onClose={(_event, reason) => reason !== "backdropClick" && onClose()}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle>{TITLES[tool]}</DialogTitle>
      <DialogContent dividers>
        {job.isStarted ? (
          <JobProgress job={job} />
        ) : devices.isPending ? (
          <Loading text="Loading cameras" fullScreen={false} />
        ) : devices.isError ? (
          <Alert severity="error">Could not load the camera list.</Alert>
        ) : cameras.length === 0 ? (
          <Alert severity="info">
            There are no directly connected cameras. Cameras behind an NVR / DVR
            are managed on the recorder.
          </Alert>
        ) : (
          <Stack spacing={2}>
            <Alert severity={tool === "time" ? "info" : "warning"}>
              {WARNINGS[tool]}
            </Alert>
            {tool === "password" ? (
              <NewCameraPassword
                value={newPassword}
                onChange={setNewPassword}
              />
            ) : null}
            {tool === "network" ? <NetworkFields form={network} /> : null}
            {tool === "time" ? (
              <Stack spacing={1}>
                <RadioGroup
                  value={clockSource}
                  onChange={(e) =>
                    setClockSource(e.target.value as "computer" | "ntp")
                  }
                >
                  <FormControlLabel
                    value="computer"
                    control={<Radio size="small" />}
                    label="Copy this TNS computer's time once"
                  />
                  <FormControlLabel
                    value="ntp"
                    control={<Radio size="small" />}
                    label="Follow a time server (NTP), so clocks stay right"
                  />
                </RadioGroup>
                {clockSource === "ntp" ? (
                  <TextField
                    label="Time server"
                    size="small"
                    value={ntpServer}
                    helperText="Name or address the cameras can reach, often the router"
                    onChange={(e) => setNtpServer(e.target.value)}
                  />
                ) : null}
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      checked={setTimezone}
                      onChange={(e) => setSetTimezone(e.target.checked)}
                    />
                  }
                  label={
                    <Typography variant="body2">
                      Also use this computer&apos;s time zone
                    </Typography>
                  }
                />
              </Stack>
            ) : null}
            <CameraChecklist
              selected={selected}
              onChange={setSelected}
              rows={cameras.map((camera) => ({
                key: camera.id,
                title: camera.name,
                detail: camera.detail,
                extra:
                  tool === "network" && selected.has(camera.id) ? (
                    <TextField
                      label={`New address for ${camera.name}`}
                      size="small"
                      sx={{ width: 230 }}
                      value={network.addresses[camera.id] ?? ""}
                      error={
                        Boolean(network.addresses[camera.id]) &&
                        !isIpv4(network.addresses[camera.id])
                      }
                      onChange={(e) =>
                        network.changeAddress(camera.id, e.target.value)
                      }
                    />
                  ) : null,
              }))}
            />
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        {job.isStarted ? (
          <>
            {!job.isDone ? (
              <Typography
                variant="caption"
                color="text.secondary"
                sx={{ flexGrow: 1, pl: 1 }}
              >
                You can close this. The task keeps running.
              </Typography>
            ) : null}
            <Button variant="contained" onClick={onClose}>
              {job.isDone ? "Done" : "Close"}
            </Button>
          </>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="contained"
              disabled={!request || job.isStarting}
              onClick={() => request && job.start(request)}
            >
              {`Change ${chosen.length} camera${chosen.length === 1 ? "" : "s"}`}
            </Button>
          </>
        )}
      </DialogActions>
    </Dialog>
  );
}
