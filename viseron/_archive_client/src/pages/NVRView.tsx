import {
  ArrowLeft,
  Grid,
  Maximize,
  Minimize,
  WifiBridgeAlt,
} from "@carbon/icons-react";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import ButtonGroup from "@mui/material/ButtonGroup";
import Chip from "@mui/material/Chip";
import Container from "@mui/material/Container";
import IconButton from "@mui/material/IconButton";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import Tooltip from "@mui/material/Tooltip";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import {
  createContext,
  createRef,
  memo,
  useCallback,
  useContext,
  useMemo,
  useState,
} from "react";
import { Link as RouterLink, useParams } from "react-router-dom";
import { useShallow } from "zustand/react/shallow";

import { Loading } from "components/loading/Loading";
import { PlayerMenu } from "components/player/PlayerMenu";
import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import { GridLayoutSelectorDialog } from "components/player/grid/GridLayoutSelectorDialog";
import { SurveillanceGridMatrix } from "components/player/grid/SurveillanceGridMatrix";
import { LivePlayer } from "components/player/liveplayer/LivePlayer";
import { VideoRTC } from "components/player/liveplayer/video-rtc";
import { MjpegPlayer } from "components/player/mjpegplayer/MjpegPlayer";
import { useFullscreen } from "context/FullscreenContext";
import { useTitle } from "hooks/UseTitle";
import { useCameras, useCamerasFailed } from "lib/api/cameras";
import { useNVR } from "lib/api/nvr";
import { BASE_PATH } from "lib/api/client";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import { GridLayoutType } from "types/GridLayoutTypes";
import * as types from "lib/types";

// Context for managing menu state across players in NVR view
interface MenuContextType {
  openMenu: (
    camera: types.Camera | types.FailedCamera,
    anchorEl: HTMLElement
  ) => void;
  closeMenu: () => void;
  isMenuOpenForCamera: (camera: types.Camera | types.FailedCamera) => boolean;
  setPlayerFullscreen: (isPlayerFullscreen: boolean) => void;
  reconnectCamera: (camera: types.Camera | types.FailedCamera) => void;
  getPlayerKey: (cameraId: string) => number;
  isFullscreen: boolean;
  isPlayerFullscreen: boolean;
}

const NVRMenuContext = createContext<MenuContextType | null>(null);

const NVRCameraPlayer = memo(
  ({
    camera,
    playerRef,
  }: {
    camera: types.Camera | types.FailedCamera;
    playerRef: React.RefObject<VideoRTC | null>;
  }) => {
    const menuContext = useContext(NVRMenuContext);
    const safePlayerRef = useMemo(
      () => playerRef || createRef<VideoRTC>(),
      [playerRef]
    );

    const handleMenuOpen = useCallback(
      (event: React.MouseEvent<HTMLElement>) => {
        if (menuContext) {
          menuContext.openMenu(camera, event.currentTarget as HTMLElement);
        }
      },
      [camera, menuContext]
    );

    const isMenuOpen = menuContext?.isMenuOpenForCamera(camera) ?? false;

    const { mjpegPlayer, flipView } = usePlayerSettingsStore(
      useShallow((state) => ({
        mjpegPlayer: !camera.live_stream_available
          ? true
          : (state.mjpegPlayerMap[camera.identifier] ?? false),
        flipView: state.flipViewMap[camera.identifier] ?? false,
      }))
    );

    const playerMenuButton = useMemo(
      () => <PlayerMenu onMenuOpen={handleMenuOpen} camera={camera} />,
      [handleMenuOpen, camera]
    );

    return mjpegPlayer ? (
      <div
        key={`mjpeg-${camera.identifier}`}
        style={{ width: "100%", height: "100%" }}
        data-camera-player={camera.identifier}
      >
        <MjpegPlayer
          camera={camera}
          src={`${BASE_PATH}/${camera.identifier}/mjpeg-stream`}
          style={{ width: "100%", height: "100%", objectFit: "contain" }}
          flipView={flipView}
          isMenuOpen={isMenuOpen}
          extraButtons={playerMenuButton}
        />
      </div>
    ) : (
      <div
        key={`webrtc-${camera.identifier}`}
        style={{ width: "100%", height: "100%" }}
        data-camera-player={camera.identifier}
      >
        <LivePlayer
          camera={camera}
          playerRef={safePlayerRef}
          src={`${BASE_PATH}/live?src=${camera.identifier}`}
          style={{ width: "100%", height: "100%", objectFit: "contain" }}
          flipView={flipView}
          isMenuOpen={isMenuOpen}
          extraButtons={playerMenuButton}
        />
      </div>
    );
  }
);
NVRCameraPlayer.displayName = "NVRCameraPlayer";

export default function NVRView() {
  const { nvrId } = useParams<{ nvrId: string }>();
  const theme = useTheme();
  const isDark = theme.palette.mode === "dark";

  const { data: nvr, isLoading: isNVRLoading } = useNVR(nvrId || "");
  const { data: allCameras = {}, isPending: isCamerasLoading } = useCameras({});
  const { data: failedCameras = {} } = useCamerasFailed({});

  useTitle(nvr ? `${nvr.name} - NVR Surveillance Grid` : "NVR Grid View");

  const { isFullscreen, toggleFullscreen } = useFullscreen();
  const { currentLayout, setLayout } = useGridLayoutStore();
  const [layoutDialogOpen, setLayoutDialogOpen] = useState(false);
  const [playerKeyMap, setPlayerKeyMap] = useState<Record<string, number>>({});
  const [isPlayerFullscreen, setPlayerFullscreen] = useState(false);

  // Active numeric matrix count
  const numericCount = parseInt(currentLayout, 10);
  const defaultCount = nvr?.channel_count && [4, 8, 16, 32, 48, 64].includes(nvr.channel_count)
    ? nvr.channel_count
    : 8;
  const currentSlotCount = [4, 8, 16, 32, 48, 64].includes(numericCount)
    ? numericCount
    : defaultCount;

  // Filter cameras belonging to this NVR
  const nvrCameras = useMemo(() => {
    if (!nvr?.camera_identifiers) return {};
    const filtered: types.CamerasOrFailedCameras = {};

    for (const id of nvr.camera_identifiers) {
      if (allCameras[id]) {
        filtered[id] = allCameras[id];
      } else if (failedCameras[id]) {
        filtered[id] = failedCameras[id];
      } else {
        // Placeholder for initializing / offline channel
        const chNumber = id.match(/_ch(\d+)$/)?.[1] || id;
        filtered[id] = {
          identifier: id,
          name: `${nvr.name} - Channel ${chNumber}`,
          width: 1920,
          height: 1080,
          mainstream: { width: 1920, height: 1080 },
          live_stream_available: false,
          failed: true,
          retrying: false,
          error: "NVR Channel connecting or initializing stream...",
        };
      }
    }
    return filtered;
  }, [nvr, allCameras, failedCameras]);

  // Online cameras strictly typed as types.Cameras for layout selector
  const nvrOnlineCameras = useMemo<types.Cameras>(() => {
    if (!nvr?.camera_identifiers) return {};
    const filtered: types.Cameras = {};
    for (const id of nvr.camera_identifiers) {
      if (allCameras[id]) {
        filtered[id] = allCameras[id];
      }
    }
    return filtered;
  }, [nvr, allCameras]);

  const reconnectCamera = useCallback((camera: types.Camera | types.FailedCamera) => {
    setPlayerKeyMap((prev) => ({
      ...prev,
      [camera.identifier]: (prev[camera.identifier] || 0) + 1,
    }));
  }, []);

  const getPlayerKey = useCallback(
    (cameraId: string) => playerKeyMap[cameraId] || 0,
    [playerKeyMap]
  );

  const menuContextValue = useMemo<MenuContextType>(
    () => ({
      openMenu: () => {},
      closeMenu: () => {},
      isMenuOpenForCamera: () => false,
      setPlayerFullscreen,
      reconnectCamera,
      getPlayerKey,
      isFullscreen,
      isPlayerFullscreen,
    }),
    [isFullscreen, isPlayerFullscreen, reconnectCamera, getPlayerKey]
  );

  const renderPlayer = useCallback(
    (
      camera: types.Camera | types.FailedCamera,
      playerRef: React.RefObject<VideoRTC | null>
    ) => <NVRCameraPlayer camera={camera} playerRef={playerRef} />,
    []
  );

  if (isNVRLoading || isCamerasLoading) {
    return <Loading text="Connecting to NVR Channels..." />;
  }

  if (!nvr) {
    return (
      <Container maxWidth="md" sx={{ py: 6, textAlign: "center" }}>
        <Typography variant="h5" sx={{ fontWeight: 800, mb: 2 }}>
          NVR Device Not Found
        </Typography>
        <Typography variant="body1" color="text.secondary" sx={{ mb: 3 }}>
          The requested NVR &apos;{nvrId}&apos; does not exist or has been removed.
        </Typography>
        <Button
          variant="contained"
          component={RouterLink}
          to="/settings"
          startIcon={<ArrowLeft size={18} />}
        >
          Back to Settings
        </Button>
      </Container>
    );
  }

  const brandColor =
    nvr.brand === "cp_plus"
      ? "#f97316"
      : nvr.brand === "hikvision"
      ? "#ef4444"
      : nvr.brand === "dahua"
      ? "#3b82f6"
      : "#10b981";

  return (
    <NVRMenuContext.Provider value={menuContextValue}>
      <Container
        maxWidth={false}
        sx={{
          paddingBottom: isFullscreen ? 0 : 0.8,
          paddingX: isFullscreen ? 0 : { xs: 0.5, md: 1.5 },
          height: isFullscreen
            ? "100vh"
            : `calc(100dvh - var(--header-height, ${theme.headerHeight}px) - ${theme.headerMargin})`,
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
          maxHeight: isFullscreen
            ? "100vh"
            : `calc(100dvh - var(--header-height, ${theme.headerHeight}px) - ${theme.headerMargin})`,
        }}
      >
        {/* NVR Header Toolbar */}
        <Box
          sx={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 1,
            py: 0.8,
            px: 1.5,
            mb: 0.8,
            bgcolor: "background.paper",
            borderRadius: 2,
            border: "1px solid",
            borderColor: "divider",
            boxShadow: "0 2px 8px rgba(0,0,0,0.08)",
          }}
        >
          {/* Left: NVR Info & Back */}
          <Stack direction="row" spacing={1.5} alignItems="center">
            <IconButton
              component={RouterLink}
              to="/settings"
              size="small"
              title="Settings"
              sx={{ bgcolor: isDark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.05)" }}
            >
              <ArrowLeft size={18} />
            </IconButton>

            <Box sx={{ display: "flex", alignItems: "center", gap: 1 }}>
              <WifiBridgeAlt size={22} color={brandColor} />
              <Typography variant="subtitle1" sx={{ fontWeight: 800, lineHeight: 1.1 }}>
                {nvr.name}
              </Typography>
              <Chip
                label={nvr.brand_name || nvr.brand.toUpperCase()}
                size="small"
                sx={{
                  bgcolor: `${brandColor}20`,
                  color: brandColor,
                  fontWeight: 800,
                  fontSize: "0.72rem",
                  border: `1px solid ${brandColor}40`,
                }}
              />
              <Chip
                label={`${nvr.camera_identifiers.length} Channels`}
                size="small"
                color="primary"
                variant="outlined"
                sx={{ fontWeight: 700, fontSize: "0.72rem" }}
              />
            </Box>
          </Stack>

          {/* Right: Matrix Layout Switcher (4, 8, 16, 32, 48, 64) */}
          <Stack direction="row" spacing={1} alignItems="center">
            <Typography
              variant="caption"
              sx={{
                fontWeight: 800,
                letterSpacing: 0.8,
                color: "text.secondary",
                fontSize: 11,
                display: { xs: "none", sm: "block" },
              }}
            >
              NVR GRID:
            </Typography>

            <ButtonGroup
              size="small"
              variant="outlined"
              sx={{ bgcolor: "background.default", borderRadius: 1.5 }}
            >
              {[4, 8, 16, 32, 48, 64].map((count) => {
                const isActive = currentSlotCount === count;
                return (
                  <Button
                    key={count}
                    onClick={() => setLayout(String(count) as GridLayoutType)}
                    sx={{
                      fontWeight: isActive ? 800 : 500,
                      fontSize: 11,
                      px: { xs: 0.8, sm: 1.2 },
                      minWidth: { xs: 28, sm: 36 },
                      bgcolor: isActive ? "primary.main" : "transparent",
                      color: isActive ? "#ffffff !important" : "text.secondary",
                      "&:hover": {
                        bgcolor: isActive ? "primary.dark" : "action.hover",
                      },
                    }}
                  >
                    {count}
                  </Button>
                );
              })}
            </ButtonGroup>

            {/* Custom Layout Dialog Toggle */}
            <Tooltip title="Custom Multi-Camera Layouts (1+5, 1+7, 2+8, etc.)">
              <IconButton
                size="small"
                onClick={() => setLayoutDialogOpen(true)}
                sx={{
                  borderRadius: 1.5,
                  border: "1px solid",
                  borderColor: "divider",
                  color: "primary.main",
                }}
              >
                <Grid size={18} />
              </IconButton>
            </Tooltip>

            {/* Fullscreen Button */}
            <Tooltip title={isFullscreen ? "Exit Fullscreen" : "Fullscreen Matrix"}>
              <IconButton
                size="small"
                onClick={() => toggleFullscreen()}
                sx={{
                  borderRadius: 1.5,
                  border: "1px solid",
                  borderColor: "divider",
                  color: isFullscreen ? "warning.main" : "text.secondary",
                }}
              >
                {isFullscreen ? <Minimize size={18} /> : <Maximize size={18} />}
              </IconButton>
            </Tooltip>
          </Stack>
        </Box>

        {/* Matrix Grid Window */}
        <Paper
          variant="outlined"
          sx={{
            width: "100%",
            flex: 1,
            display: "flex",
            flexDirection: "column",
            overflow: "hidden",
            maxHeight: "100%",
            borderRadius: 2,
            bgcolor: "background.default",
            border: "1px solid",
            borderColor: "divider",
          }}
        >
          <Box
            sx={{
              flexGrow: 1,
              position: "relative",
              overflow: "hidden",
              maxHeight: "100%",
            }}
          >
            <SurveillanceGridMatrix
              slotCount={currentSlotCount}
              cameras={nvrCameras}
              renderPlayer={renderPlayer}
              onAddCamera={() => {}}
            />
          </Box>
        </Paper>

        {/* Custom Layout Dialog */}
        <GridLayoutSelectorDialog
          open={layoutDialogOpen}
          onClose={() => setLayoutDialogOpen(false)}
          cameras={nvrOnlineCameras}
        />
      </Container>
    </NVRMenuContext.Provider>
  );
}
