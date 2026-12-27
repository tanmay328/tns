import {
  CircleFill,
  Demo,
  Error,
  FolderOpen,
  Renew,
  SettingsAdjust,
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
import { Link } from "react-router-dom";

import { EditCredentialsButton } from "components/camera/EditCredentialsDialog";
import { MoveBackButton } from "components/camera/MoveBackButton";
import { RemoveCameraButton } from "components/camera/RemoveCameraButton";
import { usePermissions } from "hooks/usePermissions";
import { useRetryCamera } from "lib/api/cameras";
import { useOpenNativeDirectory } from "lib/api/recording";
import * as types from "lib/types";

interface FailedCameraCardProps {
  failedCamera: types.FailedCamera;
  buttons?: boolean;
  onClick?: (
    event: React.MouseEvent<HTMLButtonElement, MouseEvent>,
    camera: types.FailedCamera,
  ) => void;
}

const actionIconStyle = {
  width: "clamp(15px, 2.2vw, 18px)",
  height: "clamp(15px, 2.2vw, 18px)",
};

const compactIconButtonSx = {
  p: 0.5,
};

export function FailedCameraCard({
  failedCamera,
  buttons = true,
  onClick,
}: FailedCameraCardProps) {
  const theme = useTheme();
  const retryCamera = useRetryCamera();
  const openNativeDirectory = useOpenNativeDirectory();
  const { isAdmin } = usePermissions();
  const canManageCameras = isAdmin;
  const canOpenFileExplorer = isAdmin;

  const statusColor = failedCamera.retrying
    ? theme.palette.warning.main
    : theme.palette.error.main;
  const statusLabel = failedCamera.retrying ? "Retrying Setup" : "Failed Setup";

  return (
    <Card
      variant="outlined"
      sx={{
        // Match SuccessCameraCard's compact dark card structure across all states
        display: "flex",
        flexDirection: "column",
        justifyContent: "space-between",
        height: "100%",
        position: "relative",
        border: `2px solid ${statusColor}`,
      }}
    >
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
            {failedCamera.name}
          </Typography>
          <CircleFill
            size={12}
            style={{
              color: statusColor,
              marginLeft: "4px",
            }}
          />
        </Box>
      </Box>
      <Box sx={{ position: "relative" }}>
        <Chip
          data-testid="failed-camera-mode-badge"
          label={statusLabel}
          size="small"
          variant="outlined"
          color={failedCamera.retrying ? "warning" : "error"}
          sx={{
            position: "absolute",
            top: 8,
            left: 8,
            zIndex: 3,
            pointerEvents: "none",
            height: 22,
            fontSize: "0.7rem",
            fontWeight: 600,
            bgcolor: "rgba(18, 22, 30, 0.78)",
          }}
        />
        <CardActionArea
          onClick={
            onClick ? (event) => onClick(event, failedCamera) : undefined
          }
          sx={onClick ? null : { pointerEvents: "none" }}
        >
          <CardMedia>
            <Box
              sx={{
                aspectRatio: "16 / 9",
                backgroundColor: theme.palette.background.default,
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                px: 2,
                pt: 4,
                pb: 1.5,
                overflowY: "auto",
              }}
            >
              <Error
                size={32}
                style={{
                  color: statusColor,
                  flexShrink: 0,
                  marginBottom: 6,
                }}
              />
              <Typography
                align="center"
                variant="body2"
                sx={{
                  fontSize: 13,
                  color: statusColor,
                  maxHeight: 96,
                  overflowY: "auto",
                  wordBreak: "break-word",
                }}
              >
                {failedCamera.error}
              </Typography>
            </Box>
          </CardMedia>
        </CardActionArea>
      </Box>
      {buttons && (
        <CardActions sx={{ px: 1, py: 0.75 }}>
          <Stack
            direction="row"
            spacing={0.5}
            sx={{ width: "100%", alignItems: "center", minWidth: 0 }}
          >
            <Chip
              data-testid="failed-camera-status-chip"
              icon={
                <Error
                  style={{
                    width: "clamp(15px, 2.2vw, 17px)",
                    height: "clamp(15px, 2.2vw, 17px)",
                  }}
                />
              }
              label={failedCamera.retrying ? "Retrying" : "Failed"}
              size="small"
              color={failedCamera.retrying ? "warning" : "error"}
              sx={{
                fontSize: "0.75rem",
                height: 28,
                borderRadius: 1.2,
                px: 0.5,
                py: 1,
              }}
            />
            <Box sx={{ flexGrow: 1, minWidth: 4 }} />
            <Stack
              direction="row"
              spacing={0.25}
              sx={{ alignItems: "center", flexShrink: 0 }}
            >
              <Tooltip title="Recordings">
                <IconButton
                  size="small"
                  sx={compactIconButtonSx}
                  component={Link}
                  to={`/recordings/${failedCamera.identifier}`}
                  aria-label={`Recordings for ${failedCamera.name}`}
                >
                  <Demo style={actionIconStyle} />
                </IconButton>
              </Tooltip>
              {canOpenFileExplorer && (
                <Tooltip title="Open recordings folder in File Explorer">
                  <span>
                    <IconButton
                      size="small"
                      sx={compactIconButtonSx}
                      data-testid="open-file-explorer-button"
                      disabled={openNativeDirectory.isPending}
                      aria-label={`Open recordings folder for ${failedCamera.name} in File Explorer`}
                      onClick={(e) => {
                        e.stopPropagation();
                        openNativeDirectory.mutate({
                          camera_identifier: failedCamera.identifier,
                        });
                      }}
                    >
                      <FolderOpen style={actionIconStyle} />
                    </IconButton>
                  </span>
                </Tooltip>
              )}
              {canManageCameras && (
                <Tooltip title="Retry Connection">
                  <IconButton
                    size="small"
                    sx={compactIconButtonSx}
                    data-testid="camera-retry-button"
                    disabled={retryCamera.isPending}
                    aria-label={`Retry ${failedCamera.name}`}
                    onClick={() => retryCamera.mutate(failedCamera.identifier)}
                  >
                    <Renew style={actionIconStyle} />
                  </IconButton>
                </Tooltip>
              )}
              <EditCredentialsButton
                cameraIdentifier={failedCamera.identifier}
                cameraName={failedCamera.name}
              />
              {canManageCameras && (
                <Tooltip title="Edit Config">
                  <IconButton
                    size="small"
                    sx={compactIconButtonSx}
                    component={Link}
                    to="/settings/configuration"
                    aria-label={`Edit Config for ${failedCamera.name}`}
                  >
                    <SettingsAdjust style={actionIconStyle} />
                  </IconButton>
                </Tooltip>
              )}
              <MoveBackButton
                cameraIdentifier={failedCamera.identifier}
                cameraName={failedCamera.name}
                sourceType={failedCamera.source_type}
              />
              <RemoveCameraButton
                cameraIdentifier={failedCamera.identifier}
                cameraName={failedCamera.name}
                sourceType={failedCamera.source_type}
              />
            </Stack>
          </Stack>
        </CardActions>
      )}
    </Card>
  );
}
