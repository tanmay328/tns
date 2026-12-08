import {
  DocumentVideo,
  Error,
  FolderOpen,
  Renew,
  SettingsEdit,
} from "@carbon/icons-react";
import Button from "@mui/material/Button";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardActions from "@mui/material/CardActions";
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import IconButton from "@mui/material/IconButton";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";

import { CardActionButtonLink } from "components/CardActionButton";
import { EditCredentialsButton } from "components/camera/EditCredentialsDialog";
import { RemoveCameraButton } from "components/camera/RemoveCameraButton";
import { useAuthContext } from "context/AuthContext";
import { useRetryCamera } from "lib/api/cameras";
import { useOpenNativeDirectory } from "lib/api/recording";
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
  const { auth, user } = useAuthContext();
  const retryCamera = useRetryCamera();
  const openNativeDirectory = useOpenNativeDirectory();
  const canManageCameras = !auth.enabled || user?.role === "admin";
  const canOpenFileExplorer =
    !auth.enabled || user?.role === "admin" || user?.role === "write";

  return (
    <Card
      variant="outlined"
      sx={[
        {
          // Vertically space items evenly to accommodate different aspect ratios
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          height: "100%",
          border: `2px solid ${
            failedCamera.retrying
              ? theme.palette.warning.main
              : theme.palette.error.main
          }`,
        },
        compact ? { position: "relative" } : null,
      ]}
    >
      <CardActionArea
        onClick={onClick ? (event) => onClick(event, failedCamera) : undefined}
        sx={onClick ? null : { pointerEvents: "none" }}
      >
        <CardContent>
          <Typography variant="h5" align="center">
            <span>{failedCamera.name} → </span>
            <span
              style={{
                color: failedCamera.retrying
                  ? theme.palette.warning.main
                  : theme.palette.error.main,
              }}
            >
              {failedCamera.retrying ? "Retrying Setup" : "Failed Setup"}
            </span>
          </Typography>
        </CardContent>
        <CardMedia
          sx={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <Error
            size={32}
            style={{
              color: failedCamera.retrying
                ? theme.palette.warning.main
                : theme.palette.error.main,
              marginTop: 5,
              marginBottom: 5,
            }}
          />
          <Typography
            align="center"
            sx={{
              fontSize: 14,
              color: failedCamera.retrying
                ? theme.palette.warning.main
                : theme.palette.error.main,
              padding: 1,
            }}
          >
            {failedCamera.error}
          </Typography>
        </CardMedia>
      </CardActionArea>
      {compact ? null : (
        <CardActions>
          <CardActionButtonLink
            title="Recordings"
            target={`/recordings/${failedCamera.identifier}`}
            startIcon={<DocumentVideo size={16} />}
          />
          {canOpenFileExplorer ? (
            <Tooltip title="Open recordings folder in File Explorer">
              <span>
                <IconButton
                  size="small"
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
                  <FolderOpen size={18} />
                </IconButton>
              </span>
            </Tooltip>
          ) : null}
          {canManageCameras ? (
            <Button
              size="small"
              variant="outlined"
              data-testid="camera-retry-button"
              startIcon={<Renew size={16} />}
              disabled={retryCamera.isPending}
              onClick={() => retryCamera.mutate(failedCamera.identifier)}
            >
              Retry
            </Button>
          ) : null}
          <EditCredentialsButton
            cameraIdentifier={failedCamera.identifier}
            cameraName={failedCamera.name}
          />
          <CardActionButtonLink
            title="Edit Config"
            target="/settings/configuration"
            startIcon={<SettingsEdit size={16} />}
          />
          <RemoveCameraButton
            cameraIdentifier={failedCamera.identifier}
            cameraName={failedCamera.name}
            sourceType={failedCamera.source_type}
          />
        </CardActions>
      )}
    </Card>
  );
}
