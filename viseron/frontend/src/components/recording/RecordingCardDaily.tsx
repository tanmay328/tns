import {
  CloudOffline,
  Download,
  FolderDetailsReference,
  TrashCan,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import LazyLoad from "react-lazyload";
import { Link } from "react-router-dom";

import MutationIconButton from "components/buttons/MutationIconButton";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import { getVideoElement } from "components/player/utils";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import {
  formatContinuousHours,
  summarizeContinuousBlocks,
} from "components/recording/utils";
import { usePermissions } from "hooks/usePermissions";
import { PERMISSIONS } from "lib/permissions";
import { useExportRecording } from "hooks/UseExportRecording";
import { useDeleteRecording } from "lib/api/recordings";
import { formatBytes, objHasValues } from "lib/helpers";
import {
  getDayjsFromDateString,
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import * as types from "lib/types";

interface RecordingCardDailyProps {
  camera: types.Camera | types.FailedCamera;
  date: string;
  recording: types.Recording | null;
  eventCount?: number;
  continuousBlocks?: types.ContinuousRecordingBlock[];
}

export default function RecordingCardDaily({
  camera,
  date,
  recording,
  eventCount = 0,
  continuousBlocks = [],
}: RecordingCardDailyProps) {
  const theme = useTheme();
  const { isAdmin, can } = usePermissions();
  const canExport = can(PERMISSIONS.playbackExport);
  const deleteRecording = useDeleteRecording();
  const exportRecording = useExportRecording();
  const [confirmOpen, setConfirmOpen] = useState(false);

  const hasEventRecording = objHasValues<types.Recording>(recording);
  const hasContinuous = continuousBlocks.length > 0;
  const hasAnyRecording = hasEventRecording || hasContinuous;
  const continuousSummary = summarizeContinuousBlocks(continuousBlocks);
  const latestContinuous = hasContinuous
    ? continuousBlocks.reduce((latest, block) =>
        block.end_timestamp > latest.end_timestamp ? block : latest,
      )
    : null;

  const dailyPath = `/recordings/${camera.identifier}/${date}`;
  const displayDate = getDisplayDateStringFromDayjs(
    getDayjsFromDateString(date),
  );

  const summaryParts: string[] = [];
  if (eventCount > 0) {
    summaryParts.push(
      `${eventCount} ${eventCount === 1 ? "event clip" : "event clips"}`,
    );
  }
  if (hasContinuous) {
    summaryParts.push(
      `${formatContinuousHours(continuousSummary.totalDurationSeconds)} continuous`,
    );
  }
  if (continuousSummary.totalSizeBytes > 0) {
    summaryParts.push(formatBytes(continuousSummary.totalSizeBytes));
  }

  return (
    <Card
      variant="outlined"
      data-testid={`recording-card-daily-${date}`}
      sx={[
        {
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
        },
        camera.failed && {
          border: `2px solid ${
            camera.retrying
              ? theme.palette.warning.main
              : theme.palette.error.main
          }`,
        },
      ]}
    >
      <CardContent sx={{ pb: 1 }}>
        <Stack
          direction="row"
          justifyContent="space-between"
          alignItems="center"
          spacing={1}
        >
          {hasAnyRecording ? (
            <Typography
              variant="h6"
              component={Link}
              to={dailyPath}
              sx={{
                color: "inherit",
                textDecoration: "none",
                "&:hover": { textDecoration: "underline" },
              }}
            >
              {displayDate}
            </Typography>
          ) : (
            <Typography variant="h6">{displayDate}</Typography>
          )}
          {hasContinuous ? (
            <Chip
              label="24/7"
              size="small"
              color="success"
              variant="outlined"
            />
          ) : null}
        </Stack>
        {summaryParts.length > 0 ? (
          <Typography
            variant="caption"
            color="text.secondary"
            sx={{ display: "block", mt: 0.5 }}
          >
            {summaryParts.join(" • ")}
          </Typography>
        ) : null}
      </CardContent>
      <CardMedia>
        <LazyLoad
          height={200}
          offset={500}
          placeholder={
            <VideoPlayerPlaceholder
              aspectRatio={camera.mainstream.width / camera.mainstream.height}
            />
          }
        >
          {hasEventRecording ? (
            getVideoElement(camera, recording)
          ) : latestContinuous ? (
            getVideoElement(camera, latestContinuous)
          ) : (
            <Box
              sx={{
                width: "100%",
                height: 200,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                backgroundColor: theme.palette.background.default,
              }}
            >
              <CloudOffline
                size={48}
                style={{
                  color: theme.palette.text.secondary,
                  opacity: 0.5,
                }}
              />
            </Box>
          )}
        </LazyLoad>
      </CardMedia>
      <CardActions>
        <Stack
          direction="row"
          alignItems="center"
          justifyContent="space-between"
          spacing={2}
          sx={{ width: "100%", paddingX: 1 }}
        >
          {hasEventRecording && recording ? (
            <Typography variant="body2" sx={{ whiteSpace: "pre-line" }}>
              Latest recording:{"\n"}
              <span style={{ color: theme.palette.info.main }}>
                {getTimeStringFromDayjs(
                  getDayjsFromDateTimeString(recording.start_time),
                )}
              </span>
            </Typography>
          ) : latestContinuous ? (
            <Typography variant="body2" sx={{ whiteSpace: "pre-line" }}>
              Latest 24/7:{"\n"}
              <span style={{ color: theme.palette.info.main }}>
                {getTimeStringFromDayjs(
                  getDayjsFromDateTimeString(latestContinuous.start_time),
                )}
              </span>
            </Typography>
          ) : (
            <Typography variant="body2">No recordings found</Typography>
          )}
          <Stack direction="row" spacing={1}>
            <Tooltip title="View All Videos">
              <span>
                <IconButton
                  component={Link}
                  to={dailyPath}
                  disabled={!hasAnyRecording}
                  aria-label={`View recordings for ${displayDate}`}
                >
                  <FolderDetailsReference size={20} />
                </IconButton>
              </span>
            </Tooltip>
            <Tooltip title="Download Recording">
              <span hidden={!canExport}>
                <IconButton
                  disabled={!hasEventRecording}
                  aria-label={`Download recording for ${displayDate}`}
                  onClick={() => {
                    if (recording) {
                      exportRecording(camera.identifier, recording.id);
                    }
                  }}
                >
                  <Download size={20} />
                </IconButton>
              </span>
            </Tooltip>
            {isAdmin ? (
              <>
                <Tooltip title="Delete Day">
                  <span>
                    <MutationIconButton
                      mutation={deleteRecording}
                      color="error"
                      disabled={!hasAnyRecording}
                      aria-label={`Delete recordings for ${displayDate}`}
                      onClick={() => setConfirmOpen(true)}
                    >
                      <TrashCan size={20} />
                    </MutationIconButton>
                  </span>
                </Tooltip>
                <ConfirmDeleteDialog
                  open={confirmOpen}
                  onClose={() => setConfirmOpen(false)}
                  onConfirm={() => {
                    deleteRecording.mutate(
                      {
                        identifier: camera.identifier,
                        date,
                        failed: camera.failed,
                        include_continuous: true,
                      },
                      { onSuccess: () => setConfirmOpen(false) },
                    );
                  }}
                  isPending={deleteRecording.isPending}
                  title="Delete day recordings"
                  description={`Delete all event recordings and 24/7 continuous footage for ${displayDate}? This action cannot be undone.`}
                />
              </>
            ) : null}
          </Stack>
        </Stack>
      </CardActions>
    </Card>
  );
}
