import Container from "@mui/material/Container";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Box from "@mui/material/Box";
import Tabs from "@mui/material/Tabs";
import Tab from "@mui/material/Tab";
import Chip from "@mui/material/Chip";
import Stack from "@mui/material/Stack";
import { useState } from "react";

import { NoCamerasConfigured } from "components/camera/NoCamerasConfigured";
import { Loading } from "components/loading/Loading";
import RecordingCardLatest from "components/recording/RecordingCardLatest";
import { useHasCamerasConfigured } from "hooks/UseHasCamerasConfigured";
import { useTitle } from "hooks/UseTitle";
import { useCameras, useCamerasFailed } from "lib/api/cameras";
import { objHasValues } from "lib/helpers";
import { SeparateRecordingsView } from "./SeparateRecordingsView";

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

  const [currentTab, setCurrentTab] = useState<"live" | "separate">("live");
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

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 1 }}>
      <Box sx={{ borderBottom: 1, borderColor: "divider", mb: 2 }}>
        <Tabs
          value={currentTab}
          onChange={(_, val) => setCurrentTab(val)}
          aria-label="recording categories"
          sx={{
            "& .MuiTab-root": {
              textTransform: "none",
              fontWeight: 700,
              fontSize: "0.95rem",
              minHeight: 48,
            },
          }}
        >
          <Tab
            value="live"
            label={
              <Stack direction="row" spacing={1} alignItems="center">
                <span>Live Recordings</span>
                <Chip
                  label="24/7 Continuous"
                  size="small"
                  variant="outlined"
                  color="primary"
                  sx={{ height: 20, fontSize: "0.68rem", fontWeight: 700 }}
                />
              </Stack>
            }
          />
          <Tab
            value="separate"
            label={
              <Stack direction="row" spacing={1} alignItems="center">
                <span>Separate Recordings</span>
                <Chip
                  label="Manual Clips"
                  size="small"
                  sx={{
                    height: 20,
                    fontSize: "0.68rem",
                    fontWeight: 700,
                    backgroundColor: "#7c3aed",
                    color: "white",
                  }}
                />
              </Stack>
            }
          />
        </Tabs>
      </Box>

      {currentTab === "separate" ? (
        <SeparateRecordingsView />
      ) : (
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
      )}
    </Container>
  );
}

export default Recordings;
