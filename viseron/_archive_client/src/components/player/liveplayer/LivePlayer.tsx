import { VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import Typography from "@mui/material/Typography";
import { useTheme } from "@mui/material/styles";
import React, { useCallback, useEffect, useRef, useState } from "react";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CustomControls } from "components/player/CustomControls.js";
import { ZoomPanOverlay } from "components/player/ZoomPanOverlay";
import { useZoomPan } from "components/player/hooks/useZoomPan";
import { ManualRecordDialog } from "components/player/liveplayer/ManualRecordDialog";
import { useLivePlayerControls } from "components/player/liveplayer/useLivePlayerControls";
import { VideoRTC } from "components/player/liveplayer/video-rtc.js";
import "components/player/liveplayer/video-stream.js";
import { useCameraRestart } from "lib/api/camera";
import { useCanHover } from "lib/hooks/useCanHover";
import * as types from "lib/types";

const usePlayerStatus = (playerRef: React.RefObject<VideoRTC | null>) => {
  const [status, setStatus] = useState<string>("");
  const [hasError, setHasError] = useState<boolean>(false);
  const [isLoading, setIsLoading] = useState<boolean>(true);

  useEffect(() => {
    const handleStatus = (e: Event) => {
      const customEvent = e as CustomEvent;
      const statusValue = customEvent.detail?.value || "";

      // Ignore "Loading" status text - we show spinner instead
      if (statusValue.toLowerCase() === "loading") {
        return;
      }

      setStatus(statusValue);

      // Check if status indicates an error
      const isError =
        statusValue.toLowerCase().includes("error") ||
        statusValue.toLowerCase().includes("failed") ||
        statusValue.toLowerCase().includes("disconnect");
      setHasError(isError);

      // Check if status indicates loading is complete
      if (
        statusValue.toLowerCase().includes("connected") ||
        statusValue.toLowerCase().includes("playing") ||
        isError
      ) {
        setIsLoading(false);
      }
    };
    const videoElement = playerRef.current;
    videoElement?.addEventListener("status", handleStatus);

    // Also listen for error events directly on the video element
    const handleError = () => {
      setHasError(true);
      setStatus("Connection failed");
      setIsLoading(false);
    };

    const handleLoadStart = () => setIsLoading(true);
    const handleCanPlay = () => setIsLoading(false);
    const handleLoadedData = () => setIsLoading(false);

    if (videoElement?.video) {
      videoElement.video.addEventListener("error", handleError);
      videoElement.video.addEventListener("loadstart", handleLoadStart);
      videoElement.video.addEventListener("canplay", handleCanPlay);
      videoElement.video.addEventListener("loadeddata", handleLoadedData);
    }

    return () => {
      videoElement?.removeEventListener("status", handleStatus);
      if (videoElement?.video) {
        videoElement.video.removeEventListener("error", handleError);
        videoElement.video.removeEventListener("loadstart", handleLoadStart);
        videoElement.video.removeEventListener("canplay", handleCanPlay);
        videoElement.video.removeEventListener("loadeddata", handleLoadedData);
      }
    };
  }, [playerRef]);

  return { status, hasError, isLoading };
};

interface LivePlayerProps extends React.HTMLAttributes<HTMLElement> {
  camera: types.Camera | types.FailedCamera;
  src: string;
  style?: React.CSSProperties;
  playerRef?: React.RefObject<VideoRTC | null>;
  extraButtons?: React.ReactNode;
  isMenuOpen?: boolean;
  flipView?: boolean;
  onPlayerFullscreenChange?: (isFullscreen: boolean) => void;
}

export function LivePlayer({
  camera,
  src,
  style,
  playerRef,
  extraButtons,
  isMenuOpen = false,
  flipView = false,
  onPlayerFullscreenChange,
}: LivePlayerProps) {
  const _elementRef = useRef<VideoRTC>(null);
  const elementRef = playerRef || _elementRef;
  const containerRef = useRef<HTMLDivElement>(null);
  const theme = useTheme();
  const canHover = useCanHover();
  const cameraRestart = useCameraRestart();

  const {
    status: playerStatus,
    hasError,
    isLoading,
  } = usePlayerStatus(elementRef);

  const isRecording = Boolean(
    !camera.failed && (camera as types.Camera).is_manual_recording,
  );
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [previewDialogData, setPreviewDialogData] = useState<any | null>(null);

  useEffect(() => {
    let interval: ReturnType<typeof setInterval> | null = null;
    if (isRecording) {
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setRecordSeconds(0);
      interval = setInterval(() => {
        setRecordSeconds((prev) => prev + 1);
      }, 1000);
    } else {
      setRecordSeconds(0);
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [isRecording]);

  const formatTimer = (totalSeconds: number) => {
    const mins = Math.floor(totalSeconds / 60);
    const secs = totalSeconds % 60;
    return `${mins.toString().padStart(2, "0")}:${secs.toString().padStart(2, "0")}`;
  };

  const handleRecordingStopped = useCallback((data: any) => {
    const rec = data?.response || data;
    if (rec && rec.recording_id) {
      setPreviewDialogData(rec);
    }
  }, []);

  const {
    handlePlayPause,
    handleVolumeChange,
    handleMuteToggle,
    handleFullscreenToggle,
    handlePictureInPictureToggle,
    isPictureInPictureSupported,
    handleMouseEnter,
    handleMouseMove,
    handleMouseLeave,
    handleTouchStart,
    handleManualRecording,
    manualRecordingLoading,
    controlsVisible,
    isPlaying,
    isHovering,
    isMuted,
    isFullscreen,
    isPictureInPicture,
  } = useLivePlayerControls(
    elementRef,
    camera,
    onPlayerFullscreenChange,
    handleRecordingStopped,
  );

  // Disable zoom/pan when loading, camera is disconnected and still loading or has error
  const isZoomPanDisabled: boolean = Boolean(
    isLoading ||
    (!camera.failed && !(camera as types.Camera).connected) ||
    hasError,
  );

  const {
    transformStyle,
    handleMouseDown,
    resetTransform,
    scale,
    translateX,
    translateY,
    cursor,
  } = useZoomPan(containerRef, {
    minScale: 1.0,
    maxScale: 5,
    zoomSpeed: 0.2,
    disabled: isZoomPanDisabled,
  });

  useEffect(() => {
    if (elementRef.current) {
      elementRef.current.src = src;
      elementRef.current.controls = false; // Always hide native controls
    }
  }, [elementRef, src]);

  return (
    <div
      ref={containerRef}
      style={{
        position: isFullscreen ? "fixed" : "relative",
        top: isFullscreen ? 0 : "auto",
        right: isFullscreen ? 0 : "auto",
        bottom: isFullscreen ? 0 : "auto",
        left: isFullscreen ? 0 : "auto",
        width: isFullscreen ? "auto" : "100%",
        height: isFullscreen ? "auto" : "100%",
        zIndex: isFullscreen ? 8000 : "auto",
        backgroundColor: isFullscreen
          ? theme.palette.background.default
          : "transparent",
        overflow: "hidden",
        touchAction: isFullscreen ? "none" : "auto",
        cursor: isZoomPanDisabled ? "default" : cursor,
      }}
      onMouseEnter={canHover ? handleMouseEnter : undefined}
      onMouseMove={canHover ? handleMouseMove : undefined}
      onMouseLeave={handleMouseLeave}
      onTouchStart={handleTouchStart}
      onMouseDown={isZoomPanDisabled ? undefined : handleMouseDown}
      onDoubleClick={isZoomPanDisabled ? undefined : resetTransform}
      role="button"
      tabIndex={0}
      aria-label={
        isZoomPanDisabled
          ? "Video player"
          : "Video player - scroll to zoom, drag to pan, double-click to reset"
      }
      onKeyDown={
        isZoomPanDisabled
          ? undefined
          : (e) => {
              if (e.key === "Enter" || e.key === " ") {
                resetTransform();
              }
            }
      }
    >
      <CustomControls
        onPlayPause={handlePlayPause}
        onVolumeChange={handleVolumeChange}
        onMuteToggle={handleMuteToggle}
        isVisible={controlsVisible || isHovering || isMenuOpen}
        isPlaying={isPlaying}
        isMuted={isMuted}
        isFullscreen={isFullscreen}
        onFullscreenToggle={handleFullscreenToggle}
        isFullscreenSupported
        onPictureInPictureToggle={handlePictureInPictureToggle}
        isPictureInPictureSupported={isPictureInPictureSupported}
        onManualRecording={camera.failed ? undefined : handleManualRecording}
        isRecording={camera.failed ? undefined : camera.is_manual_recording}
        manualRecordingLoading={manualRecordingLoading}
        onRetry={() =>
          cameraRestart.mutate({ cameraIdentifier: camera.identifier })
        }
        retryLoading={cameraRestart.isPending}
        extraButtons={extraButtons}
      />
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          overflow: "hidden",
          ...(!isZoomPanDisabled ? transformStyle : {}),
        }}
      >
        {/* Show placeholder when camera is disconnected (but NOT when in PiP mode) */}
        {!camera.failed &&
          !(camera as types.Camera).connected &&
          !isPictureInPicture && (
            <Box
              sx={{
                width: "100%",
                height: "100%",
                backgroundColor: theme.palette.background.default,
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                justifyContent: "center",
                minHeight: 200,
                gap: 2,
              }}
            >
              <VideoOff
                size={48}
                style={{
                  color: theme.palette.text.secondary,
                  opacity: 0.5,
                }}
              />
              <Box
                sx={{
                  color: theme.palette.text.secondary,
                  textAlign: "center",
                  fontSize: "0.875rem",
                  opacity: 0.7,
                  maxWidth: "80%",
                  wordBreak: "break-word",
                }}
              >
                {camera.failed && (camera as types.FailedCamera).error
                  ? `Camera unavailable: ${(camera as types.FailedCamera).error}`
                  : !(camera as types.Camera).connected
                    ? "Camera is offline or unreachable — check power, Wi-Fi/LAN, or credentials, then click Retry."
                    : playerStatus ||
                      "Live stream unavailable — check camera connection and click Retry."}
              </Box>
            </Box>
          )}

        {/* Always render video-stream element, but hide it visually when camera is disconnected */}
        <video-stream
          ref={elementRef}
          style={{
            ...style,
            userSelect: "none",
            pointerEvents: "none",
            transform: flipView ? "rotate(180deg)" : "none",
            transition: "transform 0.3s ease-in-out",
            // Hide video element when camera is disconnected (but keep it in DOM)
            display:
              !camera.failed && !(camera as types.Camera).connected
                ? "none"
                : "block",
          }}
        />

        {/* Show PiP overlay when in Picture-in-Picture mode */}
        {isPictureInPicture && (
          <Box
            sx={{
              position: "absolute",
              top: 0,
              left: 0,
              right: 0,
              bottom: 0,
              backgroundColor: theme.palette.background.default,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              justifyContent: "center",
              gap: 2,
              zIndex: 2,
            }}
          >
            <VideoOff
              size={48}
              style={{
                color: theme.palette.text.secondary,
                opacity: 0.5,
              }}
            />
            <Box
              sx={{
                color: theme.palette.text.secondary,
                textAlign: "center",
                fontSize: "0.875rem",
                opacity: 0.7,
                maxWidth: "80%",
                wordBreak: "break-word",
              }}
            >
              Playing in Picture-in-Picture
            </Box>
          </Box>
        )}

        {/* Show loading indicator */}
        {isLoading &&
          !isPictureInPicture &&
          (camera.failed || (camera as types.Camera).connected) && (
            <Box
              sx={{
                position: "absolute",
                top: 0,
                left: 0,
                right: 0,
                bottom: 0,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                backgroundColor: "rgba(0, 0, 0, 0.3)",
                zIndex: 1,
                pointerEvents: "none",
              }}
            >
              <CircularProgress enableTrackSlot />
            </Box>
          )}
      </div>
      <CameraNameOverlay
        camera_identifier={camera.identifier}
        extraStatusText={
          isPictureInPicture ? "Picture-in-Picture Mode" : playerStatus
        }
      />
      <ZoomPanOverlay
        scale={scale}
        translateX={translateX}
        translateY={translateY}
        isVisible={
          !isZoomPanDisabled && (controlsVisible || isHovering || isMenuOpen)
        }
      />
      {/* Live Manual Recording Indicator & Timer */}
      {isRecording && (
        <Box
          sx={{
            position: "absolute",
            top: 14,
            right: 14,
            zIndex: 850,
            display: "flex",
            alignItems: "center",
            gap: 1,
            backgroundColor: "rgba(0, 0, 0, 0.78)",
            backdropFilter: "blur(6px)",
            border: "1px solid rgba(239, 68, 68, 0.7)",
            borderRadius: "20px",
            px: 1.5,
            py: 0.5,
            boxShadow: "0 2px 10px rgba(0,0,0,0.6)",
            pointerEvents: "none",
          }}
        >
          <Box
            sx={{
              width: 10,
              height: 10,
              borderRadius: "50%",
              backgroundColor: "#ef4444",
              boxShadow: "0 0 8px #ef4444",
              animation: "recPulse 1.2s infinite ease-in-out",
              "@keyframes recPulse": {
                "0%": { opacity: 1, transform: "scale(1)" },
                "50%": { opacity: 0.3, transform: "scale(0.85)" },
                "100%": { opacity: 1, transform: "scale(1)" },
              },
            }}
          />
          <Typography
            variant="caption"
            sx={{
              color: "#ffffff",
              fontWeight: 800,
              letterSpacing: "0.08em",
              fontSize: "0.75rem",
            }}
          >
            REC
          </Typography>
          <Typography
            variant="caption"
            sx={{
              color: "#fca5a5",
              fontWeight: 700,
              fontFamily: "monospace",
              fontSize: "0.85rem",
            }}
          >
            {formatTimer(recordSeconds)}
          </Typography>
        </Box>
      )}

      {/* Manual Recording Stop Preview Modal */}
      {previewDialogData && (
        <ManualRecordDialog
          open={Boolean(previewDialogData)}
          camera={camera}
          recordingData={previewDialogData}
          onClose={() => setPreviewDialogData(null)}
        />
      )}
    </div>
  );
}
