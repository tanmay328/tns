import Box from "@mui/material/Box";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Typography from "@mui/material/Typography";
import {
  type RecordingTypeFilter,
  groupEventRecordingsByType,
} from "stores/RecordingTypeFilterStore";

import RecordingCard from "components/recording/RecordingCard";
import * as types from "lib/types";

export interface GroupedEventRecordingsProps {
  camera: types.Camera | types.FailedCamera;
  recordings: types.Recording[];
  filter: RecordingTypeFilter;
  hasContinuousBlocks?: boolean;
  headingVariant?: "subtitle2" | "h6";
  sectionTestId: string;
  sectionTestIdPrefix: string;
}

function RecordingGrid({
  camera,
  recordings,
}: {
  camera: types.Camera | types.FailedCamera;
  recordings: types.Recording[];
}) {
  return (
    <Grid container direction="row" spacing={1}>
      {recordings.map((recording) => (
        <Grow in appear key={recording.id}>
          <Grid
            key={recording.id}
            size={{
              xs: 12,
              sm: 12,
              md: 6,
              lg: 4,
              xl: 3,
            }}
          >
            <RecordingCard camera={camera} recording={recording} />
          </Grid>
        </Grow>
      ))}
    </Grid>
  );
}

export function GroupedEventRecordings({
  camera,
  recordings,
  filter,
  hasContinuousBlocks = false,
  headingVariant = "subtitle2",
  sectionTestId,
  sectionTestIdPrefix,
}: GroupedEventRecordingsProps) {
  const sections = groupEventRecordingsByType(recordings, filter);
  const headingColor =
    headingVariant === "h6" ? "text.primary" : "text.secondary";

  if (sections.length > 0) {
    return (
      <Box data-testid={sectionTestId}>
        {sections.map((section, index) => (
          <Box
            key={section.key}
            data-testid={`${sectionTestIdPrefix}-${section.key}`}
            sx={{ mt: index > 0 ? 2 : 0 }}
          >
            <Typography
              variant={headingVariant}
              color={headingColor}
              sx={{ fontWeight: 600, mb: 1 }}
            >
              {section.title} ({section.recordings.length})
            </Typography>
            <RecordingGrid camera={camera} recordings={section.recordings} />
          </Box>
        ))}
      </Box>
    );
  }

  return (
    <Box data-testid={sectionTestId}>
      {hasContinuousBlocks ? (
        <Typography
          variant={headingVariant}
          color={headingColor}
          sx={{ fontWeight: 600, mb: 1 }}
        >
          Event Recordings ({recordings.length})
        </Typography>
      ) : null}
      <RecordingGrid camera={camera} recordings={recordings} />
    </Box>
  );
}

export default GroupedEventRecordings;
