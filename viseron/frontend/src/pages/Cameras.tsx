import { Add, DataBase, Renew, Video } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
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
  useRetryAllCameras,
} from "lib/api/cameras";
import { objHasValues } from "lib/helpers";

function Cameras() {
  useTitle("Cameras");
  const cameras = useCameras({});
  const failedCameras = useCamerasFailed({});
  const hasCamerasConfigured = useHasCamerasConfigured();
  const { auth, user } = useAuthContext();
  const [addDialogOpen, setAddDialogOpen] = useState(false);
  const [addNvrDialogOpen, setAddNvrDialogOpen] = useState(false);
  const retryAllCameras = useRetryAllCameras();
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

  if (
    !(
      objHasValues<typeof cameras.data>(cameras.data) ||
      objHasValues<typeof failedCameras.data>(failedCameras.data)
    )
  ) {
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
  const hasVisibleCameras =
    filteredCameraIds.length > 0 || filteredFailedCameraIds.length > 0;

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
