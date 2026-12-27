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
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useState } from "react";
import LazyLoad from "react-lazyload";

import MutationIconButton from "components/buttons/MutationIconButton";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import LicensePlateRecognitionIcon from "components/icons/LicensePlateRecognition";
import { getVideoElement } from "components/player/utils";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import { LockButton, useRecordingLock } from "components/recording/LockButton";
import { useExportRecording } from "hooks/UseExportRecording";
import { usePermissions } from "hooks/usePermissions";
import { useDeleteRecording } from "lib/api/recordings";
import {
  getDayjs,
  getDayjsFromDateTimeString,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import { PERMISSIONS } from "lib/permissions";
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
  const { isAdmin, can } = usePermissions();
  const canExport = can(PERMISSIONS.playbackExport);
  const deleteRecording = useDeleteRecording();
  const exportRecording = useExportRecording();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [downloadAnchor, setDownloadAnchor] = useState<HTMLElement | null>(
    null,
  );
  const isRunning = !recording.end_timestamp;
  const lockEnd = recording.end_timestamp || getDayjs().unix();
  const lock = useRecordingLock(
    camera.identifier,
    recording.start_timestamp,
    lockEnd,
  );
  const canDelete = isAdmin && !lock;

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
      <CardContent>
        <Stack
          direction="row"
          spacing={1}
          alignItems="center"
          justifyContent="space-between"
        >
          {recording.trigger_type === "motion" ? (
            <Tooltip title="Motion Detection">
              <Movement size={20} />
            </Tooltip>
          ) : recording.trigger_type === "object" ? (
            <Tooltip title="Object Detection">
              <WatsonHealth3DMprToggle size={20} />
            </Tooltip>
          ) : recording.trigger_type === "face_recognition" ? (
            <Tooltip title="Face Recognition">
              <FaceActivated size={20} />
            </Tooltip>
          ) : recording.trigger_type === "license_plate_recognition" ? (
            <Tooltip title="License Plate Recognition">
              <LicensePlateRecognitionIcon />
            </Tooltip>
          ) : null}
          <Typography sx={{ ml: "auto !important" }}>
            {getTimeStringFromDayjs(
              getDayjsFromDateTimeString(recording.start_time),
            )}
          </Typography>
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
          {canExport ? (
            <Tooltip title="Download Recording">
              <IconButton
                aria-label="Download Recording"
                aria-haspopup="menu"
                onClick={(event) => setDownloadAnchor(event.currentTarget)}
              >
                <Download size={20} />
              </IconButton>
            </Tooltip>
          ) : null}
          {isRunning && !lock ? null : (
            <LockButton
              camera={camera}
              start={recording.start_timestamp}
              end={lockEnd}
              lock={lock}
            />
          )}
          {canDelete ? (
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
        <Menu
          anchorEl={downloadAnchor}
          open={downloadAnchor !== null}
          onClose={() => setDownloadAnchor(null)}
        >
          {[
            { label: "Download", proof: false },
            { label: "Download with proof", proof: true },
          ].map(({ label, proof }) => (
            <MenuItem
              key={label}
              onClick={() => {
                setDownloadAnchor(null);
                exportRecording(camera.identifier, recording.id, proof);
              }}
            >
              {label}
            </MenuItem>
          ))}
        </Menu>
        {canDelete ? (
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
