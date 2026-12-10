import { VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import Cookies from "js-cookie";
import React, { useEffect, useRef, useState } from "react";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CustomControls } from "components/player/CustomControls.js";
import { ZoomPanOverlay } from "components/player/ZoomPanOverlay";
import { useZoomPan } from "components/player/hooks/useZoomPan";
import { useLivePlayerControls } from "components/player/liveplayer/useLivePlayerControls";
import { VideoRTC } from "components/player/liveplayer/video-rtc.js";
import "components/player/liveplayer/video-stream.js";
import { BASE_PATH } from "lib/api/client";
import { useCanHover } from "lib/hooks/useCanHover";
import * as types from "lib/types";

export function findLiveVideoElement(
  container: ParentNode | null,
): HTMLVideoElement | null {
  if (!container) {
    return null;
  }
  if (
    typeof HTMLVideoElement !== "undefined" &&
    container instanceof HTMLVideoElement
  ) {
    return container;
  }
  const directVideo = container.querySelector("video");
  if (directVideo) {
    return directVideo;
  }
  const elements = Array.from(container.querySelectorAll("*"));
  for (let i = 0; i < elements.length; i += 1) {
    const shadow = elements[i]?.shadowRoot;
    if (shadow) {
      const shadowVideo = findLiveVideoElement(shadow);
      if (shadowVideo) {
        return shadowVideo;
      }
    }
  }
  return null;
}

export function captureVideoFrameJpeg(
  video: HTMLVideoElement,
  maxWidth = 640,
  quality = 0.82,
): Promise<Blob | null> {
  if (
    !video ||
    video.readyState < 2 ||
    video.videoWidth <= 0 ||
    video.videoHeight <= 0
  ) {
    return Promise.resolve(null);
  }
  const scale =
    maxWidth > 0 && video.videoWidth > maxWidth
      ? maxWidth / video.videoWidth
      : 1;
  const targetWidth = Math.max(1, Math.round(video.videoWidth * scale));
  const targetHeight = Math.max(1, Math.round(video.videoHeight * scale));

  try {
    const canvas = document.createElement("canvas");
    canvas.width = targetWidth;
    canvas.height = targetHeight;
    const ctx = canvas.getContext("2d");
    if (!ctx) {
      return Promise.resolve(null);
    }
    ctx.drawImage(video, 0, 0, targetWidth, targetHeight);
    if (typeof canvas.toBlob !== "function") {
      return Promise.resolve(null);
    }
    return new Promise<Blob | null>((resolve) => {
      try {
        canvas.toBlob((blob) => resolve(blob), "image/jpeg", quality);
      } catch {
        resolve(null);
      }
    });
  } catch {
    return Promise.resolve(null);
  }
}

export async function uploadCachedSnapshot(
  cameraIdentifier: string,
  blob: Blob,
  apiBaseUrl = BASE_PATH,
): Promise<boolean> {
  if (!cameraIdentifier || !blob || blob.size === 0) {
    return false;
  }
  const normalizedBase = apiBaseUrl ? apiBaseUrl.replace(/\/+$/, "") : "";
  const url = `${normalizedBase}/api/v1/camera/${encodeURIComponent(
    cameraIdentifier,
  )}/snapshot/cache`;
  const headers: Record<string, string> = {
    "Content-Type": "image/jpeg",
    "X-Requested-With": "XMLHttpRequest",
  };
  const xsrfToken = Cookies.get("_xsrf");
  if (xsrfToken) {
    headers["X-Xsrftoken"] = xsrfToken;
  }
  try {
    const response = await fetch(url, {
      method: "POST",
      credentials: "include",
      headers,
      body: blob,
    });
    return response.ok;
  } catch {
    return false;
  }
}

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
        ["rtc", "mse", "hls", "mp4", "mjpeg"].includes(
          statusValue.toLowerCase(),
        ) ||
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
  const lastUploadRef = useRef<number>(0);
  const hasRenderedPlaybackRef = useRef<boolean>(false);
  const theme = useTheme();
  const canHover = useCanHover();

  const {
    status: playerStatus,
    hasError,
    isLoading,
  } = usePlayerStatus(elementRef);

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
  } = useLivePlayerControls(elementRef, camera, onPlayerFullscreenChange);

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

  const cameraConnected = camera.failed || (camera as types.Camera).connected;
  const canCaptureSnapshot = Boolean(
    cameraConnected && !hasError && !isLoading,
  );

  useEffect(() => {
    if (!canCaptureSnapshot) {
      return undefined;
    }
    hasRenderedPlaybackRef.current = true;
    let cancelled = false;
    const timer = setTimeout(() => {
      if (cancelled) {
        return;
      }
      const video = findLiveVideoElement(containerRef.current);
      if (!video) {
        return;
      }
      captureVideoFrameJpeg(video, 640, 0.82)
        .then((blob) => {
          if (cancelled || !blob) {
            return false;
          }
          return uploadCachedSnapshot(camera.identifier, blob).then((ok) => {
            if (ok) {
              lastUploadRef.current = Date.now();
            }
            return ok;
          });
        })
        .catch(() => {});
    }, 600);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [camera.identifier, canCaptureSnapshot, src]);

  useEffect(() => {
    const containerEl = containerRef.current;
    const camId = camera.identifier;
    return () => {
      if (!hasRenderedPlaybackRef.current) {
        return;
      }
      const elapsed = Date.now() - lastUploadRef.current;
      if (lastUploadRef.current !== 0 && elapsed < 3000) {
        return;
      }
      const video = findLiveVideoElement(containerEl);
      if (!video) {
        return;
      }
      captureVideoFrameJpeg(video, 640, 0.82)
        .then((blob) => {
          if (!blob) {
            return false;
          }
          lastUploadRef.current = Date.now();
          return uploadCachedSnapshot(camId, blob);
        })
        .catch(() => {});
    };
  }, [camera.identifier]);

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
                {playerStatus ||
                  (!(camera as types.Camera).connected
                    ? "Camera Disconnected"
                    : "No Video Signal")}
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
    </div>
  );
}
