import { DataBase, TrashCan, Video } from "@carbon/icons-react";
import Alert from "@mui/material/Alert";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  countCamerasBySource,
  filterCamerasBySource,
  useSourceFilterStore,
} from "stores/SourceFilterStore";

import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { SourceFilterToggle } from "components/camera/SourceFilterToggle";
import { VideoLossBanner } from "components/camera/VideoLossBanner";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import { Loading } from "components/loading/Loading";
import RecordingCardLatest from "components/recording/RecordingCardLatest";
import { RecordingModeBanner } from "components/recording/RecordingModeBanner";
import { useAuthContext } from "context/AuthContext";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";
import { useTitle } from "hooks/UseTitle";
import { useCameras, useCamerasFailed } from "lib/api/cameras";
import { useRecordingPlayback, useRecordingSettings } from "lib/api/recording";
import { useDeleteAllRecordings } from "lib/api/recordings";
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
  const deleteAllRecordings = useDeleteAllRecordings();
  const [deleteAllOpen, setDeleteAllOpen] = useState(false);

  const cameras = useCameras({});
  const failedCameras = useCamerasFailed({});
  const hasCamerasConfigured = useHasCamerasConfigured();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const setSourceFilter = useSourceFilterStore(
    (state) => state.setSourceFilter,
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

  const filteredCameraIds = Object.keys(filteredCameras).sort();
  const filteredFailedCameraIds = Object.keys(filteredFailedCameras).sort();
  const visibleCameraIds = [...filteredFailedCameraIds, ...filteredCameraIds];
  const totalCameraCount = sourceCounts.camera + sourceCounts.nvr;
  const isFilteredSubset =
    visibleCameraIds.length > 0 && visibleCameraIds.length < totalCameraCount;
  const hasVisibleCameras = visibleCameraIds.length > 0;

  const deleteAllScopeLabel = isFilteredSubset
    ? `${visibleCameraIds.length} visible ${
        sourceFilter === "nvr" ? "NVR / DVR" : "standalone"
      } ${visibleCameraIds.length === 1 ? "camera" : "cameras"}`
    : `all ${totalCameraCount} ${totalCameraCount === 1 ? "camera" : "cameras"}`;

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      <VideoLossBanner sx={{ mb: 1.5 }} />
      <Box
        sx={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 1,
          mb: 1.5,
        }}
      >
        <SourceFilterToggle
          cameraCount={sourceCounts.camera}
          nvrCount={sourceCounts.nvr}
        />
        {isAdmin && hasVisibleCameras ? (
          <Button
            variant="outlined"
            color="error"
            size="small"
            startIcon={<TrashCan size={16} />}
            data-testid="delete-all-recordings-button"
            onClick={() => setDeleteAllOpen(true)}
          >
            Delete All Recordings
          </Button>
        ) : null}
      </Box>

      {isAdmin ? (
        <ConfirmDeleteDialog
          open={deleteAllOpen}
          onClose={() => setDeleteAllOpen(false)}
          onConfirm={() => {
            deleteAllRecordings.mutate(
              isFilteredSubset
                ? {
                    camera_identifiers: visibleCameraIds,
                    include_continuous: true,
                  }
                : { include_continuous: true },
              { onSuccess: () => setDeleteAllOpen(false) },
            );
          }}
          isPending={deleteAllRecordings.isPending}
          title="Delete all recordings"
          description={`This will permanently delete all event recordings and 24/7 continuous segments for ${deleteAllScopeLabel}. This action cannot be undone.`}
        />
      ) : null}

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

      {hasVisibleCameras ? (
        <Grid container direction="row" spacing={1}>
          {filteredFailedCameraIds.map((camera_identifier) => (
            <GridItem
              key={camera_identifier}
              camera_identifier={camera_identifier}
              failed
            />
          ))}
          {filteredCameraIds.map((camera_identifier) => (
            <GridItem
              key={camera_identifier}
              camera_identifier={camera_identifier}
            />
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
                ? "Switch back to Show Cameras to view standalone camera recordings."
                : "Switch to Show NVR / DVR to view NVR / DVR channel recordings."}
            </Typography>
            <Button
              variant="outlined"
              size="small"
              onClick={() =>
                setSourceFilter(sourceFilter === "nvr" ? "camera" : "nvr")
              }
            >
              {sourceFilter === "nvr" ? "Show Cameras" : "Show NVR / DVR"}
            </Button>
          </Stack>
        </Paper>
      )}
    </Container>
  );
}

export default Recordings;
