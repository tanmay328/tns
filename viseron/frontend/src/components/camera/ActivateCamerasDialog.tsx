import { Launch, Search } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip, { ChipProps } from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import FormControlLabel from "@mui/material/FormControlLabel";
import Stack from "@mui/material/Stack";
import Switch from "@mui/material/Switch";
import Typography from "@mui/material/Typography";
import { useState } from "react";

import { CameraChecklist } from "components/camera/CameraChecklist";
import { JobProgress } from "components/camera/JobProgress";
import {
  NewCameraPassword,
  isNewPasswordValid,
} from "components/camera/NewCameraPassword";
import { useCameraDevices } from "lib/api/cameras";
import {
  ScannedCamera,
  useProvisionJob,
  useScanCameras,
} from "lib/api/provision";

const BRANDS: Record<string, string> = {
  hikvision: "Hikvision",
  dahua: "Dahua / CP Plus",
  uniview: "Uniview",
};

const STATES: Record<
  ScannedCamera["state"],
  { label: string; color: ChipProps["color"] }
> = {
  new: { label: "Not set up", color: "warning" },
  ready: { label: "Has a password", color: "success" },
  unknown: { label: "Unknown", color: "default" },
};

function setupPage(host: string, port = 80): string {
  return port === 80 ? `http://${host}/` : `http://${host}:${port}/`;
}

function SetupPageLink({ camera }: { camera: ScannedCamera }) {
  return (
    <Button
      size="small"
      endIcon={<Launch size={14} />}
      onClick={() =>
        window.open(
          setupPage(camera.host, camera.http_port),
          "_blank",
          "noopener,noreferrer",
        )
      }
    >
      Open setup page
    </Button>
  );
}

function blockedReason(
  camera: ScannedCamera,
  existing: ReadonlySet<string>,
): string | undefined {
  if (existing.has(camera.host) && !camera.address_conflict) {
    return `${camera.host} · Already in TNS`;
  }
  if (camera.address_conflict) {
    return `${camera.host} · Several cameras share this address. Connect them one at a time`;
  }
  if (camera.state === "ready") {
    return `${camera.host} · Already has a password`;
  }
  if (!camera.can_activate) {
    return `${camera.host} · Set the first password on the camera's own page`;
  }
  if (!camera.reachable) {
    return `${camera.host} · Not reachable. Give this computer an extra address in the camera's network`;
  }
  return undefined;
}

export interface ActivatedCameras {
  hosts: string[];
  password: string;
}

export function ActivateCamerasDialog({
  onClose,
  onAdd,
}: {
  onClose: () => void;
  onAdd: (activated: ActivatedCameras) => void;
}) {
  const devices = useCameraDevices();
  const scan = useScanCameras();
  const job = useProvisionJob();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [showAll, setShowAll] = useState(false);
  const [newPassword, setNewPassword] = useState({ password: "", repeat: "" });

  const existing = new Set(devices.data?.map((device) => device.host));
  const found = scan.data ?? [];
  const visible = found.filter(
    (camera) =>
      showAll || (camera.state === "new" && !existing.has(camera.host)),
  );
  const chosen = visible.filter(
    (camera) =>
      selected.has(`${camera.host}-${camera.mac}`) &&
      !blockedReason(camera, existing),
  );
  const activated = job.items.filter((item) => item.status === "ok");
  const byHost = new Map(found.map((camera) => [camera.host, camera]));

  return (
    <Dialog
      open
      onClose={(_event, reason) => reason !== "backdropClick" && onClose()}
      maxWidth="md"
      fullWidth
    >
      <DialogTitle>
        Set up new cameras
        <Chip size="small" color="info" label="Beta" sx={{ ml: 1.5 }} />
      </DialogTitle>
      <DialogContent dividers>
        {job.isStarted ? (
          <JobProgress
            job={job}
            renderAction={(item) => {
              const camera = byHost.get(item.host);
              return item.status === "attention" && camera ? (
                <SetupPageLink camera={camera} />
              ) : null;
            }}
          />
        ) : (
          <Stack spacing={2}>
            <Typography variant="body2" color="text.secondary">
              New cameras have no password and stay locked until one is set. TNS
              looks for them on the network this computer is connected to and
              gives them their first password. The username is admin.
            </Typography>
            <Stack
              direction="row"
              spacing={2}
              alignItems="center"
              flexWrap="wrap"
              useFlexGap
            >
              <Button
                variant={scan.data ? "outlined" : "contained"}
                startIcon={
                  scan.isPending ? (
                    <CircularProgress size={16} color="inherit" />
                  ) : (
                    <Search size={16} />
                  )
                }
                disabled={scan.isPending}
                onClick={() => {
                  setSelected(new Set());
                  scan.mutate();
                }}
              >
                {scan.isPending
                  ? "Searching..."
                  : scan.data
                    ? "Search again"
                    : "Search network"}
              </Button>
              {scan.data ? (
                <FormControlLabel
                  control={
                    <Switch
                      size="small"
                      checked={showAll}
                      onChange={(e) => setShowAll(e.target.checked)}
                    />
                  }
                  label={
                    <Typography variant="body2">
                      {`Show all ${found.length} found`}
                    </Typography>
                  }
                />
              ) : null}
            </Stack>
            {scan.data && visible.length === 0 ? (
              <Alert severity="info">
                {found.length > 0
                  ? "No camera reports that it still needs a password. Some brands do not say so: turn on Show all to pick one yourself."
                  : "No cameras answered. Check that they have power and are on the same switch as this computer."}
              </Alert>
            ) : null}
            {visible.length > 0 ? (
              <>
                <CameraChecklist
                  selected={selected}
                  onChange={setSelected}
                  rows={visible.map((camera) => ({
                    key: `${camera.host}-${camera.mac}`,
                    title: camera.model || camera.host,
                    detail: [camera.host, BRANDS[camera.brand], camera.mac]
                      .filter(Boolean)
                      .join(" · "),
                    disabledReason: blockedReason(camera, existing),
                    extra: (
                      <Stack direction="row" spacing={1} alignItems="center">
                        {camera.state !== "ready" &&
                        !camera.can_activate &&
                        !existing.has(camera.host) ? (
                          <SetupPageLink camera={camera} />
                        ) : null}
                        <Chip
                          size="small"
                          variant="outlined"
                          color={STATES[camera.state].color}
                          label={STATES[camera.state].label}
                        />
                      </Stack>
                    ),
                  }))}
                />
                <Box>
                  <NewCameraPassword
                    value={newPassword}
                    onChange={setNewPassword}
                  />
                </Box>
                <Alert severity="info">
                  Write the password down. If it is lost, the camera has to be
                  reset by hand.
                </Alert>
              </>
            ) : null}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{job.isDone ? "Close" : "Cancel"}</Button>
        {job.isStarted ? (
          <Button
            variant="contained"
            disabled={!job.isDone || activated.length === 0}
            onClick={() =>
              onAdd({
                hosts: activated.map((item) => item.host),
                password: newPassword.password,
              })
            }
          >
            {`Add ${activated.length} to TNS`}
          </Button>
        ) : (
          <Button
            variant="contained"
            disabled={
              chosen.length === 0 ||
              !isNewPasswordValid(newPassword) ||
              job.isStarting
            }
            onClick={() =>
              job.start({
                kind: "activate",
                body: {
                  cameras: chosen.map((camera) => ({
                    host: camera.host,
                    brand: camera.brand,
                    http_port: camera.http_port,
                    name: camera.model || camera.host,
                  })),
                  password: newPassword.password,
                },
              })
            }
          >
            {`Set password on ${chosen.length}`}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
