import { Time } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Container from "@mui/material/Container";
import Divider from "@mui/material/Divider";
import Grid from "@mui/material/Grid";
import Grow from "@mui/material/Grow";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Typography from "@mui/material/Typography";
import { Dayjs } from "dayjs";
import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  RECORDING_TYPE_FILTER_LABELS,
  countRecordingsByType,
  includesContinuousRecordings,
  matchesEventRecordingType,
  useRecordingTypeFilterStore,
} from "stores/RecordingTypeFilterStore";
import ServerDown from "svg/undraw/server_down.svg?react";
import VoidSvg from "svg/undraw/void.svg?react";

import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import { ErrorMessage } from "components/error/ErrorMessage";
import { Loading } from "components/loading/Loading";
import ContinuousRecordingCard from "components/recording/ContinuousRecordingCard";
import RecordingCard from "components/recording/RecordingCard";
import { RecordingHeaderDaily } from "components/recording/RecordingHeaderDaily";
import { RecordingTypeFilter } from "components/recording/RecordingTypeFilter";
import {
  formatContinuousHours,
  summarizeContinuousBlocks,
} from "components/recording/utils";
import { useAuthContext } from "context/AuthContext";
import { useTitle } from "hooks/UseTitle";
import { useCamera } from "lib/api/camera";
import {
  useContinuousRecordingsCamera,
  useDeleteRecording,
  useRecordings,
} from "lib/api/recordings";
import { formatBytes } from "lib/helpers";
import {
  getDayjsFromDateString,
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
} from "lib/helpers/dates";

type CameraRecordingsDailyParams = {
  camera_identifier: string;
  date: string;
};
function CameraRecordingsDaily() {
  const { camera_identifier, date } = useParams<
    keyof CameraRecordingsDailyParams
  >() as CameraRecordingsDailyParams;
  const { user } = useAuthContext();

  const [startTime, setStartTime] = useState<Dayjs | null>(null);
  const [endTime, setEndTime] = useState<Dayjs | null>(null);
  const [triggerTypeFilter, setTriggerTypeFilter] = useState<string[]>([]);
  const [deleteDayOpen, setDeleteDayOpen] = useState(false);

  const canDelete = !user || user.role === "admin" || user.role === "write";
  const deleteRecording = useDeleteRecording();
  const recordingTypeFilter = useRecordingTypeFilterStore(
    (state) => state.recordingTypeFilter,
  );
  const setRecordingTypeFilter = useRecordingTypeFilterStore(
    (state) => state.setRecordingTypeFilter,
  );

  const recordingsQuery = useRecordings({
    camera_identifier,
    date,
    failed: true,
  });
  const continuousQuery = useContinuousRecordingsCamera({
    camera_identifier,
    date,
    failed: true,
  });
  const cameraQuery = useCamera(camera_identifier, true);

  useTitle(
    `Recordings${cameraQuery.data ? ` | ${cameraQuery.data.name}` : ""}`,
  );

  if (
    cameraQuery.isError ||
    (recordingsQuery.isError && continuousQuery.isError)
  ) {
    return (
      <ErrorMessage
        text="Error loading recordings"
        subtext={
          recordingsQuery.error?.message ||
          continuousQuery.error?.message ||
          cameraQuery.error?.message
        }
        image={
          <ServerDown width={150} height={150} role="img" aria-label="Void" />
        }
      />
    );
  }

  if (
    recordingsQuery.isPending ||
    continuousQuery.isPending ||
    cameraQuery.isPending
  ) {
    return <Loading text="Loading Recordings" />;
  }

  const eventRecordingsMap = recordingsQuery.data?.[date] ?? {};
  const allRecordings = Object.keys(eventRecordingsMap);
  const continuousBlocks = continuousQuery.data?.[date] ?? [];

  if (allRecordings.length === 0 && continuousBlocks.length === 0) {
    return (
      <ErrorMessage
        text={`No recordings for ${cameraQuery.data.name} - ${date}`}
        image={
          <VoidSvg width={150} height={150} role="img" aria-label="Void" />
        }
      />
    );
  }

  const totalVideos = allRecordings.length;

  const timeFilteredEventKeys =
    startTime && endTime
      ? allRecordings.filter((recording) => {
          const recordingData = eventRecordingsMap[recording];
          const recordingTime = getDayjsFromDateTimeString(
            recordingData.start_time,
          );
          return (
            (recordingTime.isAfter(startTime) ||
              recordingTime.isSame(startTime)) &&
            (recordingTime.isBefore(endTime) || recordingTime.isSame(endTime))
          );
        })
      : allRecordings;

  const timeFilteredContinuousBlocks = (
    startTime && endTime
      ? continuousBlocks.filter((block) => {
          const blockStart = getDayjsFromDateTimeString(block.start_time);
          const blockEnd = getDayjsFromDateTimeString(block.end_time);
          return !blockEnd.isBefore(startTime) && !blockStart.isAfter(endTime);
        })
      : continuousBlocks
  )
    .slice()
    .sort((a, b) => b.start_timestamp - a.start_timestamp);

  const typeFilterCounts = countRecordingsByType(
    timeFilteredEventKeys.map((key) => eventRecordingsMap[key]),
    timeFilteredContinuousBlocks,
  );

  const filteredRecordings = timeFilteredEventKeys.filter((recording) => {
    const recordingData = eventRecordingsMap[recording];
    const modeMatch = matchesEventRecordingType(
      recordingData,
      recordingTypeFilter,
    );
    const triggerTypeMatch =
      triggerTypeFilter.length === 0 ||
      Boolean(
        recordingData.trigger_type &&
        triggerTypeFilter.includes(recordingData.trigger_type),
      );
    return modeMatch && triggerTypeMatch;
  });

  const filteredContinuousBlocks = includesContinuousRecordings(
    recordingTypeFilter,
  )
    ? timeFilteredContinuousBlocks
    : [];

  const continuousSummary = summarizeContinuousBlocks(filteredContinuousBlocks);
  const displayDate = getDisplayDateStringFromDayjs(
    getDayjsFromDateString(date),
  );
  const timelineHref = `/events?tab=timeline&date=${encodeURIComponent(date)}&camera=${encodeURIComponent(camera_identifier)}`;

  const handleStartTimeChange = (newValue: Dayjs | null) => {
    if (newValue) {
      // Set time with the correct date context
      const timeWithDate = getDayjsFromDateString(date)
        .hour(newValue.hour())
        .minute(newValue.minute())
        .second(newValue.second());
      setStartTime(timeWithDate);
    } else {
      setStartTime(null);
    }
  };

  const handleEndTimeChange = (newValue: Dayjs | null) => {
    if (newValue) {
      // Set time with the correct date context
      const timeWithDate = getDayjsFromDateString(date)
        .hour(newValue.hour())
        .minute(newValue.minute())
        .second(newValue.second());
      setEndTime(timeWithDate);
    } else {
      setEndTime(null);
    }
  };

  const handleClearTimes = () => {
    setStartTime(null);
    setEndTime(null);
  };

  const handleTriggerTypeChange = (
    _event: React.MouseEvent<HTMLElement>,
    newTypes: string[],
  ) => {
    setTriggerTypeFilter(newTypes);
  };

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      <RecordingHeaderDaily
        camera={cameraQuery.data}
        date={date}
        totalVideos={totalVideos}
        totalContinuousBlocks={continuousBlocks.length}
        startTime={startTime}
        endTime={endTime}
        triggerTypeFilter={triggerTypeFilter}
        onStartTimeChange={handleStartTimeChange}
        onEndTimeChange={handleEndTimeChange}
        onClearTimes={handleClearTimes}
        onTriggerTypeChange={handleTriggerTypeChange}
        onDeleteDay={canDelete ? () => setDeleteDayOpen(true) : undefined}
        deleteDayPending={deleteRecording.isPending}
      />

      <Box sx={{ mt: 1, mb: 1.5 }}>
        <RecordingTypeFilter counts={typeFilterCounts} />
      </Box>

      {canDelete ? (
        <ConfirmDeleteDialog
          open={deleteDayOpen}
          onClose={() => setDeleteDayOpen(false)}
          onConfirm={() => {
            deleteRecording.mutate(
              {
                identifier: camera_identifier,
                date,
                failed: cameraQuery.data.failed,
                include_continuous: true,
              },
              { onSuccess: () => setDeleteDayOpen(false) },
            );
          }}
          isPending={deleteRecording.isPending}
          title="Delete all recordings for this day"
          description={`Delete all event recordings and 24/7 continuous segments for ${cameraQuery.data.name} on ${displayDate}? This action cannot be undone.`}
        />
      ) : null}

      {filteredContinuousBlocks.length === 0 &&
      filteredRecordings.length === 0 ? (
        <Paper
          variant="outlined"
          data-testid="recording-type-filter-empty-state"
          sx={{ p: 4, textAlign: "center", mt: 2, borderRadius: 2 }}
        >
          <Stack spacing={1.5} alignItems="center">
            <Typography variant="h6" sx={{ fontWeight: 600 }}>
              {recordingTypeFilter !== "all"
                ? `No ${RECORDING_TYPE_FILTER_LABELS[recordingTypeFilter]} recordings found`
                : "No recordings match the selected filters"}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Try selecting another recording type or show all recordings for{" "}
              {displayDate}.
            </Typography>
            <Button
              variant="outlined"
              size="small"
              data-testid="show-all-recordings-button"
              onClick={() => {
                setRecordingTypeFilter("all");
                setTriggerTypeFilter([]);
                handleClearTimes();
              }}
            >
              Show All Recordings
            </Button>
          </Stack>
        </Paper>
      ) : null}

      {filteredContinuousBlocks.length > 0 ? (
        <Box sx={{ mb: 2 }} data-testid="continuous-recordings-section">
          <Stack
            direction={{ xs: "column", sm: "row" }}
            alignItems={{ xs: "flex-start", sm: "center" }}
            justifyContent="space-between"
            spacing={1}
            sx={{ mb: 1, mt: 1 }}
          >
            <Box>
              <Typography variant="h6" sx={{ fontWeight: 600 }}>
                24/7 Continuous Recordings
              </Typography>
              <Typography variant="body2" color="text.secondary">
                {filteredContinuousBlocks.length}{" "}
                {filteredContinuousBlocks.length === 1 ? "block" : "blocks"} •{" "}
                {formatContinuousHours(continuousSummary.totalDurationSeconds)}{" "}
                • {formatBytes(continuousSummary.totalSizeBytes)}
              </Typography>
            </Box>
            <Button
              size="small"
              variant="outlined"
              component={Link}
              to={timelineHref}
              startIcon={<Time size={16} />}
            >
              Open in Timeline
            </Button>
          </Stack>

          <Grid container direction="row" spacing={1}>
            {filteredContinuousBlocks.map((block) => (
              <Grow in appear key={block.id}>
                <Grid
                  key={block.id}
                  size={{
                    xs: 12,
                    sm: 12,
                    md: 6,
                    lg: 4,
                    xl: 3,
                  }}
                >
                  <ContinuousRecordingCard
                    camera={cameraQuery.data}
                    block={block}
                  />
                </Grid>
              </Grow>
            ))}
          </Grid>
        </Box>
      ) : null}

      {filteredContinuousBlocks.length > 0 && filteredRecordings.length > 0 ? (
        <Divider sx={{ my: 2 }} />
      ) : null}

      {filteredRecordings.length > 0 ? (
        <Box data-testid="event-recordings-section">
          {filteredContinuousBlocks.length > 0 ? (
            <Typography variant="h6" sx={{ fontWeight: 600, mb: 1 }}>
              Event Recordings ({filteredRecordings.length})
            </Typography>
          ) : null}
          <Grid container direction="row" spacing={1}>
            {filteredRecordings
              .slice()
              .reverse()
              .map((recording) => (
                <Grow in appear key={recording}>
                  <Grid
                    key={recording}
                    size={{
                      xs: 12,
                      sm: 12,
                      md: 6,
                      lg: 4,
                      xl: 3,
                    }}
                  >
                    <RecordingCard
                      camera={cameraQuery.data}
                      recording={eventRecordingsMap[recording]}
                    />
                  </Grid>
                </Grow>
              ))}
          </Grid>
        </Box>
      ) : null}
    </Container>
  );
}

export default CameraRecordingsDaily;
