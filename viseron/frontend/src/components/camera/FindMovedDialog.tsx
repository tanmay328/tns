import { ArrowRight } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useState } from "react";

import { CameraChecklist } from "components/camera/CameraChecklist";
import { JobProgress } from "components/camera/JobProgress";
import { useFindMovedCameras, useProvisionJob } from "lib/api/provision";
import { namedCameras } from "lib/helpers/cameraNames";

export function FindMovedDialog({ onClose }: { onClose: () => void }) {
  const search = useFindMovedCameras();
  const job = useProvisionJob();
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const moved = search.data?.moved ?? [];
  const chosen = moved.filter((camera) => selected.has(camera.identifier));
  const unidentified = search.data?.unidentified ?? [];

  return (
    <Dialog
      open
      onClose={(_event, reason) => reason !== "backdropClick" && onClose()}
      maxWidth="sm"
      fullWidth
    >
      <DialogTitle>Find moved cameras</DialogTitle>
      <DialogContent dividers>
        {job.isStarted ? (
          <JobProgress job={job} />
        ) : (
          <Stack spacing={2}>
            <Typography variant="body2" color="text.secondary">
              When the router gives a camera a new address, TNS loses it. This
              searches the network and recognises your cameras by serial number
              or hardware address.
            </Typography>
            {search.isPending ? (
              <Stack direction="row" spacing={1.5} alignItems="center">
                <CircularProgress size={18} />
                <Typography variant="body2">
                  Searching the network...
                </Typography>
              </Stack>
            ) : null}
            {search.data && moved.length === 0 ? (
              <Alert severity="success">
                No known camera was found at a different address.
              </Alert>
            ) : null}
            {moved.length > 0 ? (
              <CameraChecklist
                selected={selected}
                onChange={setSelected}
                rows={moved.map((camera) => ({
                  key: camera.identifier,
                  title: camera.name,
                  detail: camera.model || camera.identifier,
                  extra: (
                    <Stack direction="row" spacing={0.75} alignItems="center">
                      <Typography variant="body2" color="text.secondary">
                        {camera.old_host}
                      </Typography>
                      <ArrowRight size={14} />
                      <Typography variant="body2" fontWeight={600}>
                        {camera.new_host}
                      </Typography>
                    </Stack>
                  ),
                }))}
              />
            ) : null}
            {search.data && unidentified.length > 0 ? (
              <Alert severity="info">
                {`${namedCameras(unidentified)} ${unidentified.length === 1 ? "has" : "have"} no saved serial number or hardware address, so ${unidentified.length === 1 ? "it" : "they"} cannot be recognised.`}
              </Alert>
            ) : null}
          </Stack>
        )}
      </DialogContent>
      <DialogActions>
        <Button onClick={onClose}>{job.isDone ? "Close" : "Cancel"}</Button>
        {job.isStarted ? null : moved.length > 0 ? (
          <Button
            variant="contained"
            disabled={chosen.length === 0 || job.isStarting}
            onClick={() =>
              job.start({
                kind: "adopt",
                body: {
                  cameras: chosen.map((camera) => ({
                    identifier: camera.identifier,
                    host: camera.new_host,
                  })),
                },
              })
            }
          >
            {`Update ${chosen.length} in TNS`}
          </Button>
        ) : (
          <Button
            variant="contained"
            disabled={search.isPending}
            onClick={() => search.mutate()}
          >
            {search.data ? "Search again" : "Search network"}
          </Button>
        )}
      </DialogActions>
    </Dialog>
  );
}
