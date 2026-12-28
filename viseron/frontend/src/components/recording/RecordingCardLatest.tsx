import {
  CircleFill,
  Download,
  FolderDetails,
  FolderOff,
  FolderOpen,
  TrashCan,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardActions from "@mui/material/CardActions";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import { Link } from "react-router-dom";

import MutationIconButton from "components/buttons/MutationIconButton";
import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import { getLatestContinuousBlock } from "components/recording/utils";
import { useAuthContext } from "context/AuthContext";
import { useExportRecording } from "hooks/UseExportRecording";
import { useCamera } from "lib/api/camera";
import { useOpenNativeDirectory } from "lib/api/recording";
import {
  useContinuousRecordingsCamera,
  useDeleteRecording,
  useRecordings,
} from "lib/api/recordings";
import { objHasValues } from "lib/helpers";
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

  const matchingEventDates: string[] = [];
  let recording: types.Recording | undefined;
  if (objHasValues<types.RecordingsCamera>(recordingsQuery.data)) {
    Object.entries(recordingsQuery.data).forEach(([dateKey, dayMap]) => {
      const dayRecordings = Object.values(dayMap ?? {});
      if (dayRecordings.length > 0) {
        matchingEventDates.push(dateKey);
        dayRecordings.forEach((rec) => {
          if (!recording || rec.start_timestamp > recording.start_timestamp) {
            recording = rec;
          }
        });
      }
    });
  }

  const latestContinuous = getLatestContinuousBlock(continuousQuery.data);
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
  }

  if (cameraQuery.isPending || !cameraQuery.data) {
    return null;
  }

  const continuousDates = continuousQuery.data
    ? Object.keys(continuousQuery.data).filter(
        (dateKey) => (continuousQuery.data?.[dateKey]?.length ?? 0) > 0,
      )
    : [];
  const totalDays = new Set([...matchingEventDates, ...continuousDates]).size;

  const cameraRecordingsPath = `/recordings/${camera_identifier}`;
  const previewSrc =
    (recording?.thumbnail_ready === false ? "" : recording?.thumbnail_path) ||
    latestContinuous?.thumbnail_path ||
    "";

  const statusColor = cameraQuery.data.failed
    ? cameraQuery.data.retrying
      ? theme.palette.warning.main
      : theme.palette.error.main
    : null;

  return (
    <Card
      variant="outlined"
      data-testid={`recording-card-latest-${camera_identifier}`}
      sx={[
        {
          // Match TNS compact dark camera card layout across all pages
          height: "100%",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          position: "relative",
        },
        statusColor
          ? {
              border: `2px solid ${statusColor}`,
            }
          : null,
      ]}
    >
      {cameraQuery.data.failed ? (
        <Box
          sx={{
            position: "absolute",
            zIndex: 3,
            right: "0px",
            top: "0px",
            margin: "5px",
            fontSize: "0.7rem",
            pointerEvents: "none",
            userSelect: "none",
          }}
        >
          <Box
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "flex-end",
            }}
          >
            <Typography
              variant="uppercase"
              sx={{
                textShadow: "rgba(0, 0, 0, 0.88) 0px 0px 4px",
                color: "white",
              }}
            >
              {cameraQuery.data.name}
            </Typography>
            <CircleFill
              size={12}
              style={{
                color: statusColor ?? theme.palette.error.main,
                marginLeft: "4px",
              }}
            />
          </Box>
        </Box>
      ) : (
        <CameraNameOverlay camera_identifier={camera_identifier} />
      )}
      <Box sx={{ position: "relative" }}>
        <Stack
          direction="row"
          spacing={0.5}
          alignItems="center"
          sx={{
            position: "absolute",
            top: 8,
            left: 8,
            zIndex: 3,
            pointerEvents: "none",
          }}
        >
          {hasContinuousRecording ? (
            <Tooltip title="24/7 continuous recordings available">
              <Chip
                label="24/7"
                size="small"
                color="success"
                sx={{
                  height: 22,
                  fontSize: "0.7rem",
                  fontWeight: 600,
                }}
              />
            </Tooltip>
          ) : null}
          <Tooltip title="Total recording days">
            <Chip
              label={`${totalDays} ${totalDays === 1 ? "Day" : "Days"}`}
              size="small"
              variant="outlined"
              color="info"
              sx={{
                height: 22,
                fontSize: "0.7rem",
                fontWeight: 600,
                bgcolor: "rgba(18, 22, 30, 0.78)",
              }}
            />
          </Tooltip>
        </Stack>
        <CardActionArea
          component={Link}
          to={cameraRecordingsPath}
          aria-label={`Open recordings for ${cameraQuery.data.name}`}
        >
          <CardMedia>
            {hasAnyRecording && previewSrc ? (
              <Box
                sx={{
                  position: "relative",
                  width: "100%",
                  aspectRatio: "16 / 9",
                  overflow: "hidden",
                  backgroundColor: theme.palette.background.default,
                }}
              >
                <Box
                  component="img"
                  src={previewSrc}
                  alt={`${cameraQuery.data.name} latest recording preview`}
                  loading="lazy"
                  sx={{
                    width: "100%",
                    height: "100%",
                    objectFit: "cover",
                    display: "block",
                  }}
                />
              </Box>
            ) : (
              <Box
                sx={{
                  width: "100%",
                  aspectRatio: "16 / 9",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  backgroundColor: theme.palette.background.default,
                }}
              >
                <FolderOff
                  size={44}
                  style={{
                    color: theme.palette.text.secondary,
                    opacity: 0.5,
                  }}
                />
              </Box>
            )}
          </CardMedia>
        </CardActionArea>
      </Box>
      <CardActions sx={{ px: 1, py: 0.75 }}>
        <Stack
          direction="row"
          alignItems="center"
          justifyContent="space-between"
          spacing={1}
          sx={{ width: "100%", minWidth: 0 }}
        >
          {hasEventRecording && recording ? (
            <Box sx={{ minWidth: 0 }}>
              <Typography
                variant="caption"
                sx={{
                  display: "block",
                  whiteSpace: "pre-line",
                  lineHeight: 1.3,
                  color: "text.secondary",
                }}
              >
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
            </Box>
          ) : hasContinuousRecording && latestContinuous ? (
            <Box sx={{ minWidth: 0 }}>
              <Typography
                variant="caption"
                sx={{
                  display: "block",
                  whiteSpace: "pre-line",
                  lineHeight: 1.3,
                  color: "text.secondary",
                }}
              >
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
            </Box>
          ) : (
            <Typography variant="caption" color="text.secondary">
              {text}
            </Typography>
          )}
          <Stack direction="row" spacing={0.25} sx={{ flexShrink: 0 }}>
            {canWrite ? (
              <Tooltip title="Open recordings folder in File Explorer">
                <span>
                  <IconButton
                    size="small"
                    sx={{ p: 0.5 }}
                    data-testid="open-file-explorer-button"
                    disabled={openNativeDirectory.isPending}
                    aria-label={`Open recordings folder for ${cameraQuery.data.name} in File Explorer`}
                    onClick={(e) => {
                      e.stopPropagation();
                      openNativeDirectory.mutate({ camera_identifier });
                    }}
                  >
                    <FolderOpen size={18} />
                  </IconButton>
                </span>
              </Tooltip>
            ) : null}
            <Tooltip title="View Recordings">
              <span>
                <IconButton
                  size="small"
                  sx={{ p: 0.5 }}
                  component={Link}
                  to={cameraRecordingsPath}
                  disabled={!hasAnyRecording}
                  aria-label={`View recordings for ${cameraQuery.data.name}`}
                >
                  <FolderDetails size={18} />
                </IconButton>
              </span>
            </Tooltip>
            <Tooltip title="Download Recording">
              <span>
                <IconButton
                  size="small"
                  sx={{ p: 0.5 }}
                  disabled={!hasEventRecording}
                  aria-label={`Download latest recording for ${cameraQuery.data.name}`}
                  onClick={() => {
                    if (recording) {
                      exportRecording(camera_identifier, recording.id);
                    }
                  }}
                >
                  <Download size={18} />
                </IconButton>
              </span>
            </Tooltip>
            {!user || user.role === "admin" || user.role === "write" ? (
              <>
                <Tooltip title="Delete Recordings">
                  <span>
                    <MutationIconButton
                      size="small"
                      sx={{ p: 0.5 }}
                      mutation={deleteRecording}
                      disabled={!hasAnyRecording}
                      color="error"
                      aria-label={`Delete recordings for ${cameraQuery.data.name}`}
                      onClick={() => setConfirmOpen(true)}
                    >
                      <TrashCan size={18} />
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
