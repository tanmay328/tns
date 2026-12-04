import {
  Folder,
  Launch,
  RecordingFilled,
  Settings,
  VideoOff,
} from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Chip from "@mui/material/Chip";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { Link } from "react-router-dom";

import { PlaybackSummary, RecordingModeId } from "lib/api/recording";

type ChipColor =
  "default" | "primary" | "secondary" | "success" | "info" | "warning";

const MODE_CHIP_COLOR: Record<RecordingModeId, ChipColor> = {
  off: "default",
  motion_only: "info",
  continuous_only: "primary",
  continuous_motion: "primary",
  ai_yolo: "secondary",
  continuous_ai: "success",
  motion_ai_hybrid: "info",
  custom: "warning",
};

interface RecordingModeBannerProps {
  summary: PlaybackSummary;
  isAdmin: boolean;
  variant?: "compact" | "header";
  storagePath?: string | null;
  showEventsLink?: boolean;
}

export function RecordingModeBanner({
  summary,
  isAdmin,
  variant = "compact",
  storagePath,
  showEventsLink = false,
}: RecordingModeBannerProps) {
  const isCompact = variant === "compact";
  const eventsLabel =
    summary.events_retention_label || `${summary.events_retention_days}d`;
  const continuousLabel =
    summary.continuous_retention_label ||
    (summary.continuous_enabled
      ? `${summary.continuous_retention_days}d`
      : "Off");

  return (
    <Paper
      variant="outlined"
      data-testid="recording-mode-banner"
      sx={{
        px: isCompact ? 1.25 : 1.5,
        py: isCompact ? 0.5 : 1,
        mb: isCompact ? 0.5 : 1.5,
      }}
    >
      <Stack
        direction={{ xs: "column", sm: "row" }}
        alignItems={{ xs: "flex-start", sm: "center" }}
        justifyContent="space-between"
        spacing={1}
      >
        <Stack
          direction="row"
          alignItems="center"
          spacing={0.75}
          flexWrap="wrap"
          useFlexGap
        >
          {!isCompact ? (
            <Typography
              variant="caption"
              color="text.secondary"
              sx={{ fontWeight: 600 }}
            >
              Active Mode:
            </Typography>
          ) : null}
          <Chip
            size="small"
            color={MODE_CHIP_COLOR[summary.mode] ?? "default"}
            icon={
              summary.mode === "off" ? (
                <VideoOff size={14} />
              ) : (
                <RecordingFilled size={14} />
              )
            }
            label={summary.mode_label}
            sx={
              isCompact
                ? { height: 22, fontSize: "0.75rem", fontWeight: 600 }
                : { fontWeight: 600 }
            }
          />
          <Tooltip title="Event clip retention policy">
            <Chip
              size="small"
              variant="outlined"
              label={`Events: ${eventsLabel}`}
              sx={isCompact ? { height: 22, fontSize: "0.75rem" } : undefined}
            />
          </Tooltip>
          <Tooltip title="24/7 continuous footage retention policy">
            <Chip
              size="small"
              variant="outlined"
              color={summary.continuous_enabled ? "primary" : "default"}
              label={`24/7: ${continuousLabel}`}
              sx={isCompact ? { height: 22, fontSize: "0.75rem" } : undefined}
            />
          </Tooltip>
          {isAdmin && storagePath ? (
            <Tooltip title={`Recording storage directory: ${storagePath}`}>
              <Chip
                size="small"
                variant="outlined"
                icon={<Folder size={14} />}
                label={storagePath}
                sx={{
                  maxWidth: 260,
                  "& .MuiChip-label": {
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                  },
                }}
              />
            </Tooltip>
          ) : null}
        </Stack>

        <Stack
          direction="row"
          alignItems="center"
          spacing={1}
          flexWrap="wrap"
          useFlexGap
        >
          {showEventsLink ? (
            <Button
              component={Link}
              to="/events"
              size="small"
              variant="outlined"
              endIcon={<Launch size={14} />}
            >
              Open Events &amp; Timeline
            </Button>
          ) : null}
          {isAdmin ? (
            <Button
              component={Link}
              to="/settings/recording"
              size="small"
              variant={isCompact ? "text" : "contained"}
              startIcon={<Settings size={14} />}
              sx={isCompact ? { py: 0, minHeight: 24 } : undefined}
            >
              {isCompact
                ? "Recording Settings"
                : "Recording & Storage Settings"}
            </Button>
          ) : null}
        </Stack>
      </Stack>
    </Paper>
  );
}
