import {
  Download,
  FaceActivated,
  Movement,
  TrashCan,
  WatsonHealth3DMprToggle,
} from "@carbon/icons-react";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import Chip from "@mui/material/Chip";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import LazyLoad from "react-lazyload";

import MutationIconButton from "components/buttons/MutationIconButton";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import LicensePlateRecognitionIcon from "components/icons/LicensePlateRecognition";
import { getVideoElement } from "components/player/utils";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import { useAuthContext } from "context/AuthContext";
import { useExportRecording } from "hooks/UseExportRecording";
import { useDeleteRecording } from "lib/api/recordings";
import {
  getDayjsFromDateTimeString,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import * as types from "lib/types";

interface RecordingCardInterface {
  camera: types.Camera | types.FailedCamera;
  recording: types.Recording;
}

export default function RecordingCard({
  camera,
  recording,
}: RecordingCardInterface) {
  const theme = useTheme();
  const { user } = useAuthContext();
  const deleteRecording = useDeleteRecording();
  const exportRecording = useExportRecording();
  const [confirmOpen, setConfirmOpen] = useState(false);

  return (
    <Card
      variant="outlined"
      sx={
        camera.failed
          ? {
              border: `2px solid ${
                camera.retrying
                  ? theme.palette.warning.main
                  : theme.palette.error.main
              }`,
            }
          : undefined
      }
    >
      <CardContent sx={{ pb: 1 }}>
        <Stack
          direction="row"
          spacing={1}
          alignItems="center"
          justifyContent="space-between"
        >
          <Stack direction="row" spacing={1} alignItems="center">
            {recording.trigger_type === "manual" ? (
              <Chip
                label="Separate Recording"
                size="small"
                sx={{
                  fontWeight: 700,
                  fontSize: "0.7rem",
                  backgroundColor: "#7c3aed",
                  color: "#ffffff",
                  height: 22,
                }}
              />
            ) : (
              <Chip
                label="Live Recording"
                size="small"
                variant="outlined"
                color="primary"
                sx={{
                  fontWeight: 600,
                  fontSize: "0.7rem",
                  height: 22,
                }}
              />
            )}
            {recording.trigger_type === "motion" ? (
              <Tooltip title="Motion Detection">
                <Movement size={18} />
              </Tooltip>
            ) : recording.trigger_type === "object" ? (
              <Tooltip title="Object Detection">
                <WatsonHealth3DMprToggle size={18} />
              </Tooltip>
            ) : recording.trigger_type === "face_recognition" ? (
              <Tooltip title="Face Recognition">
                <FaceActivated size={18} />
              </Tooltip>
            ) : recording.trigger_type === "license_plate_recognition" ? (
              <Tooltip title="License Plate Recognition">
                <LicensePlateRecognitionIcon />
              </Tooltip>
            ) : null}
          </Stack>
          <Stack direction="row" spacing={1} alignItems="center">
            {recording.end_time && (
              <Typography variant="caption" color="text.secondary">
                {Math.round(
                  (new Date(recording.end_time).getTime() -
                    new Date(recording.start_time).getTime()) /
                    1000,
                )}
                s
              </Typography>
            )}
            <Typography variant="body2" fontWeight={600}>
              {getTimeStringFromDayjs(
                getDayjsFromDateTimeString(recording.start_time),
              )}
            </Typography>
          </Stack>
        </Stack>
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
          {getVideoElement(camera, recording)}
        </LazyLoad>
      </CardMedia>
      <CardActions>
        <Stack direction="row" spacing={1} sx={{ ml: "auto" }}>
          <Tooltip title="Download Recording">
            <IconButton
              onClick={() => {
                exportRecording(camera.identifier, recording.id);
              }}
            >
              <Download size={20} />
            </IconButton>
          </Tooltip>
          {!user || user.role === "admin" || user.role === "write" ? (
            <Tooltip title="Delete Recording">
              <MutationIconButton
                mutation={deleteRecording}
                color="error"
                onClick={() => setConfirmOpen(true)}
              >
                <TrashCan size={20} />
              </MutationIconButton>
            </Tooltip>
          ) : null}
        </Stack>
        {!user || user.role === "admin" || user.role === "write" ? (
          <ConfirmDeleteDialog
            open={confirmOpen}
            onClose={() => setConfirmOpen(false)}
            onConfirm={() => {
              deleteRecording.mutate(
                {
                  identifier: camera.identifier,
                  recording_id: recording.id,
                  failed: camera.failed,
                },
                { onSuccess: () => setConfirmOpen(false) },
              );
            }}
            isPending={deleteRecording.isPending}
            title="Delete recording"
            description="Delete this recording? This action cannot be undone."
          />
        ) : null}
      </CardActions>
    </Card>
  );
}
