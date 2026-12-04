import Alert from "@mui/material/Alert";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import { Link } from "react-router-dom";

import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { Loading } from "components/loading/Loading";
import RecordingCardLatest from "components/recording/RecordingCardLatest";
import { RecordingModeBanner } from "components/recording/RecordingModeBanner";
import { useAuthContext } from "context/AuthContext";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";
import { useTitle } from "hooks/UseTitle";
import { useCameras, useCamerasFailed } from "lib/api/cameras";
import { useRecordingPlayback, useRecordingSettings } from "lib/api/recording";
import { objHasValues } from "lib/helpers";

function GridItem({
  camera_identifier,
  failed,
}: {
  camera_identifier: string;
  failed?: boolean;
}) {
  return (
    <Grow in appear key={camera_identifier}>
      <Grid
        key={camera_identifier}
        size={{
          xs: 12,
          sm: 12,
          md: 6,
          lg: 4,
          xl: 3,
        }}
      >
        <RecordingCardLatest
          camera_identifier={camera_identifier}
          failed={failed}
        />
      </Grid>
    </Grow>
  );
}

function Recordings() {
  useTitle("Recordings");

  const { auth, user } = useAuthContext();
  const canReadPlayback =
    !auth.enabled || user?.role === "admin" || user?.role === "write";
  const isAdmin = !auth.enabled || user?.role === "admin";
  const playbackQuery = useRecordingPlayback(canReadPlayback);
  const settingsQuery = useRecordingSettings(isAdmin);

  const cameras = useCameras({});
  const failedCameras = useCamerasFailed({});
  const hasCamerasConfigured = useHasCamerasConfigured();

  if (cameras.isPending || failedCameras.isPending) {
    return <Loading text="Loading Recordings" />;
  }

  if (!(
    objHasValues<typeof cameras.data>(cameras.data) ||
    objHasValues<typeof failedCameras.data>(failedCameras.data)
  )) {
    return hasCamerasConfigured ? (
      <Loading text="Waiting for cameras to register" />
    ) : (
      <NoCamerasConfigured />
    );
  }

  const summary = playbackQuery.data?.summary;
  const showModeBanner =
    Boolean(summary) && playbackQuery.data?.playback.show_mode_banner !== false;
  const isRecordingDisabled = Boolean(
    summary &&
    (summary.mode === "off" ||
      (!summary.events_enabled && !summary.continuous_enabled)),
  );

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      {showModeBanner && summary ? (
        <RecordingModeBanner
          summary={summary}
          isAdmin={isAdmin}
          variant="header"
          showEventsLink
          storagePath={
            isAdmin ? settingsQuery.data?.storage.recorder_path : undefined
          }
        />
      ) : null}

      {isRecordingDisabled ? (
        <Alert
          severity="warning"
          sx={{ mb: 1.5 }}
          action={
            isAdmin ? (
              <Button
                component={Link}
                to="/settings/recording"
                color="inherit"
                size="small"
                variant="outlined"
              >
                Configure Recording
              </Button>
            ) : undefined
          }
        >
          Recording is currently disabled (Off — Live View Only). Enable Motion
          Only, 24/7 Continuous, or AI Object Detection (YOLO) to start saving
          recordings.
        </Alert>
      ) : null}

      <Grid container direction="row" spacing={1}>
        {failedCameras.data
          ? Object.keys(failedCameras.data)
              .sort()
              .map((camera_identifier) => (
                <GridItem
                  key={camera_identifier}
                  camera_identifier={camera_identifier}
                  failed
                />
              ))
          : null}
        {cameras.data
          ? Object.keys(cameras.data)
              .sort()
              .map((camera_identifier) => (
                <GridItem
                  key={camera_identifier}
                  camera_identifier={camera_identifier}
                />
              ))
          : null}
      </Grid>
    </Container>
  );
}

export default Recordings;
