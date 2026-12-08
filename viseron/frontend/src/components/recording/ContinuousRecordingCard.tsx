import { Close, Download, Play, Time, TrashCan } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { Suspense, lazy, useState } from "react";
import { Link } from "react-router-dom";

import MutationIconButton from "components/buttons/MutationIconButton";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import {
  formatBlockTimeRange,
  formatDuration,
} from "components/recording/utils";
import { useAuthContext } from "context/AuthContext";
import { useDeleteContinuousRecording } from "lib/api/recordings";
import { formatBytes } from "lib/helpers";
import * as types from "lib/types";

const HlsVodPlayer = lazy(
  () => import("components/player/hlsplayer/HlsVodPlayer"),
);

const RECORDING_FORMAT_LABELS: Record<
  NonNullable<types.ContinuousRecordingBlock["recording_format"]>,
  string
> = {
  h265_plus: "H.265+",
  h265: "H.265",
  mp4: "MP4 (H.264)",
  copy: "Original",
};

interface ContinuousRecordingCardProps {
  camera: types.Camera | types.FailedCamera;
  block: types.ContinuousRecordingBlock;
}

export default function ContinuousRecordingCard({
  camera,
  block,
}: ContinuousRecordingCardProps) {
  const theme = useTheme();
  const { user } = useAuthContext();
  const deleteContinuous = useDeleteContinuousRecording();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [playerOpen, setPlayerOpen] = useState(false);

  const canDelete = !user || user.role === "admin" || user.role === "write";
  const timeRange = formatBlockTimeRange(block);
  const durationLabel = formatDuration(block.duration_seconds);
  const sizeLabel = formatBytes(block.size_bytes);
  const formatLabel = block.recording_format
    ? RECORDING_FORMAT_LABELS[block.recording_format]
    : null;
  const hasDirectMp4 = Boolean(block.consolidated && block.video_url);
  const timelineHref = `/events?tab=timeline&date=${encodeURIComponent(block.date)}&camera=${encodeURIComponent(camera.identifier)}`;

  return (
    <Card
      variant="outlined"
      data-testid={`continuous-block-card-${block.id}`}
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
          spacing={1}
          alignItems="center"
          justifyContent="space-between"
        >
          <Chip
            label="24/7"
            size="small"
            color="success"
            variant="outlined"
          />
          <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
            {timeRange}
          </Typography>
        </Stack>
      </CardContent>

      <CardMedia>
        <Box
          onClick={() => setPlayerOpen(true)}
          role="button"
          tabIndex={0}
          aria-label={`Play continuous recording ${timeRange}`}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              setPlayerOpen(true);
            }
          }}
          sx={{
            position: "relative",
            width: "100%",
            aspectRatio: `${camera.mainstream.width} / ${camera.mainstream.height}`,
            maxHeight: 200,
            overflow: "hidden",
            backgroundColor: theme.palette.background.default,
            cursor: "pointer",
            "&:hover .continuous-play-overlay": {
              backgroundColor: "rgba(0, 0, 0, 0.45)",
            },
          }}
        >
          <Box
            component="img"
            src={block.thumbnail_path}
            alt={`${camera.name} continuous recording ${timeRange}`}
            loading="lazy"
            sx={{
              width: "100%",
              height: "100%",
              objectFit: "cover",
              display: "block",
            }}
          />
          <Box
            className="continuous-play-overlay"
            sx={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              backgroundColor: "rgba(0, 0, 0, 0.25)",
              transition: "background-color 150ms ease",
            }}
          >
            <Box
              sx={{
                width: 48,
                height: 48,
                borderRadius: "50%",
                backgroundColor: "rgba(0, 0, 0, 0.65)",
                color: "#fff",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <Play size={24} />
            </Box>
          </Box>
        </Box>
      </CardMedia>

      <CardContent sx={{ py: 1 }}>
        <Stack
          direction="row"
          spacing={1}
          flexWrap="wrap"
          useFlexGap
          alignItems="center"
        >
          <Chip label={durationLabel} size="small" variant="outlined" />
          <Chip
            label={`${block.segment_count} ${block.segment_count === 1 ? "segment" : "segments"}`}
            size="small"
            variant="outlined"
          />
          <Chip
            label={sizeLabel}
            size="small"
            variant="outlined"
            color="info"
          />
          {formatLabel ? (
            <Chip
              label={formatLabel}
              size="small"
              variant="outlined"
              color="primary"
              data-testid={`continuous-format-chip-${block.id}`}
            />
          ) : null}
          {block.consolidated === true ? (
            <Chip
              label="1h MP4"
              size="small"
              variant="outlined"
              color="success"
              data-testid={`continuous-consolidated-chip-${block.id}`}
            />
          ) : block.consolidated === false ? (
            <Chip
              label="Live Hour"
              size="small"
              variant="outlined"
              color="warning"
              data-testid={`continuous-live-chip-${block.id}`}
            />
          ) : null}
        </Stack>
      </CardContent>

      <CardActions sx={{ pt: 0, px: 1.5, pb: 1.5 }}>
        <Stack
          direction="row"
          spacing={1}
          alignItems="center"
          justifyContent="space-between"
          sx={{ width: "100%" }}
        >
          <Stack direction="row" spacing={1}>
            <Button
              size="small"
              variant="contained"
              startIcon={<Play size={16} />}
              data-testid={`play-continuous-${block.id}`}
              onClick={() => setPlayerOpen(true)}
            >
              Play
            </Button>
            <Tooltip title="Open in Timeline">
              <Button
                size="small"
                variant="outlined"
                component={Link}
                to={timelineHref}
                startIcon={<Time size={16} />}
                data-testid={`timeline-continuous-${block.id}`}
              >
                Timeline
              </Button>
            </Tooltip>
          </Stack>

          {canDelete ? (
            <>
              <Tooltip title="Delete Continuous Block">
                <span>
                  <MutationIconButton
                    mutation={deleteContinuous}
                    color="error"
                    data-testid={`delete-continuous-${block.id}`}
                    aria-label={`Delete continuous recording ${timeRange}`}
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
                  deleteContinuous.mutate(
                    {
                      camera_identifier: camera.identifier,
                      date: block.date,
                      start_timestamp: block.start_timestamp,
                      end_timestamp: block.end_timestamp,
                      failed: camera.failed,
                    },
                    { onSuccess: () => setConfirmOpen(false) },
                  );
                }}
                isPending={deleteContinuous.isPending}
                title="Delete continuous recording"
                description={`Delete the 24/7 continuous recording block (${timeRange}, ${sizeLabel}) for ${camera.name}? This action cannot be undone.`}
              />
            </>
          ) : null}
        </Stack>
      </CardActions>

      <Dialog
        open={playerOpen}
        onClose={() => setPlayerOpen(false)}
        maxWidth="md"
        fullWidth
        data-testid={`continuous-player-dialog-${block.id}`}
      >
        <DialogTitle
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 1,
            flexWrap: "wrap",
            pr: 1,
          }}
        >
          <Stack
            direction="row"
            spacing={1}
            alignItems="center"
            flexWrap="wrap"
            useFlexGap
          >
            <Chip label="24/7" size="small" color="success" variant="outlined" />
            {formatLabel ? (
              <Chip
                label={formatLabel}
                size="small"
                color="primary"
                variant="outlined"
              />
            ) : null}
            {block.consolidated === true ? (
              <Chip
                label="1h MP4"
                size="small"
                color="success"
                variant="outlined"
              />
            ) : null}
            <Typography variant="h6" component="span">
              {camera.name} — {block.date} ({timeRange})
            </Typography>
          </Stack>
          <Stack direction="row" spacing={1} alignItems="center">
            {hasDirectMp4 && block.video_url ? (
              <Button
                component="a"
                href={block.video_url}
                download
                size="small"
                variant="outlined"
                startIcon={<Download size={16} />}
                data-testid="continuous-download-mp4-button"
              >
                Download MP4
              </Button>
            ) : null}
            <IconButton
              aria-label="Close player"
              onClick={() => setPlayerOpen(false)}
            >
              <Close size={20} />
            </IconButton>
          </Stack>
        </DialogTitle>
        <DialogContent sx={{ p: 0 }}>
          {playerOpen ? (
            hasDirectMp4 && block.video_url ? (
              <video
                data-testid="continuous-mp4-video"
                src={block.video_url}
                poster={block.thumbnail_path}
                controls
                autoPlay
                playsInline
                style={{
                  width: "100%",
                  maxHeight: "75vh",
                  backgroundColor: "#000",
                  display: "block",
                }}
              />
            ) : (
              <Suspense
                fallback={
                  <VideoPlayerPlaceholder
                    aspectRatio={
                      camera.mainstream.width / camera.mainstream.height
                    }
                  />
                }
              >
                <HlsVodPlayer
                  key={block.id}
                  camera={camera}
                  recording={block}
                  poster={block.thumbnail_path}
                  autoPlay
                />
              </Suspense>
            )
          ) : null}
        </DialogContent>
      </Dialog>
    </Card>
  );
}
