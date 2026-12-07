import { Grid as GridIcon } from "@carbon/icons-react";
import Image from "@jy95/material-ui-image";
import Box from "@mui/material/Box";
import Button from "@mui/material/Button";
import Paper from "@mui/material/Paper";
import Stack from "@mui/material/Stack";
import ToggleButton from "@mui/material/ToggleButton";
import ToggleButtonGroup from "@mui/material/ToggleButtonGroup";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import {
  Suspense,
  lazy,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import screenfull from "screenfull";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import {
  getCameraSourceType,
  useSourceFilterStore,
} from "stores/SourceFilterStore";
import {
  type GridLayoutType,
  getNumericGridSlotCount,
  isNumericGridLayout,
} from "types/GridLayoutTypes";
import { useShallow } from "zustand/react/shallow";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { useFilteredCameras } from "components/camera/useCameraStore";
import SyncManager from "components/events/SyncManager";
import {
  LIVE_EDGE_DELAY,
  getSrc,
  useEventStore,
  useHlsStore,
  useReferencePlayerStore,
} from "components/events/utils";
import { CustomControls } from "components/player/CustomControls";
import CustomGridLayout from "components/player/grid/CustomGridLayout";
import { GridLayoutSelectorDialog } from "components/player/grid/GridLayoutSelectorDialog";
import { PlayerGrid } from "components/player/grid/PlayerGrid";
import { SurveillanceGridMatrix } from "components/player/grid/SurveillanceGridMatrix";
import { useVideoControls } from "components/player/hooks/useVideoControls";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import { useCamerasAll } from "lib/api/cameras";
import { useCanHover } from "lib/hooks/useCanHover";
import * as types from "lib/types";

const HlsPlayer = lazy(() => import("components/player/hlsplayer/HlsPlayer"));

const EVENTS_GRID_PRESETS: ReadonlyArray<{
  value: GridLayoutType;
  label: string;
}> = [
  { value: "auto", label: "Auto" },
  { value: "4", label: "4" },
  { value: "8", label: "8" },
  { value: "16", label: "16" },
  { value: "32", label: "32" },
  { value: "48", label: "48" },
  { value: "64", label: "64" },
];

const usePlayerCardCallbacks = (
  paperRef: React.RefObject<HTMLDivElement | null>,
) => {
  const { hlsRefs, setHlsRefsError } = useHlsStore(
    useShallow((state) => ({
      hlsRefs: state.hlsRefs,
      setHlsRefsError: state.setHlsRefsError,
    })),
  );
  const {
    isPlaying,
    setIsPlaying,
    isLive,
    isMuted,
    setIsMuted,
    playbackSpeed,
    setPlaybackSpeed,
    requestedTimestamp,
  } = useReferencePlayerStore(
    useShallow((state) => ({
      isPlaying: state.isPlaying,
      setIsPlaying: state.setIsPlaying,
      isLive: state.isLive,
      isMuted: state.isMuted,
      setIsMuted: state.setIsMuted,
      playbackSpeed: state.playbackSpeed,
      setPlaybackSpeed: state.setPlaybackSpeed,
      requestedTimestamp: state.requestedTimestamp,
    })),
  );

  const {
    controlsVisible,
    isHovering,
    isFullscreen,
    setIsFullscreen,
    showControlsTemporarily,
    handleMouseEnter,
    handleMouseMove,
    handleMouseLeave,
    handleTouchStart,
  } = useVideoControls();

  const togglePlayPause = useCallback(() => {
    setIsPlaying(!isPlaying);
    hlsRefs.forEach((player) => {
      if (player) {
        // eslint-disable-next-line @typescript-eslint/no-unused-expressions
        isPlaying
          ? player.current?.media?.pause()
          : player.current?.media
              ?.play()
              .then(() => {
                setHlsRefsError(player, null);
              })
              .catch(() => {
                // Ignore play errors
              });
      }
    });
  }, [hlsRefs, isPlaying, setHlsRefsError, setIsPlaying]);

  const handlePlayPause = useCallback(() => {
    togglePlayPause();
    showControlsTemporarily();
  }, [showControlsTemporarily, togglePlayPause]);

  const handleJumpBackward = useCallback(() => {
    hlsRefs.forEach((player) => {
      const media = player.current?.media;
      if (media) {
        media.currentTime -= 10;
      }
    });
    showControlsTemporarily();
  }, [hlsRefs, showControlsTemporarily]);

  const handleJumpForward = useCallback(() => {
    hlsRefs.forEach((player) => {
      const media = player.current?.media;
      if (media) {
        media.currentTime += 10;
      }
    });
    showControlsTemporarily();
  }, [hlsRefs, showControlsTemporarily]);

  const handleLiveClick = useCallback(() => {
    hlsRefs.forEach((player) => {
      const media = player.current?.media;
      if (media) {
        const currentTime = media.duration - LIVE_EDGE_DELAY;
        if (!Number.isNaN(currentTime)) {
          media.currentTime = currentTime;
        }
      }
    });
    showControlsTemporarily();
  }, [hlsRefs, showControlsTemporarily]);

  const handlePlaybackSpeedChange = useCallback(
    (speed: number) => {
      showControlsTemporarily();
      setPlaybackSpeed(speed);
      hlsRefs.forEach((player) => {
        const media = player.current?.media;
        if (media) {
          media.playbackRate = speed;
        }
      });
    },
    [hlsRefs, setPlaybackSpeed, showControlsTemporarily],
  );

  const handleVolumeChange = useCallback(
    (event: Event, newVolume: number | number[]) => {
      hlsRefs.forEach((player) => {
        const media = player.current?.media;
        if (media) {
          media.muted = false;
          media.volume = (newVolume as number) / 100;
        }
      });
      if ((newVolume as number) === 0) {
        setIsMuted(true);
      } else {
        setIsMuted(false);
      }
      showControlsTemporarily();
    },
    [hlsRefs, setIsMuted, showControlsTemporarily],
  );

  const handleMuteToggle = useCallback(() => {
    hlsRefs.forEach((player) => {
      const media = player.current?.media;
      if (media) {
        media.muted = !isMuted;
      }
    });
    setIsMuted(!isMuted);
    showControlsTemporarily();
  }, [hlsRefs, isMuted, setIsMuted, showControlsTemporarily]);

  const handleFullscreenToggle = useCallback(() => {
    const elem = paperRef.current;
    if (!elem) return;
    if (!isFullscreen) {
      if (screenfull.isEnabled) {
        screenfull.request(elem);
      }
    } else {
      screenfull.exit();
    }
  }, [isFullscreen, paperRef]);

  useEffect(() => {
    const cleanups: Array<() => void> = [];

    hlsRefs.forEach((player) => {
      const media = player.current?.media;
      if (!media) {
        return;
      }
      media.playbackRate = playbackSpeed;

      if (typeof media.addEventListener === "function") {
        const applyPlaybackRate = () => {
          if (media.playbackRate !== playbackSpeed) {
            media.playbackRate = playbackSpeed;
          }
        };
        media.addEventListener("loadedmetadata", applyPlaybackRate);
        media.addEventListener("play", applyPlaybackRate);
        cleanups.push(() => {
          media.removeEventListener("loadedmetadata", applyPlaybackRate);
          media.removeEventListener("play", applyPlaybackRate);
        });
      }
    });

    return () => {
      cleanups.forEach((cleanup) => cleanup());
    };
  }, [hlsRefs, playbackSpeed, requestedTimestamp]);

  useEffect(() => {
    const handleFullscreenChange = () => {
      setIsFullscreen(!!document.fullscreenElement);
    };
    document.addEventListener("fullscreenchange", handleFullscreenChange);
    return () => {
      document.removeEventListener("fullscreenchange", handleFullscreenChange);
    };
  }, [setIsFullscreen]);

  return {
    handlePlayPause,
    handleJumpBackward,
    handleJumpForward,
    handleLiveClick,
    handlePlaybackSpeedChange,
    handleVolumeChange,
    handleMuteToggle,
    handleFullscreenToggle,
    handleMouseEnter,
    handleMouseMove,
    handleMouseLeave,
    handleTouchStart,
    controlsVisible,
    isHovering,
    isPlaying,
    isLive,
    isMuted,
    isFullscreen,
    playbackSpeed,
  };
};

export function PlayerCard() {
  const theme = useTheme();
  const canHover = useCanHover();
  const paperRef: React.MutableRefObject<HTMLDivElement | null> = useRef(null);
  const gridContainerRef = useRef<HTMLDivElement | null>(null);
  const [gridLayoutDialogOpen, setGridLayoutDialogOpen] = useState(false);

  const { currentLayout, setLayout } = useGridLayoutStore();
  const numericSlotCount = getNumericGridSlotCount(currentLayout);
  const quickPresetValue =
    currentLayout === "auto" || isNumericGridLayout(currentLayout)
      ? currentLayout
      : null;

  const camerasAll = useCamerasAll();
  const sourceFilter = useSourceFilterStore((state) => state.sourceFilter);
  const { selectedEvent } = useEventStore();

  const {
    handlePlayPause,
    handleJumpBackward,
    handleJumpForward,
    handleLiveClick,
    handlePlaybackSpeedChange,
    handleVolumeChange,
    handleMuteToggle,
    handleFullscreenToggle,
    handleMouseEnter,
    handleMouseMove,
    handleMouseLeave,
    handleTouchStart,
    controlsVisible,
    isHovering,
    isPlaying,
    isLive,
    isMuted,
    isFullscreen,
    playbackSpeed,
  } = usePlayerCardCallbacks(paperRef);

  const filteredCameras = useFilteredCameras();

  const { requestedTimestamp } = useReferencePlayerStore(
    useShallow((state) => ({
      requestedTimestamp: state.requestedTimestamp,
    })),
  );

  const renderPlayer = useCallback(
    (camera: types.Camera | types.FailedCamera) => (
      <Box
        sx={{
          position: "relative",
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <Suspense
          fallback={
            <VideoPlayerPlaceholder
              aspectRatio={camera.mainstream.width / camera.mainstream.height}
            />
          }
        >
          <HlsPlayer key={camera.identifier} camera={camera} />
          <CameraNameOverlay camera_identifier={camera.identifier} />
        </Suspense>
      </Box>
    ),
    [],
  );

  const rawCamera = selectedEvent
    ? camerasAll.combinedData[selectedEvent.camera_identifier]
    : null;
  const camera =
    rawCamera && getCameraSourceType(rawCamera) === sourceFilter
      ? rawCamera
      : null;
  const src = camera && selectedEvent ? getSrc(selectedEvent) : undefined;

  const renderTimelineGrid = () => {
    if (numericSlotCount !== null) {
      return (
        <SurveillanceGridMatrix
          slotCount={numericSlotCount}
          cameras={filteredCameras}
          renderPlayer={renderPlayer}
        />
      );
    }
    if (currentLayout !== "auto") {
      return (
        <CustomGridLayout
          cameras={filteredCameras}
          containerRef={gridContainerRef}
          renderPlayer={renderPlayer}
        />
      );
    }
    return (
      <PlayerGrid
        cameras={filteredCameras}
        containerRef={gridContainerRef}
        renderPlayer={renderPlayer}
        useDoubleColumnMobile
      />
    );
  };

  return (
    <SyncManager>
      <Paper
        ref={paperRef}
        variant="outlined"
        onMouseEnter={canHover ? handleMouseEnter : undefined}
        onMouseMove={canHover ? handleMouseMove : undefined}
        onMouseLeave={handleMouseLeave}
        onTouchStart={handleTouchStart}
        sx={{
          position: "relative",
          width: "100%",
          height: "100%",
          boxSizing: "content-box",
          display: "flex",
          flexDirection: "column",
          overflow: "hidden",
        }}
      >
        {requestedTimestamp > 0 ? (
          <Box
            data-testid="events-grid-toolbar"
            sx={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 1,
              px: 1.25,
              py: 0.5,
              borderBottom: `1px solid ${theme.palette.divider}`,
              backgroundColor: theme.palette.background.paper,
              flexShrink: 0,
              zIndex: 2,
            }}
          >
            <Stack
              direction="row"
              spacing={1}
              alignItems="center"
              flexWrap="wrap"
              useFlexGap
            >
              <Typography
                variant="caption"
                sx={{
                  fontWeight: 700,
                  letterSpacing: 0.5,
                  color: "text.secondary",
                  display: { xs: "none", sm: "block" },
                }}
              >
                Grid Layout:
              </Typography>
              <ToggleButtonGroup
                size="small"
                exclusive
                value={quickPresetValue}
                onChange={(_event, nextLayout: GridLayoutType | null) => {
                  if (nextLayout !== null) {
                    setLayout(nextLayout);
                  }
                }}
                aria-label="Events grid layout presets"
              >
                {EVENTS_GRID_PRESETS.map((preset) => (
                  <ToggleButton
                    key={preset.value}
                    value={preset.value}
                    sx={{ px: 1.1, py: 0.2, fontSize: "0.75rem" }}
                  >
                    {preset.label}
                  </ToggleButton>
                ))}
              </ToggleButtonGroup>
            </Stack>
            <Button
              size="small"
              variant="outlined"
              startIcon={<GridIcon size={15} />}
              onClick={() => setGridLayoutDialogOpen(true)}
              sx={{ textTransform: "none", py: 0.25 }}
            >
              Layouts
            </Button>
          </Box>
        ) : null}
        <Box
          ref={gridContainerRef}
          sx={{
            flexGrow: 1,
            minHeight: 0,
            position: "relative",
            overflow: "hidden",
          }}
        >
          {requestedTimestamp > 0
            ? renderTimelineGrid()
            : src &&
              camera && (
                <>
                  <Image
                    src={src}
                    aspectRatio={camera.width / camera.height}
                    color={theme.palette.background.default}
                    animationDuration={1000}
                    imageStyle={{
                      objectFit: "contain",
                    }}
                  />
                  <CameraNameOverlay camera_identifier={camera.identifier} />
                </>
              )}
        </Box>
        <GridLayoutSelectorDialog
          open={gridLayoutDialogOpen}
          onClose={() => setGridLayoutDialogOpen(false)}
          cameras={filteredCameras}
        />
        <CustomControls
          isPlaying={isPlaying}
          onPlayPause={handlePlayPause}
          onJumpBackward={handleJumpBackward}
          onJumpForward={handleJumpForward}
          isVisible={controlsVisible || isHovering}
          isLive={isLive}
          onLiveClick={handleLiveClick}
          playbackSpeed={playbackSpeed}
          onPlaybackSpeedChange={handlePlaybackSpeedChange}
          onVolumeChange={handleVolumeChange}
          isMuted={isMuted}
          onMuteToggle={handleMuteToggle}
          isFullscreen={isFullscreen}
          onFullscreenToggle={handleFullscreenToggle}
        />
      </Paper>
    </SyncManager>
  );
}
