import Image from "@jy95/material-ui-image";
import Box from "@mui/material/Box";
import Paper from "@mui/material/Paper";
import { useTheme } from "@mui/material/styles";
import { Suspense, lazy, useCallback, useEffect, useRef } from "react";
import screenfull from "screenfull";
import {
  getCameraSourceType,
  useSourceFilterStore,
} from "stores/SourceFilterStore";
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
import { useVideoControls } from "components/player/hooks/useVideoControls";
import VideoPlayerPlaceholder from "components/player/videoplayer/VideoPlayerPlaceholder";
import { useCamerasAll } from "lib/api/cameras";
import { useCanHover } from "lib/hooks/useCanHover";
import * as types from "lib/types";

const HlsPlayer = lazy(() => import("components/player/hlsplayer/HlsPlayer"));

function getAutoGridDimensions(count: number): { cols: number; rows: number } {
  if (count <= 1) {
    return { cols: 1, rows: 1 };
  }
  if (count === 2) {
    return { cols: 2, rows: 1 };
  }
  if (count <= 4) {
    return { cols: 2, rows: 2 };
  }
  if (count <= 6) {
    return { cols: 3, rows: 2 };
  }
  if (count <= 9) {
    return { cols: 3, rows: 3 };
  }
  const cols = Math.ceil(Math.sqrt(count));
  const rows = Math.ceil(count / cols);
  return { cols, rows };
}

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
  const cameraList = Object.values(filteredCameras);
  const { cols, rows } = getAutoGridDimensions(cameraList.length);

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

  const renderTimelineGrid = () => (
    <Box
      data-testid="events-auto-grid"
      data-camera-count={cameraList.length}
      data-columns={cols}
      sx={{
        display: "grid",
        gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
        gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))`,
        width: "100%",
        height: "100%",
        gap: 0.5,
        p: 0.5,
        boxSizing: "border-box",
      }}
    >
      {cameraList.map((cam) => (
        <Box
          key={cam.identifier}
          data-testid={`events-grid-camera-${cam.identifier}`}
          sx={{
            position: "relative",
            width: "100%",
            height: "100%",
            minWidth: 0,
            minHeight: 0,
            overflow: "hidden",
            borderRadius: 0.5,
            backgroundColor: theme.palette.background.default,
          }}
        >
          {renderPlayer(cam)}
        </Box>
      ))}
    </Box>
  );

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
        <Box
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
