import {
  Demo,
  FolderOpen,
  IntrusionPrevention,
  Renew,
  Roadmap,
  SettingsAdjust,
  VideoChat,
  VideoOff,
  ViewFilled,
  ViewOffFilled,
} from "@carbon/icons-react";
import Image from "@jy95/material-ui-image";
import Box from "@mui/material/Box";
import Card from "@mui/material/Card";
import CardActionArea from "@mui/material/CardActionArea";
import CardActions from "@mui/material/CardActions";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useCallback, useContext, useRef } from "react";
import { usePageVisibility } from "react-page-visibility";
import { Link } from "react-router-dom";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CameraUptime } from "components/camera/CameraUptime";
import { EditCredentialsButton } from "components/camera/EditCredentialsDialog";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import { MoveBackButton } from "components/camera/MoveBackButton";
import { RemoveCameraButton } from "components/camera/RemoveCameraButton";
import { useAuthContext } from "context/AuthContext";
import { ViseronContext } from "context/ViseronContext";
import useOnScreen from "hooks/UseOnScreen";
import { usePermissions } from "hooks/usePermissions";
import { useCamera, useCameraStartStop } from "lib/api/camera";
import { useRetryCamera } from "lib/api/cameras";
import { useOpenNativeDirectory } from "lib/api/recording";
import {
  getDayjs,
  getDayjsFromUnixTimestamp,
  getDisplayDateStringFromDayjs,
  getTimeStringFromDayjs,
} from "lib/helpers/dates";
import { useCameraPicture } from "lib/hooks/useCameraPicture";
import * as types from "lib/types";

/** Time of day, with the date if that is not today. */
function shortTime(seconds: number): string {
  const time = getDayjsFromUnixTimestamp(seconds);
  const clock = getTimeStringFromDayjs(time, false);
  return time.isSame(getDayjs(), "day")
    ? clock
    : `${getDisplayDateStringFromDayjs(time)} ${clock}`;
}

type OnClick = (
  event: React.MouseEvent<HTMLButtonElement, MouseEvent>,
  camera: types.Camera,
) => void;

type FailedOnClick = (
  event: React.MouseEvent<HTMLButtonElement, MouseEvent>,
  camera: types.FailedCamera,
) => void;

interface SuccessCameraCardProps {
  camera: types.Camera;
  buttons?: boolean;
  onClick?: OnClick;
  border?: string;
  sourceType?: types.CameraSourceType;
}

interface CameraCardProps {
  camera_identifier: string;
  initialCamera?: types.Camera | types.FailedCamera;
  buttons?: boolean;
  onClick?: OnClick | FailedOnClick;
  border?: string;
  /** Shows how the camera is connected (direct or through a recorder). */
  sourceType?: types.CameraSourceType;
}

const CARD_ASPECT_RATIO = 16 / 9;

const compactActionIconStyle = {
  width: "clamp(15px, 2.2vw, 18px)",
  height: "clamp(15px, 2.2vw, 18px)",
};

const compactIconButtonSx = {
  p: 0.5,
};

function SuccessCameraCard({
  camera,
  buttons = true,
  onClick,
  border,
  sourceType,
}: SuccessCameraCardProps) {
  const { connected } = useContext(ViseronContext);
  const { auth, user } = useAuthContext();
  const { isAdmin } = usePermissions();
  const theme = useTheme();
  const ref: any = useRef<HTMLDivElement>(undefined);
  const onScreen = useOnScreen<HTMLDivElement>(ref);
  const isVisible = usePageVisibility();

  const cameraStartStop = useCameraStartStop();
  const retryCamera = useRetryCamera();
  const openNativeDirectory = useOpenNativeDirectory();
  const canOpenFileExplorer = isAdmin;

  const isViewFirstIdle = Boolean(camera.view_first_idle);
  const getWidth = useCallback(() => ref.current?.offsetWidth ?? null, []);
  const picture = useCameraPicture({
    cameraIdentifier: camera.identifier,
    active: Boolean(
      onScreen && isVisible && connected && camera.still_image.available,
    ),
    // Nothing records or decodes an idle camera, so there will be no newer one
    refreshSeconds: isViewFirstIdle
      ? null
      : camera.still_image.refresh_interval || 10,
    getWidth,
  });

  const mediaPlaceholderSx = {
    aspectRatio: "16 / 9",
    backgroundColor: theme.palette.background.default,
    display: "flex",
    alignItems: "center",
    justifyContent: "center",
  };

  const cardMediaContent = (
    <CardMedia>
      {!camera.connected ? (
        <Box sx={mediaPlaceholderSx}>
          <VideoOff
            size={48}
            style={{
              color: theme.palette.text.secondary,
              opacity: 0.5,
            }}
          />
        </Box>
      ) : isViewFirstIdle && !picture ? (
        <Box
          sx={{
            ...mediaPlaceholderSx,
            flexDirection: "column",
            gap: 1,
            px: 2,
            textAlign: "center",
            color: theme.palette.text.secondary,
          }}
          data-testid="camera-view-first-placeholder"
        >
          <VideoChat
            size={36}
            style={{
              color: theme.palette.primary.main,
              opacity: 0.85,
            }}
          />
          <Typography variant="body2" fontWeight={600} color="text.primary">
            Live View Ready
          </Typography>
        </Box>
      ) : !picture ? (
        // No picture yet, or the card is off screen or disconnected
        <Box sx={mediaPlaceholderSx} data-testid="camera-snapshot-loading">
          {camera.still_image.available ? (
            <CircularProgress enableTrackSlot />
          ) : null}
        </Box>
      ) : (
        <Box sx={{ position: "relative" }}>
          <Image
            src={picture.url}
            disableSpinner
            disableTransition
            aspectRatio={CARD_ASPECT_RATIO}
            imageStyle={{ objectFit: "fill" }}
            color={theme.palette.background.default}
          />
          {picture.takenAt !== null ? (
            <Chip
              data-testid="camera-picture-time"
              label={`${isViewFirstIdle ? "Last seen" : "Recorded"} ${shortTime(picture.takenAt)}`}
              size="small"
              sx={{
                position: "absolute",
                bottom: 8,
                right: 8,
                height: 22,
                fontSize: "0.7rem",
                bgcolor: "rgba(18, 22, 30, 0.72)",
                color: "common.white",
              }}
            />
          ) : null}
        </Box>
      )}
    </CardMedia>
  );

  return (
    <div
      ref={ref}
      style={{
        height: "100%",
      }}
    >
      <Card
        variant="outlined"
        sx={[
          {
            // Vertically space items evenly to accommodate different aspect ratios
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            height: "100%",
            position: "relative",
          },
          border ? { border } : null,
        ]}
      >
        <CameraNameOverlay
          camera_identifier={camera.identifier}
          notificationsPause={buttons}
        />
        <Box sx={{ position: "relative" }}>
          <Chip
            data-testid="camera-mode-badge"
            label={isViewFirstIdle ? "Live Only" : "Active"}
            size="small"
            variant={isViewFirstIdle ? "outlined" : "filled"}
            color={isViewFirstIdle ? "default" : "success"}
            sx={{
              position: "absolute",
              top: 8,
              left: 8,
              zIndex: 3,
              pointerEvents: "none",
              height: 22,
              fontSize: "0.7rem",
              fontWeight: 600,
              ...(isViewFirstIdle
                ? {
                    bgcolor: "rgba(18, 22, 30, 0.72)",
                    color: "text.primary",
                    borderColor: "rgba(255, 255, 255, 0.28)",
                  }
                : {}),
            }}
          />
          {sourceType ? (
            <Chip
              data-testid="camera-source-badge"
              label={sourceType === "nvr" ? "Via NVR" : "Direct"}
              size="small"
              variant="outlined"
              sx={{
                position: "absolute",
                top: 36,
                left: 8,
                zIndex: 3,
                pointerEvents: "none",
                height: 22,
                fontSize: "0.7rem",
                fontWeight: 600,
                bgcolor: "background.paper",
              }}
            />
          ) : null}
          {onClick ? (
            <CardActionArea
              onClick={(event) => (onClick as OnClick)(event, camera)}
            >
              {cardMediaContent}
            </CardActionArea>
          ) : isViewFirstIdle ? (
            <CardActionArea
              component={Link}
              to={`/live?camera=${camera.identifier}`}
            >
              {cardMediaContent}
            </CardActionArea>
          ) : (
            <CardActionArea sx={{ pointerEvents: "none" }}>
              {cardMediaContent}
            </CardActionArea>
          )}
        </Box>
        {buttons && (
          <CardActions sx={{ px: 1, py: 0.75 }}>
            <Stack
              direction="row"
              spacing={0.5}
              sx={{ width: "100%", alignItems: "center", minWidth: 0 }}
            >
              <Stack
                direction="row"
                spacing={0.5}
                sx={{ alignItems: "center", flexShrink: 0 }}
              >
                {(!auth.enabled || user?.role === "admin") && (
                  <Tooltip
                    title={camera.is_on ? "Stop Camera" : "Start Camera"}
                  >
                    <Chip
                      data-testid="camera-toggle-button"
                      icon={
                        camera.is_on ? (
                          <ViewOffFilled
                            style={{
                              width: "clamp(15px, 2.2vw, 17px)",
                              height: "clamp(15px, 2.2vw, 17px)",
                            }}
                          />
                        ) : (
                          <ViewFilled
                            style={{
                              width: "clamp(15px, 2.2vw, 17px)",
                              height: "clamp(15px, 2.2vw, 17px)",
                            }}
                          />
                        )
                      }
                      label=""
                      disabled={cameraStartStop.isPending}
                      color={camera.is_on ? "error" : "primary"}
                      size="small"
                      sx={{
                        height: 28,
                        borderRadius: 1.2,
                        px: 1.25,
                        "& .MuiChip-icon": {
                          margin: 0,
                        },
                        "& .MuiChip-label": {
                          padding: 0,
                          width: 0,
                        },
                        justifyContent: "center",
                      }}
                      onClick={() => {
                        if (cameraStartStop.isPending) return;
                        cameraStartStop.mutate({
                          camera,
                          action: camera.is_on ? "stop" : "start",
                        });
                      }}
                    />
                  </Tooltip>
                )}
                <Tooltip title="Uptime Status">
                  <div style={{ cursor: "pointer" }}>
                    <CameraUptime
                      cameraIdentifier={camera.identifier}
                      isConnected={camera.connected}
                      connectedSince={camera.connected_since}
                    />
                  </div>
                </Tooltip>
              </Stack>
              <Box sx={{ flexGrow: 1, minWidth: 4 }} />
              <Stack
                direction="row"
                spacing={0.25}
                sx={{ alignItems: "center", flexShrink: 0 }}
              >
                <Tooltip title="Events">
                  <IconButton
                    size="small"
                    sx={compactIconButtonSx}
                    component={Link}
                    to={`/events?camera=${camera.identifier}&tab=events`}
                  >
                    <IntrusionPrevention style={compactActionIconStyle} />
                  </IconButton>
                </Tooltip>
                <Tooltip title="Timeline">
                  <IconButton
                    size="small"
                    sx={compactIconButtonSx}
                    component={Link}
                    to={`/events?camera=${camera.identifier}&tab=timeline`}
                  >
                    <Roadmap style={compactActionIconStyle} />
                  </IconButton>
                </Tooltip>
                <Tooltip title="Recordings">
                  <IconButton
                    size="small"
                    sx={compactIconButtonSx}
                    component={Link}
                    to={`/recordings/${camera.identifier}`}
                  >
                    <Demo style={compactActionIconStyle} />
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
                        aria-label={`Open recordings folder for ${camera.name} in File Explorer`}
                        onClick={(e) => {
                          e.stopPropagation();
                          openNativeDirectory.mutate({
                            camera_identifier: camera.identifier,
                          });
                        }}
                      >
                        <FolderOpen style={compactActionIconStyle} />
                      </IconButton>
                    </span>
                  </Tooltip>
                )}
                <Tooltip title="Live View">
                  <IconButton
                    size="small"
                    sx={compactIconButtonSx}
                    component={Link}
                    to={`/live?camera=${camera.identifier}`}
                  >
                    <VideoChat style={compactActionIconStyle} />
                  </IconButton>
                </Tooltip>
                {(!auth.enabled || user?.role === "admin") && (
                  <Tooltip title="Retry Connection">
                    <IconButton
                      size="small"
                      sx={compactIconButtonSx}
                      data-testid="camera-retry-button"
                      disabled={retryCamera.isPending}
                      onClick={() => retryCamera.mutate(camera.identifier)}
                    >
                      <Renew style={compactActionIconStyle} />
                    </IconButton>
                  </Tooltip>
                )}
                <EditCredentialsButton
                  cameraIdentifier={camera.identifier}
                  cameraName={camera.name}
                />
                {(!auth.enabled || user?.role === "admin") && (
                  <Tooltip title="Camera Tuning">
                    <IconButton
                      size="small"
                      sx={compactIconButtonSx}
                      data-testid="camera-tuning-button"
                      component={Link}
                      to={`/cameras/${camera.identifier}`}
                    >
                      <SettingsAdjust style={compactActionIconStyle} />
                    </IconButton>
                  </Tooltip>
                )}
                <MoveBackButton
                  cameraIdentifier={camera.identifier}
                  cameraName={camera.name}
                  sourceType={sourceType ?? camera.source_type}
                />
                <RemoveCameraButton
                  cameraIdentifier={camera.identifier}
                  cameraName={camera.name}
                  sourceType={sourceType ?? camera.source_type}
                />
              </Stack>
            </Stack>
          </CardActions>
        )}
      </Card>
    </div>
  );
}
export function CameraCard({
  camera_identifier,
  initialCamera,
  buttons = true,
  onClick,
  border,
  sourceType,
}: CameraCardProps) {
  const { connected } = useContext(ViseronContext);
  const cameraQuery = useCamera(camera_identifier, true, {
    enabled: connected,
  });
  const cameraData = cameraQuery.data ?? initialCamera;
  if (!cameraData) {
    return null;
  }
  if (cameraData.failed) {
    return (
      <FailedCameraCard
        failedCamera={cameraData}
        buttons={buttons}
        onClick={(onClick as FailedOnClick) || undefined}
      />
    );
  }
  return (
    <SuccessCameraCard
      camera={cameraData}
      buttons={buttons}
      onClick={onClick as OnClick | undefined}
      border={border}
      sourceType={sourceType}
    />
  );
}
