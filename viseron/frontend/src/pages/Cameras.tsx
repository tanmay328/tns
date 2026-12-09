import {
  Add,
  DataBase,
  Renew,
  SettingsAdjust,
  TrashCan,
  Video,
} from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import CircularProgress from "@mui/material/CircularProgress";
import Container from "@mui/material/Container";
import Dialog from "@mui/material/Dialog";
import DialogActions from "@mui/material/DialogActions";
import DialogContent from "@mui/material/DialogContent";
import DialogContentText from "@mui/material/DialogContentText";
import DialogTitle from "@mui/material/DialogTitle";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import {
  countCamerasBySource,
  filterCamerasBySource,
  useSourceFilterStore,
} from "stores/SourceFilterStore";

import { AddCameraDialog } from "components/camera/AddCameraDialog";
import { AddNvrDialog } from "components/camera/AddNvrDialog";
import { CameraCard } from "components/camera/CameraCard";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { AllCamerasNotificationsButton } from "components/camera/NotificationsPause";
import { SourceFilterToggle } from "components/camera/SourceFilterToggle";
import { Loading } from "components/loading/Loading";
import { useAuthContext } from "context/AuthContext";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";
import { useTitle } from "hooks/UseTitle";
import {
  useCameras,
  useCamerasFailed,
  useRemoveCameras,
  useRetryAllCameras,
} from "lib/api/cameras";
import { extractOnvifErrorMessage, useEnableOnvifAll } from "lib/api/onvif";
import { objHasValues } from "lib/helpers";

function Cameras() {
  useTitle("Cameras");
  const cameras = useCameras({});
  const failedCameras = useCamerasFailed({});
  const hasCamerasConfigured = useHasCamerasConfigured();
  const { auth, user } = useAuthContext();
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [addNvrDialogOpen, setAddNvrDialogOpen] = useState(false);
  const [removeAllDialogOpen, setRemoveAllDialogOpen] = useState(false);
  const [onvifFeedback, setOnvifFeedback] = useState<{
    severity: "success" | "info" | "warning" | "error";
    message: string;
  } | null>(null);
  const retryAllCameras = useRetryAllCameras();
  const removeCameras = useRemoveCameras();
  const enableOnvifAll = useEnableOnvifAll();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const setSourceFilter = useSourceFilterStore(
    (state) => state.setSourceFilter,
  );

  const canManageCameras = !auth.enabled || user?.role === "admin";
  const existingCameraIds = useMemo(
    () => [
      ...Object.keys(cameras.data ?? {}),
      ...Object.keys(failedCameras.data ?? {}),
    ],
    [cameras.data, failedCameras.data],
  );
  const sourceCounts = useMemo(
    () => countCamerasBySource(cameras.data, failedCameras.data),
    [cameras.data, failedCameras.data],
  );
  const filteredCameras = useMemo(
    () => filterCamerasBySource(cameras.data, sourceFilter),
    [cameras.data, sourceFilter],
  );
  const filteredFailedCameras = useMemo(
    () => filterCamerasBySource(failedCameras.data, sourceFilter),
    [failedCameras.data, sourceFilter],
  );

  if (cameras.isPending || failedCameras.isPending) {
    return <Loading text="Loading Cameras" />;
  }

  if (!(
    objHasValues<typeof cameras.data>(cameras.data) ||
    objHasValues<typeof failedCameras.data>(failedCameras.data)
  )) {
    return hasCamerasConfigured ? (
      <Loading text="Waiting for cameras to register" />
    ) : (
      <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
        {canManageCameras ? (
          <Box
            sx={{
              position: "relative",
              zIndex: 1,
              display: "flex",
              justifyContent: "flex-end",
              gap: 1,
              marginBottom: 1,
            }}
          >
            <Button
              variant="outlined"
              size="small"
              startIcon={<DataBase size={16} />}
              onClick={() => setAddNvrDialogOpen(true)}
            >
              Add NVR / DVR
            </Button>
            <Button
              variant="contained"
              size="small"
              startIcon={<Add size={16} />}
              onClick={() => setAddDialogOpen(true)}
            >
              Add Camera
            </Button>
          </Box>
        ) : null}
        <NoCamerasConfigured />
        <AddCameraDialog
          open={addDialogOpen}
          onClose={() => setAddDialogOpen(false)}
          existingCameraIds={existingCameraIds}
        />
        <AddNvrDialog
          open={addNvrDialogOpen}
          onClose={() => setAddNvrDialogOpen(false)}
          existingCameraIds={existingCameraIds}
        />
      </Container>
    );
  }

  const showNotificationsButton =
    objHasValues<typeof cameras.data>(cameras.data) &&
    Object.values(cameras.data!).some(
      (camera) => camera.notifications_configured,
    ) &&
    canManageCameras;

  const filteredCameraIds = Object.keys(filteredCameras).sort();
  const filteredFailedCameraIds = Object.keys(filteredFailedCameras).sort();
  const sectionCameraIds = [...filteredFailedCameraIds, ...filteredCameraIds];
  const hasVisibleCameras = sectionCameraIds.length > 0;
  const isNvrSection = sourceFilter === "nvr";

  const handleConfirmRemoveAllSection = () => {
    if (sectionCameraIds.length === 0) {
      setRemoveAllDialogOpen(false);
      return;
    }
    removeCameras.mutate(sectionCameraIds, {
      onSuccess: () => setRemoveAllDialogOpen(false),
    });
  };

  const handleEnableOnvifAll = async () => {
    setOnvifFeedback(null);
    try {
      const res = await enableOnvifAll.mutateAsync({ probe_ports: true });
      const addedCount = res.added.length;
      const skippedCount = res.skipped.length;
      const failedCount = res.failed.length;
      const failedSummary = res.failed
        .map((item) => {
          const cam = item.camera_id || item.identifier || "unknown";
          const detail = item.error || item.reason;
          return detail ? `${cam}: ${detail}` : cam;
        })
        .join("; ");

      if (addedCount > 0) {
        const parts = [
          `Enabled ONVIF on ${addedCount} camera${addedCount === 1 ? "" : "s"}`,
        ];
        if (skippedCount > 0) {
          parts.push(`(${skippedCount} already configured)`);
        }
        if (failedCount > 0) {
          parts.push(`— ${failedCount} failed: ${failedSummary}`);
        }
        setOnvifFeedback({
          severity: failedCount > 0 ? "warning" : "success",
          message: parts.join(" "),
        });
      } else if (failedCount > 0) {
        const parts = [
          `Could not enable ONVIF on ${failedCount} camera${failedCount === 1 ? "" : "s"}`,
        ];
        if (skippedCount > 0) {
          parts.push(`(${skippedCount} already configured)`);
        }
        if (failedSummary) {
          parts.push(`— ${failedSummary}`);
        }
        setOnvifFeedback({
          severity: "warning",
          message: parts.join(" "),
        });
      } else {
        setOnvifFeedback({
          severity: "info",
          message: `No new cameras needed ONVIF (${skippedCount || res.total_configured} already configured)`,
        });
      }
    } catch (error) {
      setOnvifFeedback({
        severity: "error",
        message: extractOnvifErrorMessage(
          error,
          "Failed to enable ONVIF on existing cameras",
        ),
      });
    }
  };

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      <Box
        sx={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 1,
          marginBottom: 1.5,
        }}
      >
        <SourceFilterToggle
          cameraCount={sourceCounts.camera}
          nvrCount={sourceCounts.nvr}
        />
        {(showNotificationsButton || canManageCameras) && (
          <Stack
            direction="row"
            spacing={1}
            alignItems="center"
            flexWrap="wrap"
            useFlexGap
          >
            {showNotificationsButton ? <AllCamerasNotificationsButton /> : null}
            {canManageCameras ? (
              <>
                <Tooltip title="Enable ONVIF on existing cameras">
                  <span>
                    <Button
                      variant="outlined"
                      size="small"
                      data-testid="enable-onvif-all-button"
                      startIcon={
                        enableOnvifAll.isPending ? (
                          <CircularProgress size={14} />
                        ) : (
                          <SettingsAdjust size={16} />
                        )
                      }
                      disabled={enableOnvifAll.isPending}
                      onClick={handleEnableOnvifAll}
                    >
                      {enableOnvifAll.isPending
                        ? "Enabling ONVIF..."
                        : "Enable ONVIF"}
                    </Button>
                  </span>
                </Tooltip>
                <Button
                  variant="outlined"
                  size="small"
                  data-testid="retry-all-cameras-button"
                  startIcon={<Renew size={16} />}
                  disabled={retryAllCameras.isPending}
                  onClick={() => retryAllCameras.mutate()}
                >
                  {retryAllCameras.isPending ? "Retrying..." : "Retry All"}
                </Button>
                <Button
                  variant="outlined"
                  size="small"
                  startIcon={<DataBase size={16} />}
                  onClick={() => setAddNvrDialogOpen(true)}
                >
                  Add NVR / DVR
                </Button>
                <Button
                  variant="contained"
                  size="small"
                  startIcon={<Add size={16} />}
                  onClick={() => setAddDialogOpen(true)}
                >
                  Add Camera
                </Button>
              </>
            ) : null}
          </Stack>
        )}
      </Box>
      {onvifFeedback ? (
        <Alert
          severity={onvifFeedback.severity}
          onClose={() => setOnvifFeedback(null)}
          data-testid="enable-onvif-feedback"
          sx={{ mb: 1.5 }}
        >
          {onvifFeedback.message}
        </Alert>
      ) : null}
      <AddCameraDialog
        open={addDialogOpen}
        onClose={() => setAddDialogOpen(false)}
        existingCameraIds={existingCameraIds}
      />
      <AddNvrDialog
        open={addNvrDialogOpen}
        onClose={() => setAddNvrDialogOpen(false)}
        existingCameraIds={existingCameraIds}
      />
      {hasVisibleCameras ? (
        <>
          <Grid container direction="row" spacing={1}>
            {filteredFailedCameraIds.map((camera_identifier) => (
              <Grow in appear key={camera_identifier}>
                <Grid
                  key={camera_identifier}
                  size={{
                    xs: 12,
                    sm: 12,
                    md: 6,
                    lg: 6,
                    xl: 4,
                  }}
                >
                  <FailedCameraCard
                    failedCamera={filteredFailedCameras[camera_identifier]}
                  />
                </Grid>
              </Grow>
            ))}
            {filteredCameraIds.map((camera_identifier) => (
              <Grow in appear key={camera_identifier}>
                <Grid
                  key={camera_identifier}
                  size={{
                    xs: 12,
                    sm: 12,
                    md: 6,
                    lg: 6,
                    xl: 4,
                  }}
                >
                  <CameraCard camera_identifier={camera_identifier} compact />
                </Grid>
              </Grow>
            ))}
          </Grid>
          {canManageCameras ? (
            <Box
              sx={{
                display: "flex",
                justifyContent: "flex-end",
                mt: 2,
                mb: 1,
              }}
            >
              <Button
                variant="outlined"
                color="error"
                size="small"
                startIcon={<TrashCan size={16} />}
                data-testid="remove-all-section-cameras-button"
                disabled={removeCameras.isPending}
                onClick={() => setRemoveAllDialogOpen(true)}
              >
                {isNvrSection
                  ? `Remove All NVR / DVR Cameras (${sectionCameraIds.length})`
                  : `Remove All Cameras (${sectionCameraIds.length})`}
              </Button>
            </Box>
          ) : null}
          <Dialog
            open={removeAllDialogOpen}
            onClose={() => setRemoveAllDialogOpen(false)}
            maxWidth="xs"
            fullWidth
          >
            <DialogTitle>
              {isNvrSection
                ? "Remove all NVR / DVR cameras"
                : "Remove all cameras"}
            </DialogTitle>
            <DialogContent>
              <DialogContentText>
                Remove all <strong>{sectionCameraIds.length}</strong>{" "}
                {isNvrSection ? "NVR / DVR channels" : "standalone cameras"}{" "}
                from TNS? Their stream configurations will be deleted. Existing
                recordings stay on disk.
              </DialogContentText>
            </DialogContent>
            <DialogActions>
              <Button onClick={() => setRemoveAllDialogOpen(false)}>
                Cancel
              </Button>
              <Button
                color="error"
                variant="contained"
                disabled={removeCameras.isPending}
                data-testid="confirm-remove-all-section-cameras"
                onClick={handleConfirmRemoveAllSection}
              >
                {removeCameras.isPending
                  ? "Removing..."
                  : `Remove All (${sectionCameraIds.length})`}
              </Button>
            </DialogActions>
          </Dialog>
        </>
      ) : (
        <Paper
          variant="outlined"
          data-testid="source-filter-empty-state"
          sx={{
            p: 4,
            mt: 1,
            textAlign: "center",
            borderRadius: 2,
          }}
        >
          <Stack spacing={1.5} alignItems="center">
            {sourceFilter === "nvr" ? (
              <DataBase size={32} />
            ) : (
              <Video size={32} />
            )}
            <Typography variant="h6" sx={{ fontWeight: 600 }}>
              {sourceFilter === "nvr"
                ? "No NVR / DVR channels configured"
                : "No standalone cameras configured"}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              {sourceFilter === "nvr"
                ? "Switch back to Show Cameras to view standalone cameras, or add an NVR / DVR recorder."
                : "Switch to Show NVR / DVR to view NVR channels, or add a standalone camera."}
            </Typography>
            <Stack direction="row" spacing={1} sx={{ pt: 0.5 }}>
              <Button
                variant="outlined"
                size="small"
                onClick={() =>
                  setSourceFilter(sourceFilter === "nvr" ? "camera" : "nvr")
                }
              >
                {sourceFilter === "nvr" ? "Show Cameras" : "Show NVR / DVR"}
              </Button>
              {canManageCameras ? (
                <Button
                  variant="contained"
                  size="small"
                  startIcon={
                    sourceFilter === "nvr" ? (
                      <DataBase size={16} />
                    ) : (
                      <Add size={16} />
                    )
                  }
                  onClick={() =>
                    sourceFilter === "nvr"
                      ? setAddNvrDialogOpen(true)
                      : setAddDialogOpen(true)
                  }
                >
                  {sourceFilter === "nvr" ? "Add NVR / DVR" : "Add Camera"}
                </Button>
              ) : null}
            </Stack>
          </Stack>
        </Paper>
      )}
    </Container>
  );
}

export default Cameras;
