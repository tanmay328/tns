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
import CardContent from "@mui/material/CardContent";
import CardMedia from "@mui/material/CardMedia";
import Chip from "@mui/material/Chip";
import CircularProgress from "@mui/material/CircularProgress";
import IconButton from "@mui/material/IconButton";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import { useCallback, useContext, useEffect, useRef, useState } from "react";
import { usePageVisibility } from "react-page-visibility";
import { Link } from "react-router-dom";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CameraUptime } from "components/camera/CameraUptime";
import { EditCredentialsButton } from "components/camera/EditCredentialsDialog";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import { RemoveCameraButton } from "components/camera/RemoveCameraButton";
import { useAuthContext } from "context/AuthContext";
import { ViseronContext } from "context/ViseronContext";
import useOnScreen from "hooks/UseOnScreen";
import { useCamera, useCameraStartStop } from "lib/api/camera";
import { useRetryCamera } from "lib/api/cameras";
import { BASE_PATH } from "lib/api/client";
import { useOpenNativeDirectory } from "lib/api/recording";
import * as types from "lib/types";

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
  compact?: boolean;
  onClick?: OnClick;
  border?: string;
}

interface CameraCardProps {
  camera_identifier: string;
  buttons?: boolean;
  compact?: boolean;
  onClick?: OnClick | FailedOnClick;
  border?: string;
}

function SuccessCameraCard({
  camera,
  buttons = true,
  compact = false,
  onClick,
  border,
}: SuccessCameraCardProps) {
  const { connected } = useContext(ViseronContext);
  const { auth, user } = useAuthContext();
  const theme = useTheme();
  const ref: any = useRef<HTMLDivElement>(undefined);
  const onScreen = useOnScreen<HTMLDivElement>(ref);
  const isVisible = usePageVisibility();

  const cameraStartStop = useCameraStartStop();
  const retryCamera = useRetryCamera();
  const openNativeDirectory = useOpenNativeDirectory();
  const canOpenFileExplorer =
    !auth.enabled || user?.role === "admin" || user?.role === "write";

  const generateSnapshotURL = useCallback(
    (width = null) =>
      `${BASE_PATH}/api/v1/camera/${camera.identifier}/snapshot?rand=${(
        Math.random() + 1
      )
        .toString(36)
        .substring(7)}${width ? `&width=${Math.trunc(width)}` : ""}`,
    [camera.identifier],
  );
  const isViewFirstIdle = Boolean(camera.view_first_idle);
  const objectUrlRef = useRef<string | null>(null);
  const viewFirstAttemptedKeyRef = useRef<string | null>(null);
  const [snapshotURL, setSnapshotURL] = useState<{
    // null until the first snapshot has been requested
    url: string | null;
    disableSpinner: boolean;
    disableTransition: boolean;
    loading: boolean;
  }>({
    url: null,
    // Spinner and transition are only used until the first snapshot has loaded
    disableSpinner: false,
    disableTransition: false,
    loading: false,
  });
  const updateSnapshot = useRef<NodeJS.Timeout | null>(undefined);
  const updateImage = useCallback(() => {
    setSnapshotURL((prevSnapshotURL) => {
      if (prevSnapshotURL.loading) {
        // Dont load new image if we are still loading
        return prevSnapshotURL;
      }
      return {
        ...prevSnapshotURL,
        url: generateSnapshotURL(ref.current ? ref.current.offsetWidth : null),
        loading: true,
      };
    });
  }, [generateSnapshotURL]);

  useEffect(
    () => () => {
      if (
        objectUrlRef.current &&
        typeof URL !== "undefined" &&
        typeof URL.revokeObjectURL === "function"
      ) {
        URL.revokeObjectURL(objectUrlRef.current);
        objectUrlRef.current = null;
      }
    },
    [],
  );

  useEffect(() => {
    if (isViewFirstIdle) {
      if (updateSnapshot.current) {
        clearInterval(updateSnapshot.current);
        updateSnapshot.current = null;
      }

      if (
        !onScreen ||
        !isVisible ||
        !connected ||
        !camera.still_image.available
      ) {
        return undefined;
      }

      const attemptKey = `${camera.identifier}:${camera.still_image.available}`;
      if (viewFirstAttemptedKeyRef.current === attemptKey) {
        return undefined;
      }
      viewFirstAttemptedKeyRef.current = attemptKey;

      const controller = new AbortController();
      let settled = false;

      const clearSnapshot = () => {
        setSnapshotURL({
          url: null,
          disableSpinner: false,
          disableTransition: false,
          loading: false,
        });
      };

      const loadSnapshot = async () => {
        const width = ref.current ? ref.current.offsetWidth : null;
        const url = generateSnapshotURL(width);
        try {
          const response = await fetch(url, {
            credentials: "include",
            signal: controller.signal,
          });
          if (!response.ok) {
            if (!controller.signal.aborted) {
              settled = true;
              clearSnapshot();
            }
            return;
          }
          const blob = await response.blob();
          if (controller.signal.aborted) {
            return;
          }
          settled = true;
          if (blob.size === 0) {
            clearSnapshot();
            return;
          }
          const nextUrl =
            typeof URL !== "undefined" &&
            typeof URL.createObjectURL === "function"
              ? URL.createObjectURL(blob)
              : url;
          if (
            objectUrlRef.current &&
            objectUrlRef.current !== nextUrl &&
            typeof URL !== "undefined" &&
            typeof URL.revokeObjectURL === "function"
          ) {
            URL.revokeObjectURL(objectUrlRef.current);
          }
          objectUrlRef.current = nextUrl.startsWith("blob:") ? nextUrl : null;
          setSnapshotURL({
            url: nextUrl,
            disableSpinner: true,
            disableTransition: true,
            loading: false,
          });
        } catch {
          if (!controller.signal.aborted) {
            settled = true;
            clearSnapshot();
          }
        }
      };

      loadSnapshot().catch(() => {});

      return () => {
        controller.abort();
        if (!settled) {
          viewFirstAttemptedKeyRef.current = null;
        }
      };
    }

    viewFirstAttemptedKeyRef.current = null;

    // If element is on screen and browser is visible, start interval to fetch images
    if (onScreen && isVisible && connected && camera.still_image.available) {
      updateImage();
      updateSnapshot.current = setInterval(
        () => {
          updateImage();
        },
        camera.still_image.refresh_interval
          ? camera.still_image.refresh_interval * 1000
          : 10000,
      );
      // If element is hidden or browser loses focus, stop updating images
    } else if (updateSnapshot.current) {
      clearInterval(updateSnapshot.current);
    }
    return () => {
      // Stop updating on unmount
      if (updateSnapshot.current) {
        clearInterval(updateSnapshot.current);
      }
    };
  }, [
    camera.identifier,
    camera.still_image.available,
    camera.still_image.refresh_interval,
    connected,
    generateSnapshotURL,
    isViewFirstIdle,
    isVisible,
    onScreen,
    updateImage,
  ]);

  const mediaPlaceholderSx = {
    aspectRatio: camera.still_image.width / camera.still_image.height,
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
      ) : isViewFirstIdle && snapshotURL.url === null ? (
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
      ) : snapshotURL.url === null ? (
        // No snapshot requested yet, card is off screen or disconnected
        <Box sx={mediaPlaceholderSx} data-testid="camera-snapshot-loading">
          {camera.still_image.available ? (
            <CircularProgress enableTrackSlot />
          ) : null}
        </Box>
      ) : (
        <Image
          src={snapshotURL.url}
          disableSpinner={snapshotURL.disableSpinner}
          disableTransition={snapshotURL.disableTransition}
          animationDuration={1000}
          aspectRatio={camera.still_image.width / camera.still_image.height}
          color={theme.palette.background.default}
          loading={<CircularProgress enableTrackSlot />}
          onLoad={() => {
            setSnapshotURL((prevSnapshotURL) => ({
              ...prevSnapshotURL,
              disableSpinner: true,
              disableTransition: true,
              loading: false,
            }));
          }}
          errorIcon={
            !isViewFirstIdle && camera.still_image.available ? (
              <CircularProgress enableTrackSlot />
            ) : null
          }
          onError={() => {
            if (isViewFirstIdle) {
              setSnapshotURL({
                url: null,
                disableSpinner: false,
                disableTransition: false,
                loading: false,
              });
              return;
            }
            setSnapshotURL((prevSnapshotURL) => ({
              ...prevSnapshotURL,
              disableSpinner: false,
              disableTransition: false,
              loading: false,
            }));
          }}
        />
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
          },
          compact ? { position: "relative" } : null,
          border ? { border } : null,
        ]}
      >
        {compact ? (
          <CameraNameOverlay
            camera_identifier={camera.identifier}
            notificationsPause={buttons}
          />
        ) : (
          <CardContent>
            <Typography variant="h5" align="center">
              {camera.name}
            </Typography>
          </CardContent>
        )}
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
          <CardActions>
            <Stack
              direction="row"
              spacing={1}
              sx={{ width: "100%", alignItems: "center" }}
            >
              <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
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
                              width: "clamp(16px, 3vw, 18px)",
                              height: "clamp(16px, 3vw, 18px)",
                            }}
                          />
                        ) : (
                          <ViewFilled
                            style={{
                              width: "clamp(16px, 3vw, 18px)",
                              height: "clamp(16px, 3vw, 18px)",
                            }}
                          />
                        )
                      }
                      label=""
                      disabled={cameraStartStop.isPending}
                      color={camera.is_on ? "error" : "primary"}
                      size="small"
                      sx={{
                        height: 30,
                        borderRadius: 1.2,
                        px: 1.5,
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
                      compact
                    />
                  </div>
                </Tooltip>
              </Stack>
              <Box sx={{ flexGrow: 1 }} />
              <Stack direction="row" spacing={1} sx={{ alignItems: "center" }}>
                <Tooltip title="Events">
                  <IconButton
                    component={Link}
                    to={`/events?camera=${camera.identifier}&tab=events`}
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
                    to={`/events?camera=${camera.identifier}&tab=timeline`}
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
                    to={`/recordings/${camera.identifier}`}
                  >
                    <Demo
                      style={{
                        width: "clamp(16px, 3vw, 20px)",
                        height: "clamp(16px, 3vw, 20px)",
                      }}
                    />
                  </IconButton>
                </Tooltip>
                {canOpenFileExplorer && (
                  <Tooltip title="Open recordings folder in File Explorer">
                    <span>
                      <IconButton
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
                        <FolderOpen
                          style={{
                            width: "clamp(16px, 3vw, 20px)",
                            height: "clamp(16px, 3vw, 20px)",
                          }}
                        />
                      </IconButton>
                    </span>
                  </Tooltip>
                )}
                <Tooltip title="Live View">
                  <IconButton
                    component={Link}
                    to={`/live?camera=${camera.identifier}`}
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
                  <Tooltip title="Retry Connection">
                    <IconButton
                      data-testid="camera-retry-button"
                      disabled={retryCamera.isPending}
                      onClick={() => retryCamera.mutate(camera.identifier)}
                    >
                      <Renew
                        style={{
                          width: "clamp(16px, 3vw, 20px)",
                          height: "clamp(16px, 3vw, 20px)",
                        }}
                      />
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
                      data-testid="camera-tuning-button"
                      component={Link}
                      to={`/cameras/${camera.identifier}`}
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
              <RemoveCameraButton
                cameraIdentifier={camera.identifier}
                cameraName={camera.name}
                sourceType={camera.source_type}
              />
            </Stack>
          </CardActions>
        )}
      </Card>
    </div>
  );
}
export function CameraCard({
  camera_identifier,
  buttons = true,
  compact = false,
  onClick,
  border,
}: CameraCardProps) {
  const { connected } = useContext(ViseronContext);
  const cameraQuery = useCamera(camera_identifier, true, {
    enabled: connected,
  });
  if (!cameraQuery.data) {
    return null;
  }
  if (cameraQuery.data.failed) {
    return (
      <FailedCameraCard
        failedCamera={cameraQuery.data}
        compact={compact}
        onClick={(onClick as FailedOnClick) || undefined}
      />
    );
  }
  return (
    <SuccessCameraCard
      camera={cameraQuery.data}
      buttons={buttons}
      compact={compact}
      onClick={onClick as OnClick | undefined}
      border={border}
    />
  );
}
