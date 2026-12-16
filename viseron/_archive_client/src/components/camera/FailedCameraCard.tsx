import {
  Demo,
  IntrusionPrevention,
  Restart,
  Roadmap,
  SettingsAdjust,
  VideoChat,
  VideoOff,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardActions from "@mui/material/CardActions";
import CardMedia from "@mui/material/CardMedia";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CameraUptime } from "components/camera/CameraUptime";
import { useAuthContext } from "context/AuthContext";
import { useToast } from "hooks/UseToast";
import { useCameraRestart } from "lib/api/camera";
import * as types from "lib/types";

interface FailedCameraCardProps {
  failedCamera: types.FailedCamera;
  compact?: boolean;
  onClick?: (
    event: React.MouseEvent<HTMLButtonElement, MouseEvent>,
    camera: types.FailedCamera,
  ) => void;
}

export function FailedCameraCard({
  failedCamera,
  compact = false,
  onClick,
}: FailedCameraCardProps) {
  const theme = useTheme();
  const [retryingNow, setRetryingNow] = useState(false);
  const { auth, user } = useAuthContext();
  const toast = useToast();

  const cameraRestart = useCameraRestart();
  const queryClient = useQueryClient();

  const handleManualRetry = () => {
    setRetryingNow(true);
    toast.info(`Retrying connection to ${failedCamera.name}...`);
    cameraRestart.mutate(
      { cameraIdentifier: failedCamera.identifier },
      {
        onSettled: () => {
          setTimeout(() => {
            setRetryingNow(false);
            queryClient.invalidateQueries({ queryKey: ["cameras"] });
            queryClient.invalidateQueries({ queryKey: ["camera", failedCamera.identifier] });
          }, 1500);
        },
      }
    );
  };

  const mediaPlaceholderSx = {
    aspectRatio:
      failedCamera.width && failedCamera.height
        ? failedCamera.width / failedCamera.height
        : 16 / 9,
    backgroundColor: theme.palette.background.default,
    display: "flex",
    flexDirection: "column",
    alignItems: "center",
    justifyContent: "center",
    position: "relative",
  };

  return (
    <Card
      variant="outlined"
      sx={[
        {
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          height: "100%",
        },
        compact ? { position: "relative" } : null,
      ]}
    >
      <CameraNameOverlay
        camera_identifier={failedCamera.identifier}
        extraStatusText={failedCamera.retrying ? "Retrying" : "Disconnected"}
      />
      <CardActionArea
        onClick={onClick ? (event) => onClick(event, failedCamera) : undefined}
        sx={onClick ? null : { pointerEvents: "none" }}
      >
        <CardMedia>
          <Box sx={mediaPlaceholderSx}>
            <VideoOff
              size={48}
              style={{
                color: theme.palette.text.secondary,
                opacity: 0.5,
                marginBottom: 8,
              }}
            />
            {failedCamera.error && (
              <Typography
                variant="caption"
                align="center"
                sx={{
                  color: theme.palette.text.secondary,
                  opacity: 0.7,
                  px: 2,
                  maxWidth: "90%",
                  fontSize: "0.75rem",
                  lineHeight: 1.2,
                }}
              >
                {failedCamera.error}
              </Typography>
            )}
          </Box>
        </CardMedia>
      </CardActionArea>

      <CardActions>
        <Stack
          direction="row"
          spacing={1}
          sx={{ width: "100%", alignItems: "center" }}
        >
          <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
            <Tooltip title="Offline (Click to retry connection)">
              <div style={{ cursor: "pointer" }}>
                <CameraUptime
                  cameraIdentifier={failedCamera.identifier}
                  isConnected={false}
                  compact
                />
              </div>
            </Tooltip>

            <Tooltip title="Retry Camera Connection">
              <span>
                <IconButton
                  size="small"
                  disabled={retryingNow}
                  onClick={(e) => {
                    e.stopPropagation();
                    handleManualRetry();
                  }}
                  sx={{
                    color: theme.palette.warning.main,
                    border: `1px solid ${theme.palette.warning.dark}`,
                    borderRadius: "6px",
                    p: "4px",
                    "&:hover": {
                      backgroundColor: "rgba(255, 167, 38, 0.15)",
                    },
                  }}
                >
                  {retryingNow ? (
                    <CircularProgress size={16} color="inherit" />
                  ) : (
                    <Restart size={16} />
                  )}
                </IconButton>
              </span>
            </Tooltip>
          </Stack>

          <Box sx={{ flexGrow: 1 }} />

          <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
            <Tooltip title="Events">
              <IconButton
                component={Link}
                to={`/events?camera=${failedCamera.identifier}&tab=events`}
              >
                <IntrusionPrevention
                  style={{
                    width: "clamp(16px, 3vw, 20px)",
                    height: "clamp(16px, 3vw, 20px)",
                  }}
                />
              </IconButton>
            </Tooltip>
            <Tooltip title="Timeline">
              <IconButton
                component={Link}
                to={`/events?camera=${failedCamera.identifier}&tab=timeline`}
              >
                <Roadmap
                  style={{
                    width: "clamp(16px, 3vw, 20px)",
                    height: "clamp(16px, 3vw, 20px)",
                  }}
                />
              </IconButton>
            </Tooltip>
            <Tooltip title="Recordings">
              <IconButton
                component={Link}
                to={`/recordings/${failedCamera.identifier}`}
              >
                <Demo
                  style={{
                    width: "clamp(16px, 3vw, 20px)",
                    height: "clamp(16px, 3vw, 20px)",
                  }}
                />
              </IconButton>
            </Tooltip>
            <Tooltip title="Live View">
              <IconButton
                component={Link}
                to={`/live?camera=${failedCamera.identifier}`}
              >
                <VideoChat
                  style={{
                    width: "clamp(16px, 3vw, 20px)",
                    height: "clamp(16px, 3vw, 20px)",
                  }}
                />
              </IconButton>
            </Tooltip>
            {(!auth.enabled || user?.role === "admin") && (
              <Tooltip title="Camera Configuration">
                <IconButton
                  component={Link}
                  to="/settings/configuration"
                >
                  <SettingsAdjust
                    style={{
                      width: "clamp(16px, 3vw, 20px)",
                      height: "clamp(16px, 3vw, 20px)",
                    }}
                  />
                </IconButton>
              </Tooltip>
            )}
          </Stack>
        </Stack>
      </CardActions>
    </Card>
  );
}
