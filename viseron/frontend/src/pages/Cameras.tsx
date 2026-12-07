import { Add, DataBase, Renew } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import { useMemo, useState } from "react";

import { AddCameraDialog } from "components/camera/AddCameraDialog";
import { AddNvrDialog } from "components/camera/AddNvrDialog";
import { CameraCard } from "components/camera/CameraCard";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { AllCamerasNotificationsButton } from "components/camera/NotificationsPause";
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

  const canManageCameras = !auth.enabled || user?.role === "admin";
  const existingCameraIds = useMemo(
    () => [
      ...Object.keys(cameras.data ?? {}),
      ...Object.keys(failedCameras.data ?? {}),
    ],
    [cameras.data, failedCameras.data],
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

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      {(showNotificationsButton || canManageCameras) && (
        <Box
          sx={{
            display: "flex",
            justifyContent: "flex-end",
            alignItems: "center",
            gap: 1,
            marginBottom: 1,
          }}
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
        </Box>
      )}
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
      <Grid container direction="row" spacing={1}>
        {failedCameras.data
          ? Object.keys(failedCameras.data)
              .sort()
              .map((camera_identifier) => (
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
                      failedCamera={failedCameras.data[camera_identifier]}
                    />
                  </Grid>
                </Grow>
              ))
          : null}
        {cameras.data
          ? Object.keys(cameras.data)
              .sort()
              .map((camera_identifier) => (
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
              ))
          : null}
      </Grid>
    </Container>
  );
}

export default Cameras;
