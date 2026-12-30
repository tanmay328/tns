import {
  ChevronDown,
  Close,
  Download,
  Play,
  Time,
  TrashCan,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import Dialog from "@mui/material/Dialog";
import DialogContent from "@mui/material/DialogContent";
import DialogTitle from "@mui/material/DialogTitle";
import Divider from "@mui/material/Divider";
import IconButton from "@mui/material/IconButton";
import LinearProgress from "@mui/material/LinearProgress";
import ListItemText from "@mui/material/ListItemText";
import Menu from "@mui/material/Menu";
import MenuItem from "@mui/material/MenuItem";
import Stack from "@mui/material/Stack";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { MouseEvent, Suspense, lazy, useState } from "react";
import { Link } from "react-router-dom";

import MutationIconButton from "components/buttons/MutationIconButton";
import ConfirmDeleteDialog from "components/dialog/ConfirmDeleteDialog";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import { IncludeProof } from "components/recording/IncludeProof";
import { LockButton, useRecordingLock } from "components/recording/LockButton";
import {
  EMPTY_TNS_VIDEO_CHOICE,
  TnsVideoOptions,
  tnsVideoProblem,
} from "components/recording/TnsVideoOptions";
import {
  formatBlockTimeRange,
  formatDuration,
} from "components/recording/utils";
import { useToast } from "hooks/UseToast";
import { usePermissions } from "hooks/usePermissions";
import { usePlayerAvailable } from "lib/api/proof";
import {
  type DownloadProgress,
  downloadContinuousRecording,
  exportTnsVideo,
  useDeleteContinuousRecording,
} from "lib/api/recordings";
import { formatBytes } from "lib/helpers";
import { PERMISSIONS } from "lib/permissions";
import * as types from "lib/types";

const HlsVodPlayer = lazy(
  () => import("components/player/hlsplayer/HlsVodPlayer"),
);

const RECORDING_FORMAT_LABELS: Record<types.RecordingFormatId, string> = {
  h265_plus: "H.265+",
  h265: "H.265",
  mp4: "MP4 (H.264)",
  copy: "Original",
};

const DOWNLOAD_FORMAT_OPTIONS: Array<{
  id: types.RecordingFormatId;
  label: string;
  description: string;
}> = [
  {
    id: "copy",
    label: "Stream Copy (Original)",
    description: "Download as recorded with no re-encoding",
  },
  {
    id: "mp4",
    label: "H.264",
    description: "Maximum browser & media player compatibility",
  },
  {
    id: "h265",
    label: "H.265 (HEVC)",
    description: "Smaller file size with HEVC compression",
  },
  {
    id: "h265_plus",
    label: "H.265+ (High Compression)",
    description: "Long-GOP HEVC for minimum file size",
  },
];

const DOWNLOAD_CONTAINER_OPTIONS: Array<{
  id: types.DownloadContainerId;
  label: string;
  supportsHevc: boolean;
}> = [
  { id: "mp4", label: "MP4", supportsHevc: true },
  { id: "mkv", label: "MKV", supportsHevc: true },
  { id: "ts", label: "TS", supportsHevc: true },
  { id: "avi", label: "AVI", supportsHevc: false },
  { id: "tnsv", label: "TNS", supportsHevc: true },
];

const HEVC_FORMATS: ReadonlySet<types.RecordingFormatId> = new Set([
  "h265",
  "h265_plus",
]);

const PHASE_LABELS: Record<DownloadProgress["phase"], string> = {
  converting: "Preparing",
  downloading: "Downloading",
};

const describeProgress = ({ phase, percent }: DownloadProgress) =>
  `${PHASE_LABELS[phase]}${percent === null ? "..." : ` ${percent}%`}`;

function DownloadStatus({
  text,
  percent,
}: {
  text: string;
  percent: number | null;
}) {
  return (
    <Box>
      {text}
      {percent === null ? "..." : ` – ${percent}%`}
      <LinearProgress
        color="inherit"
        variant={percent === null ? "indeterminate" : "determinate"}
        value={percent ?? undefined}
        sx={{ mt: 1, borderRadius: 1 }}
      />
    </Box>
  );
}

interface ContinuousRecordingCardProps {
  camera: types.Camera | types.FailedCamera;
  block: types.ContinuousRecordingBlock;
}

export default function ContinuousRecordingCard({
  camera,
  block,
}: ContinuousRecordingCardProps) {
  const theme = useTheme();
  const toast = useToast();
  const { isAdmin, can } = usePermissions();
  const canExport = can(PERMISSIONS.playbackExport);
  const deleteContinuous = useDeleteContinuousRecording();
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [playerOpen, setPlayerOpen] = useState(false);
  const [downloadMenuAnchor, setDownloadMenuAnchor] =
    useState<HTMLElement | null>(null);
  const [downloadingFormat, setDownloadingFormat] =
    useState<types.RecordingFormatId | null>(null);
  const [downloadProgress, setDownloadProgress] =
    useState<DownloadProgress | null>(null);
  const [includeProof, setIncludeProof] = useState(false);
  const [tnsVideo, setTnsVideo] = useState(EMPTY_TNS_VIDEO_CHOICE);
  const playerAvailable = usePlayerAvailable().data ?? false;
  const [downloadContainer, setDownloadContainer] =
    useState<types.DownloadContainerId>("mp4");
  const containerOption =
    DOWNLOAD_CONTAINER_OPTIONS.find((item) => item.id === downloadContainer) ??
    DOWNLOAD_CONTAINER_OPTIONS[0];
  const isTnsVideo = downloadContainer === "tnsv";
  const tnsProblem = isTnsVideo ? tnsVideoProblem(tnsVideo) : null;

  // The times of a block are rounded outwards, and its neighbours must stay free
  const lockStart = block.start_timestamp + 1;
  const lockEnd = Math.max(block.end_timestamp - 1, lockStart + 1);
  const lock = useRecordingLock(camera.identifier, lockStart, lockEnd);
  const canDelete = isAdmin && !lock;
  const timeRange = formatBlockTimeRange(block);
  const durationLabel = formatDuration(block.duration_seconds);
  const sizeLabel = formatBytes(block.size_bytes);
  const formatLabel = block.recording_format
    ? RECORDING_FORMAT_LABELS[block.recording_format]
    : null;
  const isRecordingInProgress =
    block.in_progress ?? block.consolidated === false;
  const timelineHref = `/events?tab=timeline&date=${encodeURIComponent(block.date)}&camera=${encodeURIComponent(camera.identifier)}`;

  const handleOpenPlayer = () => {
    if (!isRecordingInProgress) {
      setPlayerOpen(true);
    }
  };

  const handleOpenDownloadMenu = (event: MouseEvent<HTMLButtonElement>) => {
    setDownloadMenuAnchor(event.currentTarget);
  };

  const handleCloseDownloadMenu = () => {
    setDownloadMenuAnchor(null);
  };

  const handleDownloadFormat = async (format: types.RecordingFormatId) => {
    setDownloadMenuAnchor(null);
    if (downloadingFormat !== null) {
      return;
    }

    const option = DOWNLOAD_FORMAT_OPTIONS.find((item) => item.id === format);
    const label = `${option?.label ?? format} ${containerOption.label}`;
    const isInstant =
      downloadContainer === "mp4" &&
      block.consolidated === true &&
      (format === "copy" || format === block.recording_format);
    const describe = ({ phase, percent }: DownloadProgress) => (
      <DownloadStatus
        text={`${camera.name}: ${PHASE_LABELS[phase]} ${label}`}
        percent={percent}
      />
    );
    const toastId = toast.info(
      describe({
        phase: isInstant ? "downloading" : "converting",
        percent: null,
      }),
      { autoClose: false },
    );
    const show = (progress: DownloadProgress) => {
      setDownloadProgress(progress);
      toast.update(toastId, { render: describe(progress) });
    };

    setDownloadingFormat(format);
    const choice = tnsVideo;
    if (isTnsVideo) {
      // The password is not kept once it is used
      setTnsVideo({
        ...EMPTY_TNS_VIDEO_CHOICE,
        includePlayer: choice.includePlayer,
      });
    }
    try {
      if (isTnsVideo) {
        await exportTnsVideo({
          camera_identifier: camera.identifier,
          start_timestamp: block.start_timestamp,
          end_timestamp: block.end_timestamp,
          format,
          password: choice.password || undefined,
          include_player: playerAvailable && choice.includePlayer,
          date: block.date,
          failed: camera.failed,
          onProgress: show,
        });
      } else {
        await downloadContinuousRecording({
          camera_identifier: camera.identifier,
          start_timestamp: block.start_timestamp,
          end_timestamp: block.end_timestamp,
          format,
          container: downloadContainer,
          date: block.date,
          failed: camera.failed,
          proof: includeProof,
          onProgress: show,
        });
      }
      toast.update(toastId, {
        type: "success",
        render: `${camera.name}: ${label} download complete`,
        autoClose: 4000,
      });
    } catch (error) {
      const message = error instanceof Error ? error.message : String(error);
      toast.update(toastId, {
        type: "error",
        render: `${camera.name}: Download failed (${message})`,
        autoClose: 5000,
      });
    } finally {
      setDownloadingFormat(null);
      setDownloadProgress(null);
    }
  };

  return (
    <Card
      variant="outlined"
      data-testid={`continuous-block-card-${block.id}`}
      sx={[
        {
          height: "100%",
          display: "flex",
          flexDirection: "column",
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
          <Chip label="24/7" size="small" color="success" variant="outlined" />
          <Typography variant="subtitle1" sx={{ fontWeight: 600 }}>
            {timeRange}
          </Typography>
        </Stack>
      </CardContent>

      <CardMedia>
        <Box
          onClick={isRecordingInProgress ? undefined : handleOpenPlayer}
          role={isRecordingInProgress ? undefined : "button"}
          tabIndex={isRecordingInProgress ? undefined : 0}
          aria-label={
            isRecordingInProgress
              ? `Continuous recording ${timeRange} is currently in progress`
              : `Play continuous recording ${timeRange}`
          }
          onKeyDown={
            isRecordingInProgress
              ? undefined
              : (e) => {
                  if (e.key === "Enter" || e.key === " ") {
                    e.preventDefault();
                    handleOpenPlayer();
                  }
                }
          }
          sx={{
            position: "relative",
            width: "100%",
            aspectRatio: `${camera.mainstream.width} / ${camera.mainstream.height}`,
            maxHeight: 200,
            overflow: "hidden",
            backgroundColor: theme.palette.background.default,
            cursor: isRecordingInProgress ? "default" : "pointer",
            ...(!isRecordingInProgress && {
              "&:hover .continuous-play-overlay": {
                backgroundColor: "rgba(0, 0, 0, 0.45)",
              },
            }),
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
          {isRecordingInProgress ? (
            <Box
              data-testid={`recording-in-progress-badge-${block.id}`}
              sx={{
                position: "absolute",
                inset: 0,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                backgroundColor: "rgba(0, 0, 0, 0.35)",
              }}
            >
              <Stack
                direction="row"
                spacing={1}
                alignItems="center"
                sx={{
                  px: 1.5,
                  py: 0.75,
                  borderRadius: 999,
                  backgroundColor: "rgba(0, 0, 0, 0.78)",
                  border: `1px solid ${theme.palette.warning.main}`,
                  color: "#fff",
                }}
              >
                <Box
                  sx={{
                    width: 8,
                    height: 8,
                    borderRadius: "50%",
                    backgroundColor: theme.palette.error.main,
                  }}
                />
                <Typography variant="caption" sx={{ fontWeight: 600 }}>
                  Recording in progress
                </Typography>
              </Stack>
            </Box>
          ) : (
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
          )}
        </Box>
      </CardMedia>

      <CardContent sx={{ py: 1, flexGrow: 1 }}>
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
          ) : isRecordingInProgress ? (
            <Chip
              label="Live Hour"
              size="small"
              variant="outlined"
              color="warning"
              data-testid={`continuous-live-chip-${block.id}`}
            />
          ) : null}
          {block.has_sub_stream ? (
            <Tooltip title="The network was too slow for full quality, so a part of this hour has less detail.">
              <Chip label="Sub stream" size="small" variant="outlined" />
            </Tooltip>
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
            <Tooltip
              title={
                isRecordingInProgress
                  ? "Recording is currently in progress. Wait for this hour to complete or open Timeline."
                  : ""
              }
            >
              <span>
                <Button
                  size="small"
                  variant="contained"
                  disabled={isRecordingInProgress}
                  startIcon={<Play size={16} />}
                  data-testid={`play-continuous-${block.id}`}
                  onClick={handleOpenPlayer}
                >
                  Play
                </Button>
              </span>
            </Tooltip>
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

          <Stack direction="row">
            <LockButton
              camera={camera}
              start={lockStart}
              end={lockEnd}
              lock={lock}
            />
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
        </Stack>
      </CardActions>

      <Dialog
        open={playerOpen && !isRecordingInProgress}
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
            <Chip
              label="24/7"
              size="small"
              color="success"
              variant="outlined"
            />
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
            <Button
              size="small"
              variant="outlined"
              sx={canExport ? undefined : { display: "none" }}
              disabled={downloadingFormat !== null || !canExport}
              startIcon={
                downloadingFormat !== null ? (
                  <CircularProgress size={14} color="inherit" />
                ) : (
                  <Download size={16} />
                )
              }
              endIcon={<ChevronDown size={16} />}
              onClick={handleOpenDownloadMenu}
              aria-haspopup="menu"
              aria-expanded={Boolean(downloadMenuAnchor)}
              data-testid="continuous-download-menu-button"
            >
              {downloadingFormat === null
                ? "Download"
                : downloadProgress === null
                  ? "Preparing..."
                  : describeProgress(downloadProgress)}
            </Button>
            <Menu
              anchorEl={downloadMenuAnchor}
              open={Boolean(downloadMenuAnchor)}
              onClose={handleCloseDownloadMenu}
              data-testid="continuous-download-format-menu"
            >
              <Box sx={{ px: 2, pt: 0.5, pb: 1 }}>
                <Typography
                  variant="caption"
                  color="text.secondary"
                  component="div"
                  sx={{ mb: 0.5 }}
                >
                  File type
                </Typography>
                <ToggleButtonGroup
                  size="small"
                  exclusive
                  fullWidth
                  value={downloadContainer}
                  onChange={(
                    _event,
                    value: types.DownloadContainerId | null,
                  ) => {
                    if (value) {
                      setDownloadContainer(value);
                    }
                  }}
                  aria-label="Download file type"
                  data-testid="download-container-toggle"
                >
                  {DOWNLOAD_CONTAINER_OPTIONS.map((item) => (
                    <ToggleButton
                      key={item.id}
                      value={item.id}
                      data-testid={`download-container-option-${item.id}`}
                    >
                      {item.label}
                    </ToggleButton>
                  ))}
                </ToggleButtonGroup>
                {isTnsVideo ? (
                  <TnsVideoOptions
                    value={tnsVideo}
                    onChange={setTnsVideo}
                    playerAvailable={playerAvailable}
                  />
                ) : (
                  <IncludeProof
                    checked={includeProof}
                    onChange={setIncludeProof}
                  />
                )}
              </Box>
              <Divider />
              {DOWNLOAD_FORMAT_OPTIONS.map((option) => {
                const isRecordedFormat = block.recording_format === option.id;
                const showInstant = downloadContainer === "mp4";
                const unsupported =
                  !containerOption.supportsHevc && HEVC_FORMATS.has(option.id);
                const secondaryText = unsupported
                  ? `${containerOption.label} does not support HEVC`
                  : (tnsProblem ??
                    (option.id === "copy" &&
                    formatLabel &&
                    block.recording_format !== "copy"
                      ? `Original (${formatLabel})${showInstant ? " — instant" : ""}, no re-encoding`
                      : isRecordedFormat && showInstant
                        ? `${option.description} — instant`
                        : option.description));
                return (
                  <MenuItem
                    key={option.id}
                    disabled={unsupported || tnsProblem !== null}
                    onClick={() => {
                      handleDownloadFormat(option.id);
                    }}
                    data-testid={`download-format-option-${option.id}`}
                  >
                    <ListItemText
                      primary={
                        <Stack
                          direction="row"
                          spacing={1}
                          alignItems="center"
                          justifyContent="space-between"
                        >
                          <span>{option.label}</span>
                          {isRecordedFormat ? (
                            <Chip
                              label="Recorded"
                              size="small"
                              color="primary"
                              variant="outlined"
                            />
                          ) : null}
                        </Stack>
                      }
                      secondary={secondaryText}
                    />
                  </MenuItem>
                );
              })}
            </Menu>
            <IconButton
              aria-label="Close player"
              onClick={() => setPlayerOpen(false)}
            >
              <Close size={20} />
            </IconButton>
          </Stack>
        </DialogTitle>
        <DialogContent sx={{ p: 0 }}>
          {playerOpen && !isRecordingInProgress ? (
            <Box
              sx={{
                width: "100%",
                maxHeight: "75vh",
                aspectRatio: `${camera.mainstream.width} / ${camera.mainstream.height}`,
              }}
            >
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
            </Box>
          ) : null}
        </DialogContent>
      </Dialog>
    </Card>
  );
}
