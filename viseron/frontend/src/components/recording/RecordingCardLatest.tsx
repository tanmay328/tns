import {
  Download,
  FolderDetails,
  FolderOff,
  FolderOpen,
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
  getAllContinuousBlocks,
  getLatestContinuousBlock,
  summarizeContinuousBlocks,
} from "components/recording/utils";
import { useAuthContext } from "context/AuthContext";
import { useExportRecording } from "hooks/UseExportRecording";
import { useCamera } from "lib/api/camera";
import { useOpenNativeDirectory } from "lib/api/recording";
import {
  useContinuousRecordingsCamera,
  useDeleteRecording,
  useRecordings,
} from "lib/api/recordings";
import { formatBytes, objHasValues } from "lib/helpers";
import {
  getDayjsFromDateTimeString,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import * as types from "lib/types";

interface RecordingCardLatestProps {
  camera_identifier: string;
  failed?: boolean;
}

export default function RecordingCardLatest({
  camera_identifier,
  failed,
}: RecordingCardLatestProps) {
  const theme = useTheme();
  const { auth, user } = useAuthContext();
  const deleteRecording = useDeleteRecording();
  const exportRecording = useExportRecording();
  const openNativeDirectory = useOpenNativeDirectory();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const canWrite =
    !auth.enabled || user?.role === "admin" || user?.role === "write";

  const recordingsQuery = useRecordings({
    camera_identifier,
    latest: true,
    daily: true,
    failed,
  });

  const continuousQuery = useContinuousRecordingsCamera({
    camera_identifier,
    failed,
  });

  const cameraQuery = useCamera(camera_identifier, failed);

  let recording: types.Recording | undefined;
  if (
    objHasValues<types.RecordingsCamera>(recordingsQuery.data) &&
    objHasValues<types.RecordingsCamera>(
      Object.values(recordingsQuery.data)[0],
    ) &&
    objHasValues<types.RecordingsCamera>(
      Object.values(Object.values(recordingsQuery.data)[0])[0],
    )
  ) {
    const recordingDate = Object.values(recordingsQuery.data)[0];
    recording = Object.values(recordingDate)[0];
  }

  const latestContinuous = getLatestContinuousBlock(continuousQuery.data);
  const continuousSummary = summarizeContinuousBlocks(
    getAllContinuousBlocks(continuousQuery.data),
  );

  const hasEventRecording = objHasValues<types.Recording>(recording);
  const hasContinuousRecording = Boolean(latestContinuous);
  const hasAnyRecording = hasEventRecording || hasContinuousRecording;

  let text = "No recordings found";
  if (
    recordingsQuery.status === "error" &&
    continuousQuery.status === "error"
  ) {
    text = "Error getting latest recording";
  } else if (
    !hasAnyRecording &&
    (recordingsQuery.status === "pending" ||
      continuousQuery.status === "pending")
  ) {
    text = "Loading latest recording";
  } else if (!hasAnyRecording) {
    text = "No recordings found";
  }

  if (cameraQuery.isPending || !cameraQuery.data) {
    return null;
  }

  const eventDates = recordingsQuery.data
    ? Object.keys(recordingsQuery.data)
    : [];
  const continuousDates = continuousQuery.data
    ? Object.keys(continuousQuery.data)
    : [];
  const totalDays = new Set([...eventDates, ...continuousDates]).size;

  const cameraRecordingsPath = `/recordings/${camera_identifier}`;

  return (
    <Card
      variant="outlined"
      data-testid={`recording-card-latest-${camera_identifier}`}
      sx={[
        {
          // Vertically space items evenly to accommodate different aspect ratios
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
        },
        cameraQuery.data.failed && {
          border: `2px solid ${
            cameraQuery.data.retrying
              ? theme.palette.warning.main
              : theme.palette.error.main
          }`,
        },
      ]}
    >
      <CardContent>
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
              to={cameraRecordingsPath}
              sx={{
                color: "inherit",
                textDecoration: "none",
                "&:hover": { textDecoration: "underline" },
              }}
            >
              {cameraQuery.data.name}
            </Typography>
          ) : (
            <Typography variant="h6">{cameraQuery.data.name}</Typography>
          )}
          <Stack direction="row" spacing={0.75} alignItems="center">
            {hasContinuousRecording ? (
              <Tooltip title="24/7 continuous recordings available">
                <Chip
                  label="24/7"
                  size="small"
                  variant="outlined"
                  color="success"
                />
              </Tooltip>
            ) : null}
            <Tooltip title="Total recording days">
              <Chip
                label={`${totalDays} ${totalDays === 1 ? "Day" : "Days"}`}
                size="small"
                variant="outlined"
                color="info"
              />
            </Tooltip>
          </Stack>
        </Stack>
      </CardContent>
      <CardMedia>
        {hasEventRecording ? (
          <LazyLoad
            height={200}
            placeholder={
              <VideoPlayerPlaceholder
                aspectRatio={
                  cameraQuery.data.mainstream.width /
                  cameraQuery.data.mainstream.height
                }
              />
            }
          >
            {getVideoElement(cameraQuery.data, recording)}
          </LazyLoad>
        ) : hasContinuousRecording && latestContinuous ? (
          <Box
            component={Link}
            to={cameraRecordingsPath}
            aria-label={`Open recordings for ${cameraQuery.data.name}`}
            sx={{
              display: "block",
              position: "relative",
              width: "100%",
              height: 200,
              overflow: "hidden",
              backgroundColor: theme.palette.background.default,
              textDecoration: "none",
            }}
          >
            <Box
              component="img"
              src={latestContinuous.thumbnail_path}
              alt={`${cameraQuery.data.name} latest 24/7 continuous preview`}
              loading="lazy"
              sx={{
                width: "100%",
                height: "100%",
                objectFit: "cover",
                display: "block",
              }}
            />
            <Box
              sx={{
                position: "absolute",
                bottom: 8,
                left: 8,
                px: 1,
                py: 0.25,
                borderRadius: 1,
                backgroundColor: "rgba(0, 0, 0, 0.72)",
                color: "#fff",
              }}
            >
              <Typography variant="caption" sx={{ fontWeight: 600 }}>
                24/7 Continuous • {formatBytes(continuousSummary.totalSizeBytes)}
              </Typography>
            </Box>
          </Box>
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
            <FolderOff
              size={48}
              style={{
                color: theme.palette.text.secondary,
                opacity: 0.5,
              }}
            />
          </Box>
        )}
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
            <Box>
              <Typography variant="body2" sx={{ whiteSpace: "pre-line" }}>
                Latest recording:{"\n"}
                <span style={{ color: theme.palette.info.main }}>
                  {(() => {
                    const startDate = getDayjsFromDateTimeString(
                      recording.start_time,
                    );
                    return `${getDisplayDateStringFromDayjs(startDate)} - ${getTimeStringFromDayjs(startDate)}`;
                  })()}
                </span>
              </Typography>
              {hasContinuousRecording ? (
                <Typography
                  variant="caption"
                  color="text.secondary"
                  display="block"
                >
                  24/7: {formatBytes(continuousSummary.totalSizeBytes)}
                </Typography>
              ) : null}
            </Box>
          ) : hasContinuousRecording && latestContinuous ? (
            <Box>
              <Typography variant="body2" sx={{ whiteSpace: "pre-line" }}>
                Latest 24/7 recording:{"\n"}
                <span style={{ color: theme.palette.info.main }}>
                  {(() => {
                    const startDate = getDayjsFromDateTimeString(
                      latestContinuous.start_time,
                    );
                    return `${getDisplayDateStringFromDayjs(startDate)} - ${getTimeStringFromDayjs(startDate)}`;
                  })()}
                </span>
              </Typography>
              <Typography
                variant="caption"
                color="text.secondary"
                display="block"
              >
                {formatBytes(continuousSummary.totalSizeBytes)}
              </Typography>
            </Box>
          ) : (
            <Typography variant="body2">{text}</Typography>
          )}
          <Stack direction="row" spacing={1}>
            {canWrite ? (
              <Tooltip title="Open recordings folder in File Explorer">
                <span>
                  <IconButton
                    data-testid="open-file-explorer-button"
                    disabled={openNativeDirectory.isPending}
                    aria-label={`Open recordings folder for ${cameraQuery.data.name} in File Explorer`}
                    onClick={(e) => {
                      e.stopPropagation();
                      openNativeDirectory.mutate({ camera_identifier });
                    }}
                  >
                    <FolderOpen size={20} />
                  </IconButton>
                </span>
              </Tooltip>
            ) : null}
            <Tooltip title="View Recordings">
              <span>
                <IconButton
                  component={Link}
                  to={cameraRecordingsPath}
                  disabled={!hasAnyRecording}
                  aria-label={`View recordings for ${cameraQuery.data.name}`}
                >
                  <FolderDetails size={20} />
                </IconButton>
              </span>
            </Tooltip>
            <Tooltip title="Download Recording">
              <span>
                <IconButton
                  disabled={!hasEventRecording}
                  aria-label={`Download latest recording for ${cameraQuery.data.name}`}
                  onClick={() => {
                    if (recording) {
                      exportRecording(camera_identifier, recording.id);
                    }
                  }}
                >
                  <Download size={20} />
                </IconButton>
              </span>
            </Tooltip>
            {!user || user.role === "admin" || user.role === "write" ? (
              <>
                <Tooltip title="Delete Recordings">
                  <span>
                    <MutationIconButton
                      mutation={deleteRecording}
                      disabled={!hasAnyRecording}
                      color="error"
                      aria-label={`Delete recordings for ${cameraQuery.data.name}`}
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
                        identifier: camera_identifier,
                        failed,
                        include_continuous: true,
                      },
                      { onSuccess: () => setConfirmOpen(false) },
                    );
                  }}
                  isPending={deleteRecording.isPending}
                  title="Delete all recordings"
                  description={`Delete all event recordings and 24/7 continuous footage for ${cameraQuery.data?.name ?? camera_identifier}? This action cannot be undone.`}
                />
              </>
            ) : null}
          </Stack>
        </Stack>
      </CardActions>
    </Card>
  );
}
