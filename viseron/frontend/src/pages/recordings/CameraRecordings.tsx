import { Time, TrashCan } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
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
import { RecordingHeader } from "components/recording/RecordingHeader";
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
  getDisplayDateStringFromDayjs,
} from "lib/helpers/dates";

type CameraRecordingsParams = {
  camera_identifier: string;
};

function CameraRecordings() {
  const { camera_identifier } = useParams<
    keyof CameraRecordingsParams
  >() as CameraRecordingsParams;
  const { auth, user } = useAuthContext();
  const [startDate, setStartDate] = useState<Dayjs | null>(null);
  const [endDate, setEndDate] = useState<Dayjs | null>(null);
  const [deleteAllOpen, setDeleteAllOpen] = useState(false);
  const [deleteDateTarget, setDeleteDateTarget] = useState<string | null>(null);

  const canDelete =
    !auth.enabled || user?.role === "admin" || user?.role === "write";
  const deleteRecording = useDeleteRecording();
  const recordingTypeFilter = useRecordingTypeFilterStore(
    (state) => state.recordingTypeFilter,
  );
  const setRecordingTypeFilter = useRecordingTypeFilterStore(
    (state) => state.setRecordingTypeFilter,
  );

  const recordingsQuery = useRecordings({
    camera_identifier,
    failed: true,
  });
  const continuousQuery = useContinuousRecordingsCamera({
    camera_identifier,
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

  const eventDates = recordingsQuery.data
    ? Object.keys(recordingsQuery.data)
    : [];
  const continuousDates = continuousQuery.data
    ? Object.keys(continuousQuery.data)
    : [];
  const availableDates = Array.from(
    new Set([...eventDates, ...continuousDates]),
  );

  if (availableDates.length === 0) {
    return (
      <ErrorMessage
        text={`No recordings for ${cameraQuery.data.name}`}
        image={
          <VoidSvg width={150} height={150} role="img" aria-label="Void" />
        }
      />
    );
  }

  const totalDays = availableDates.length;
  const filteredDates = availableDates
    .filter((date) => {
      const d = getDayjsFromDateString(date);
      if (startDate && d.isBefore(startDate, "day")) {
        return false;
      }
      if (endDate && d.isAfter(endDate, "day")) {
        return false;
      }
      return true;
    })
    .slice()
    .sort()
    .reverse();

  const handleClearDates = () => {
    setStartDate(null);
    setEndDate(null);
  };

  const deleteTargetDisplayDate = deleteDateTarget
    ? getDisplayDateStringFromDayjs(getDayjsFromDateString(deleteDateTarget))
    : "";

  const allEventsInDateRange = filteredDates.flatMap((date) =>
    Object.values(recordingsQuery.data?.[date] ?? {}),
  );
  const allContinuousInDateRange = filteredDates.flatMap(
    (date) => continuousQuery.data?.[date] ?? [],
  );
  const typeFilterCounts = countRecordingsByType(
    allEventsInDateRange,
    allContinuousInDateRange,
  );

  const visibleDateEntries = filteredDates
    .map((date) => {
      const dayEventMap = recordingsQuery.data?.[date] ?? {};
      const dayEventList = Object.values(dayEventMap)
        .filter((recording) =>
          matchesEventRecordingType(recording, recordingTypeFilter),
        )
        .slice()
        .sort((a, b) => b.start_timestamp - a.start_timestamp);
      const dayContinuousBlocks = includesContinuousRecordings(
        recordingTypeFilter,
      )
        ? (continuousQuery.data?.[date] ?? [])
            .slice()
            .sort((a, b) => b.start_timestamp - a.start_timestamp)
        : [];
      return { date, dayEventList, dayContinuousBlocks };
    })
    .filter(
      (entry) =>
        entry.dayEventList.length > 0 || entry.dayContinuousBlocks.length > 0,
    );

  return (
    <Container sx={{ paddingX: { xs: 1, md: 2 }, paddingY: 0.5 }}>
      <RecordingHeader
        camera={cameraQuery.data}
        totalDays={totalDays}
        availableDates={availableDates}
        startDate={startDate}
        endDate={endDate}
        onStartDateChange={setStartDate}
        onEndDateChange={setEndDate}
        onClearDates={handleClearDates}
        onDeleteAll={canDelete ? () => setDeleteAllOpen(true) : undefined}
        deleteAllPending={deleteRecording.isPending}
      />

      <Box sx={{ mt: 1, mb: 1.5 }}>
        <RecordingTypeFilter counts={typeFilterCounts} />
      </Box>

      {canDelete ? (
        <>
          <ConfirmDeleteDialog
            open={deleteAllOpen}
            onClose={() => setDeleteAllOpen(false)}
            onConfirm={() => {
              deleteRecording.mutate(
                {
                  identifier: camera_identifier,
                  failed: cameraQuery.data.failed,
                  include_continuous: true,
                },
                { onSuccess: () => setDeleteAllOpen(false) },
              );
            }}
            isPending={deleteRecording.isPending}
            title="Delete all camera recordings"
            description={`Delete all event recordings and 24/7 continuous footage for ${cameraQuery.data.name}? This action cannot be undone.`}
          />
          <ConfirmDeleteDialog
            open={Boolean(deleteDateTarget)}
            onClose={() => setDeleteDateTarget(null)}
            onConfirm={() => {
              if (!deleteDateTarget) {
                return;
              }
              deleteRecording.mutate(
                {
                  identifier: camera_identifier,
                  date: deleteDateTarget,
                  failed: cameraQuery.data.failed,
                  include_continuous: true,
                },
                { onSuccess: () => setDeleteDateTarget(null) },
              );
            }}
            isPending={deleteRecording.isPending}
            title="Delete all recordings for this day"
            description={`Delete all event recordings and 24/7 continuous footage for ${cameraQuery.data.name} on ${deleteTargetDisplayDate}? This action cannot be undone.`}
          />
        </>
      ) : null}

      {filteredDates.length === 0 ? (
        <Paper variant="outlined" sx={{ p: 4, textAlign: "center", mt: 2 }}>
          <Typography variant="body1" color="text.secondary">
            No recordings found in the selected date range.
          </Typography>
        </Paper>
      ) : visibleDateEntries.length === 0 ? (
        <Paper
          variant="outlined"
          data-testid="recording-type-filter-empty-state"
          sx={{ p: 4, textAlign: "center", mt: 2, borderRadius: 2 }}
        >
          <Stack spacing={1.5} alignItems="center">
            <Typography variant="h6" sx={{ fontWeight: 600 }}>
              {`No ${RECORDING_TYPE_FILTER_LABELS[recordingTypeFilter]} recordings found`}
            </Typography>
            <Typography variant="body2" color="text.secondary">
              Try selecting another recording type or view all recordings for{" "}
              {cameraQuery.data.name}.
            </Typography>
            <Button
              variant="outlined"
              size="small"
              data-testid="show-all-recordings-button"
              onClick={() => setRecordingTypeFilter("all")}
            >
              Show All Recordings
            </Button>
          </Stack>
        </Paper>
      ) : (
        <Stack spacing={3} sx={{ mt: 1.5, pb: 3 }}>
          {visibleDateEntries.map(
            ({ date, dayEventList, dayContinuousBlocks }, dateIndex) => {
              const displayDate = getDisplayDateStringFromDayjs(
                getDayjsFromDateString(date),
              );
              const continuousSummary =
                summarizeContinuousBlocks(dayContinuousBlocks);
              const timelineHref = `/events?tab=timeline&date=${encodeURIComponent(date)}&camera=${encodeURIComponent(camera_identifier)}`;

              return (
                <Box key={date} data-testid={`recordings-date-section-${date}`}>
                  {dateIndex > 0 ? <Divider sx={{ mb: 2 }} /> : null}
                  <Stack
                    direction={{ xs: "column", sm: "row" }}
                    alignItems={{ xs: "flex-start", sm: "center" }}
                    justifyContent="space-between"
                    spacing={1}
                    sx={{ mb: 1.5 }}
                  >
                    <Stack
                      direction="row"
                      alignItems="center"
                      spacing={1}
                      flexWrap="wrap"
                      useFlexGap
                    >
                      <Typography variant="h6" sx={{ fontWeight: 700 }}>
                        {displayDate}
                      </Typography>
                      {dayContinuousBlocks.length > 0 ? (
                        <Chip
                          label={`24/7 • ${dayContinuousBlocks.length} ${
                            dayContinuousBlocks.length === 1
                              ? "block"
                              : "blocks"
                          } • ${formatContinuousHours(
                            continuousSummary.totalDurationSeconds,
                          )} • ${formatBytes(continuousSummary.totalSizeBytes)}`}
                          size="small"
                          variant="outlined"
                          color="success"
                        />
                      ) : null}
                      {dayEventList.length > 0 ? (
                        <Chip
                          label={`${dayEventList.length} ${
                            dayEventList.length === 1 ? "Event" : "Events"
                          }`}
                          size="small"
                          variant="outlined"
                          color="info"
                        />
                      ) : null}
                    </Stack>

                    <Stack direction="row" spacing={1} alignItems="center">
                      <Button
                        size="small"
                        variant="outlined"
                        component={Link}
                        to={timelineHref}
                        startIcon={<Time size={16} />}
                        data-testid={`timeline-date-${date}`}
                      >
                        Open in Timeline
                      </Button>
                      {canDelete ? (
                        <Button
                          size="small"
                          variant="outlined"
                          color="error"
                          startIcon={<TrashCan size={16} />}
                          disabled={deleteRecording.isPending}
                          data-testid={`delete-date-recordings-${date}`}
                          onClick={() => setDeleteDateTarget(date)}
                        >
                          Delete Day
                        </Button>
                      ) : null}
                    </Stack>
                  </Stack>

                  {dayContinuousBlocks.length > 0 ? (
                    <Box
                      sx={{ mb: dayEventList.length > 0 ? 2 : 0 }}
                      data-testid={`continuous-recordings-section-${date}`}
                    >
                      <Typography
                        variant="subtitle2"
                        color="text.secondary"
                        sx={{ fontWeight: 600, mb: 1 }}
                      >
                        24/7 Continuous Recordings ({dayContinuousBlocks.length}
                        )
                      </Typography>
                      <Grid container direction="row" spacing={1}>
                        {dayContinuousBlocks.map((block) => (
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

                  {dayEventList.length > 0 ? (
                    <Box data-testid={`event-recordings-section-${date}`}>
                      {dayContinuousBlocks.length > 0 ? (
                        <Typography
                          variant="subtitle2"
                          color="text.secondary"
                          sx={{ fontWeight: 600, mb: 1 }}
                        >
                          Event Recordings ({dayEventList.length})
                        </Typography>
                      ) : null}
                      <Grid container direction="row" spacing={1}>
                        {dayEventList.map((recording) => (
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
                              <RecordingCard
                                camera={cameraQuery.data}
                                recording={recording}
                              />
                            </Grid>
                          </Grow>
                        ))}
                      </Grid>
                    </Box>
                  ) : null}
                </Box>
              );
            },
          )}
        </Stack>
      )}
    </Container>
  );
}

export default CameraRecordings;
