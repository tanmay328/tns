import { VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import React, { useCallback, useMemo, useRef, useState } from "react";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CustomControls } from "components/player/CustomControls.js";
import {
  LIVE_BACKEND_RETRY_DELAYS_MS,
  LIVE_STREAM_RETRY_DELAYS_MS,
  LiveUnavailableOverlay,
  useStreamAutoRetry,
} from "components/player/LiveUnavailableOverlay";
import { ZoomPanOverlay } from "components/player/ZoomPanOverlay";
import { useAdaptiveObjectFit } from "components/player/hooks/useAdaptiveObjectFit";
import { useZoomPan } from "components/player/hooks/useZoomPan";
import { useMjpegPlayerControls } from "components/player/mjpegplayer/useMjpegPlayerControls";
import { useMjpegStreamMultipart } from "components/player/mjpegplayer/useMjpegStreamMultipart";
import { TripwireSnapshotOverlay } from "components/player/liveplayer/TripwireSnapshotOverlay";
import { useCanHover } from "lib/hooks/useCanHover";
import * as types from "lib/types";

interface MjpegPlayerProps extends React.HTMLAttributes<HTMLElement> {
  camera: types.Camera | types.FailedCamera;
  src: string;
  style?: React.CSSProperties;
  extraButtons?: React.ReactNode;
  drawObjects?: boolean;
  drawMotion?: boolean;
  drawObjectMask?: boolean;
  drawMotionMask?: boolean;
  drawZones?: boolean;
  drawPostProcessorMask?: boolean;
  isMenuOpen?: boolean;
  flipView?: boolean;
  onPlayerFullscreenChange?: (isFullscreen: boolean) => void;
  onRetry?: () => void;
  onAutoRetry?: () => void;
  retrying?: boolean;
  tripwirePopups?: boolean;
}

export function MjpegPlayer({
  camera,
  src,
  style,
  extraButtons,
  drawObjects = false,
  drawMotion = false,
  drawObjectMask = false,
  drawMotionMask = false,
  drawZones = false,
  drawPostProcessorMask = false,
  isMenuOpen = false,
  flipView = false,
  onPlayerFullscreenChange,
  onRetry,
  onAutoRetry,
  retrying = false,
  tripwirePopups = false,
}: MjpegPlayerProps) {
  const theme = useTheme();
  const canHover = useCanHover();
  const imgRef = useRef<HTMLImageElement>(null);
  const imageFit = useAdaptiveObjectFit(imgRef);
  const containerRef = useRef<HTMLDivElement>(null);

  const {
    controlsVisible,
    isHovering,
    isFullscreen,
    isPictureInPicture,
    handleFullscreenToggle,
    handlePictureInPictureToggle,
    isPictureInPictureSupported,
    handleMouseEnter,
    handleMouseMove,
    handleMouseLeave,
    handleTouchStart,
    handleManualRecording,
    manualRecordingLoading,
  } = useMjpegPlayerControls(containerRef, camera, onPlayerFullscreenChange);

  const streamUrl = useMemo(() => {
    let url = src;
    const params = [];
    if (drawObjects) params.push("draw_objects=1");
    if (drawMotion) params.push("draw_motion=1");
    if (drawObjectMask) params.push("draw_object_mask=1");
    if (drawMotionMask) params.push("draw_motion_mask=1");
    if (drawZones) params.push("draw_zones=1");
    if (drawPostProcessorMask) params.push("draw_post_processor_mask=1");
    if (params.length) {
      url += (url.includes("?") ? "&" : "?") + params.join("&");
    }
    return url;
  }, [
    src,
    drawObjects,
    drawMotion,
    drawObjectMask,
    drawMotionMask,
    drawZones,
    drawPostProcessorMask,
  ]);

  const [streamRetryCount, setStreamRetryCount] = useState(0);

  const { error, isLoading } = useMjpegStreamMultipart(
    imgRef,
    streamUrl,
    streamRetryCount,
  );

  const cameraConnected = camera.failed || (camera as types.Camera).connected;
  const isCameraOff = !camera.failed && !(camera as types.Camera).is_on;
  const isDisconnected = !camera.failed && !cameraConnected && !isCameraOff;
  const hasStreamError = Boolean(error);
  const isUnavailable = Boolean(
    isCameraOff || camera.failed || isDisconnected || hasStreamError,
  );

  const handleManualRetry = useCallback(() => {
    setStreamRetryCount((c) => c + 1);
    onRetry?.();
  }, [onRetry]);

  const handleAutoStreamRetry = useCallback(() => {
    setStreamRetryCount((c) => c + 1);
  }, []);

  const handleAutoBackendRetry = useCallback(() => {
    setStreamRetryCount((c) => c + 1);
    onAutoRetry?.();
  }, [onAutoRetry]);

  const streamAutoRetryActive = Boolean(
    cameraConnected &&
    !camera.failed &&
    !isCameraOff &&
    hasStreamError &&
    !isPictureInPicture,
  );
  const backendAutoRetryActive = Boolean(
    (isDisconnected || camera.failed) &&
    !isCameraOff &&
    !isPictureInPicture &&
    onAutoRetry,
  );

  useStreamAutoRetry({
    active: streamAutoRetryActive,
    delaysMs: LIVE_STREAM_RETRY_DELAYS_MS,
    onRetry: handleAutoStreamRetry,
  });

  useStreamAutoRetry({
    active: backendAutoRetryActive,
    delaysMs: LIVE_BACKEND_RETRY_DELAYS_MS,
    onRetry: handleAutoBackendRetry,
  });

  // Disable zoom/pan when loading, camera is disconnected and still loading or has error
  const isZoomPanDisabled: boolean = Boolean(
    isLoading ||
    (!camera.failed && !(camera as types.Camera).connected) ||
    !!error,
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
        ...style,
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
        isVisible={controlsVisible || isHovering || isMenuOpen}
        isFullscreen={isFullscreen}
        onFullscreenToggle={handleFullscreenToggle}
        isFullscreenSupported
        onPictureInPictureToggle={handlePictureInPictureToggle}
        isPictureInPictureSupported={isPictureInPictureSupported}
        onManualRecording={camera.failed ? undefined : handleManualRecording}
        isRecording={camera.failed ? undefined : camera.is_manual_recording}
        manualRecordingLoading={manualRecordingLoading}
        onRetry={handleManualRetry}
        retrying={retrying}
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
        {/* Show unavailable / retry overlay whenever disconnected, failed, off, or errored */}
        {isUnavailable && !isPictureInPicture && (
          <LiveUnavailableOverlay
            isCameraOff={isCameraOff}
            isCameraFailed={Boolean(camera.failed)}
            isDisconnected={isDisconnected}
            rawStatus={
              camera.failed ? (camera as types.FailedCamera).error : error
            }
            retrying={retrying}
            autoRetrying={streamAutoRetryActive || backendAutoRetryActive}
            onRetry={handleManualRetry}
          />
        )}

        {/* Always render img element, but hide it visually while unavailable */}
        <img
          ref={imgRef}
          alt="MJPEG Stream"
          style={{
            width: "100%",
            height: "100%",
            objectFit: imageFit,
            backgroundColor: "#000000",
            userSelect: "none",
            pointerEvents: "none",
            transform: flipView ? "rotate(180deg)" : "none",
            transition: "transform 0.3s ease-in-out",
            display: isUnavailable ? "none" : "block",
          }}
          draggable={false}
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
        {isLoading && !isPictureInPicture && !isUnavailable && (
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
        hideRecordingStatus
        extraStatusText={
          isPictureInPicture
            ? "Picture-in-Picture Mode"
            : error || "MJPEG Stream"
        }
      />
      {tripwirePopups && !camera.failed && (
        <TripwireSnapshotOverlay cameraIdentifier={camera.identifier} />
      )}
      <ZoomPanOverlay
        scale={scale}
        translateX={translateX}
        translateY={translateY}
        isVisible={
          !isZoomPanDisabled && (controlsVisible || isHovering || isMenuOpen)
        }
      />
    </div>
  );
}
