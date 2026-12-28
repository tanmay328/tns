import { VideoOff } from "@carbon/icons-react";
import Box from "@mui/material/Box";
import CircularProgress from "@mui/material/CircularProgress";
import { useTheme } from "@mui/material/styles";
import React, { useCallback, useEffect, useRef, useState } from "react";

import { CameraNameOverlay } from "components/camera/CameraNameOverlay";
import { CustomControls } from "components/player/CustomControls.js";
import {
  LIVE_BACKEND_RETRY_DELAYS_MS,
  LIVE_STREAM_RETRY_DELAYS_MS,
  LiveUnavailableOverlay,
  useStreamAutoRetry,
} from "components/player/LiveUnavailableOverlay";
import { ZoomPanOverlay } from "components/player/ZoomPanOverlay";
import { useZoomPan } from "components/player/hooks/useZoomPan";
import { TripwireSnapshotOverlay } from "components/player/liveplayer/TripwireSnapshotOverlay";
import { useLivePlayerControls } from "components/player/liveplayer/useLivePlayerControls";
import { VideoRTC } from "components/player/liveplayer/video-rtc.js";
import "components/player/liveplayer/video-stream.js";
import { usePermissions } from "hooks/usePermissions";
import { useSavePicture } from "lib/api/camera";
import { viseronAPI } from "lib/api/client";
import { useRecordingProblem } from "lib/api/recordingQuality";
import { useCanHover } from "lib/hooks/useCanHover";
import { useHdTile } from "lib/hooks/useHdTile";
import { PERMISSIONS } from "lib/permissions";
import {
  type LiveStreamQualityMode,
  type LiveStreamTier,
  SAFE_HD_TILES,
  isCodecMismatchError,
  isLiveSrcIncompatible,
  markLiveSrcIncompatible,
  resolveLiveStreamMedia,
} from "lib/streamUtils";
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
  /** Shape of the real picture; sub streams are often squeezed. */
  aspectRatio = 0,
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
  const targetHeight = Math.max(1, Math.round(video.videoHeight * scale));
  const targetWidth = Math.max(
    1,
    Math.round(
      aspectRatio > 0 ? targetHeight * aspectRatio : video.videoWidth * scale,
    ),
  );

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

// Goes through viseronAPI so the auth header, XSRF header and 401 recovery
// apply; a bare fetch carries no Authorization and is always refused.
export async function uploadCachedSnapshot(
  cameraIdentifier: string,
  blob: Blob,
): Promise<boolean> {
  if (!cameraIdentifier || !blob || blob.size === 0) {
    return false;
  }
  try {
    await viseronAPI.post(
      `/camera/${encodeURIComponent(cameraIdentifier)}/snapshot/cache`,
      blob,
      { headers: { "Content-Type": "image/jpeg" } },
    );
    return true;
  } catch {
    return false;
  }
}

const usePlayerStatus = (
  playerRef: React.RefObject<VideoRTC | null>,
  effectiveSrc: string,
) => {
  const [statusEntry, setStatusEntry] = useState<{
    src: string;
    value: string;
  }>({ src: effectiveSrc, value: "" });
  const [errorSrc, setErrorSrc] = useState<string | null>(null);
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);

  useEffect(() => {
    const videoElement = playerRef.current;
    if (!videoElement) {
      return undefined;
    }

    let attachedVideo: HTMLVideoElement | null = null;

    const handleError = () => {
      // Ignore synthetic media error events when video src was cleared during switch/teardown
      if (
        attachedVideo &&
        !attachedVideo.getAttribute("src") &&
        !attachedVideo.srcObject
      ) {
        return;
      }
      setErrorSrc(effectiveSrc);
      setStatusEntry({ src: effectiveSrc, value: "Connection failed" });
      setLoadedSrc(effectiveSrc);
    };

    const handleLoadStart = () => {
      setLoadedSrc((prev) => (prev === effectiveSrc ? null : prev));
    };
    const handleFrameReady = () => {
      setErrorSrc((prev) => (prev === effectiveSrc ? null : prev));
      setLoadedSrc(effectiveSrc);
    };

    const attachVideoListeners = (video: HTMLVideoElement | null) => {
      if (!video || video === attachedVideo) {
        return;
      }
      if (attachedVideo) {
        attachedVideo.removeEventListener("error", handleError);
        attachedVideo.removeEventListener("loadstart", handleLoadStart);
        attachedVideo.removeEventListener("canplay", handleFrameReady);
        attachedVideo.removeEventListener("loadeddata", handleFrameReady);
        attachedVideo.removeEventListener("playing", handleFrameReady);
      }
      attachedVideo = video;
      attachedVideo.addEventListener("error", handleError);
      attachedVideo.addEventListener("loadstart", handleLoadStart);
      attachedVideo.addEventListener("canplay", handleFrameReady);
      attachedVideo.addEventListener("loadeddata", handleFrameReady);
      attachedVideo.addEventListener("playing", handleFrameReady);
    };

    const handleStatus = (e: Event) => {
      const customEvent = e as CustomEvent;
      const statusValue = customEvent.detail?.value || "";
      const statusLower = statusValue.toLowerCase();

      // Clear prior error while reconnecting. Keep the last decoded frame visible
      // on Reconnecting so tiles do not flash a full-screen Loading spinner on
      // every stall recovery. Only the initial Loading state clears loadedSrc.
      if (statusLower === "reconnecting") {
        setErrorSrc((prev) => (prev === effectiveSrc ? null : prev));
        setStatusEntry({ src: effectiveSrc, value: statusValue });
        return;
      }
      if (statusLower === "loading") {
        setErrorSrc((prev) => (prev === effectiveSrc ? null : prev));
        setLoadedSrc((prev) => (prev === effectiveSrc ? null : prev));
        setStatusEntry({ src: effectiveSrc, value: statusValue });
        return;
      }

      setStatusEntry({ src: effectiveSrc, value: statusValue });

      // Check if status indicates an error
      const isError =
        statusLower.includes("error") ||
        statusLower.includes("failed") ||
        (statusLower.includes("disconnect") &&
          !statusLower.includes("reconnecting"));
      if (isError) {
        setErrorSrc(effectiveSrc);
        setLoadedSrc(effectiveSrc);
        return;
      }

      if (
        statusLower.includes("connected") ||
        statusLower.includes("playing") ||
        statusLower === "mjpeg"
      ) {
        setErrorSrc((prev) => (prev === effectiveSrc ? null : prev));
        setLoadedSrc(effectiveSrc);
        return;
      }

      // For MSE/HLS/MP4/RTC, keep the loading spinner until the first frame is
      // actually decoded (readyState >= 2) so tiles do not sit as black boxes
      // while waiting for the camera's next keyframe.
      if (["rtc", "mse", "hls", "mp4"].includes(statusLower)) {
        setErrorSrc((prev) => (prev === effectiveSrc ? null : prev));
        const innerVideo =
          videoElement.video ?? findLiveVideoElement(videoElement);
        attachVideoListeners(innerVideo);
        if (!innerVideo || innerVideo.readyState >= 2) {
          setLoadedSrc(effectiveSrc);
        }
      }
    };

    const handleInit = () => {
      attachVideoListeners(
        videoElement.video ?? findLiveVideoElement(videoElement),
      );
    };

    const handleCustomStreamError = (e: Event) => {
      if (e.target !== videoElement) {
        return;
      }
      const detailValue = (e as CustomEvent<{ value?: string }>).detail?.value;
      setErrorSrc(effectiveSrc);
      setStatusEntry({
        src: effectiveSrc,
        value: detailValue || "Connection failed",
      });
      setLoadedSrc(effectiveSrc);
    };

    videoElement.addEventListener("status", handleStatus);
    videoElement.addEventListener("init", handleInit);
    videoElement.addEventListener("error", handleCustomStreamError);
    attachVideoListeners(
      videoElement.video ?? findLiveVideoElement(videoElement),
    );

    return () => {
      videoElement.removeEventListener("status", handleStatus);
      videoElement.removeEventListener("init", handleInit);
      videoElement.removeEventListener("error", handleCustomStreamError);
      if (attachedVideo) {
        attachedVideo.removeEventListener("error", handleError);
        attachedVideo.removeEventListener("loadstart", handleLoadStart);
        attachedVideo.removeEventListener("canplay", handleFrameReady);
        attachedVideo.removeEventListener("loadeddata", handleFrameReady);
        attachedVideo.removeEventListener("playing", handleFrameReady);
      }
    };
  }, [playerRef, effectiveSrc]);

  const clearError = useCallback(() => {
    setErrorSrc(null);
    setLoadedSrc((prev) => (prev === effectiveSrc ? null : prev));
  }, [effectiveSrc]);

  const status = statusEntry.src === effectiveSrc ? statusEntry.value : "";
  const hasError = errorSrc === effectiveSrc;
  const isLoading = loadedSrc !== effectiveSrc && !hasError;

  return { status, hasError, isLoading, clearError };
};

interface LivePlayerProps extends React.HTMLAttributes<HTMLElement> {
  camera: types.Camera | types.FailedCamera;
  src: string;
  subSrc?: string;
  preferredTier?: LiveStreamTier;
  streamQualityMode?: LiveStreamQualityMode;
  /** Visible tiles; above SAFE_HD_TILES they share what can be decoded in HD. */
  totalTiles?: number;
  /** The one large tile of a layout, which may show HD beside many SD tiles. */
  isMainTile?: boolean;
  showTierBadge?: boolean;
  /** Show this camera's tripwire snapshot pop-ups on the tile (live grid). */
  tripwirePopups?: boolean;
  connectDelayMs?: number;
  streamMode?: string;
  style?: React.CSSProperties;
  playerRef?: React.RefObject<VideoRTC | null>;
  extraButtons?: React.ReactNode;
  isMenuOpen?: boolean;
  flipView?: boolean;
  onPlayerFullscreenChange?: (isFullscreen: boolean) => void;
  onRetry?: () => void;
  onAutoRetry?: () => void;
  retrying?: boolean;
}

const TRANSPORT_STATUS_BADGES = new Set([
  "rtc",
  "mse",
  "hls",
  "mp4",
  "mjpeg",
  "reconnecting",
]);

function reconnectStreamTarget(target: VideoRTC | null): boolean {
  const reconnectable = target as
    (VideoRTC & { reconnect?: () => void }) | null;
  if (reconnectable && typeof reconnectable.reconnect === "function") {
    reconnectable.reconnect();
    return true;
  }
  return false;
}

export function LivePlayer({
  camera,
  src,
  subSrc,
  preferredTier = "main",
  streamQualityMode = "auto",
  totalTiles = 1,
  isMainTile = false,
  showTierBadge = false,
  tripwirePopups = false,
  connectDelayMs = 0,
  streamMode,
  style,
  playerRef,
  extraButtons,
  isMenuOpen = false,
  flipView = false,
  onPlayerFullscreenChange,
  onRetry,
  onAutoRetry,
  retrying = false,
}: LivePlayerProps) {
  const _elementRef = useRef<VideoRTC>(null);
  const elementRef = playerRef || _elementRef;
  const containerRef = useRef<HTMLDivElement>(null);
  const lastUploadRef = useRef<number>(0);
  const hasRenderedPlaybackRef = useRef<boolean>(false);
  const hasConnectedOnceRef = useRef<boolean>(false);
  const theme = useTheme();
  const canHover = useCanHover();

  const [zoomUpgraded, setZoomUpgraded] = useState(false);
  const [failedSubKey, setFailedSubKey] = useState<string | null>(null);
  const [codecBlockedSrc, setCodecBlockedSrc] = useState<string | null>(null);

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

  const currentSubKey = subSrc ? `${subSrc}::${streamQualityMode}` : null;
  const substreamFailed = Boolean(
    currentSubKey && failedSubKey === currentSubKey,
  );

  // The sub stream needs far less of a connection that already loses video. The
  // server waits minutes before it changes its judgement, so tiles do not flip.
  const recordingProblem = useRecordingProblem(camera.identifier);
  const forcePoorConnectionSub =
    (recordingProblem === "losing" || recordingProblem === "sub_stream") &&
    streamQualityMode === "auto" &&
    totalTiles > 1;

  // The browser cannot decode the main stream's codec (e.g. H.265): the
  // substream is the only playable source, whatever the tier rules prefer.
  const mainCodecBlocked =
    codecBlockedSrc === src || isLiveSrcIncompatible(src);
  const mainUnplayable = Boolean(subSrc && subSrc !== src && mainCodecBlocked);

  // In a large grid the tiles share what this computer can decode. A tile that is
  // enlarged, zoomed or the large one of its layout always gets HD.
  const sharesHd =
    totalTiles > SAFE_HD_TILES &&
    !isMainTile &&
    !isFullscreen &&
    !zoomUpgraded &&
    !mainUnplayable &&
    streamQualityMode !== "sub" &&
    Boolean(subSrc);
  const playedFrames = useCallback(() => {
    const quality = findLiveVideoElement(
      containerRef.current,
    )?.getVideoPlaybackQuality?.();
    return quality?.totalVideoFrames
      ? { total: quality.totalVideoFrames, dropped: quality.droppedVideoFrames }
      : null;
  }, []);
  const {
    granted: hdGranted,
    exhausted: hdExhausted,
    rememberSubStream,
  } = useHdTile({
    cameraIdentifier: camera.identifier,
    containerRef,
    competing:
      sharesHd &&
      !forcePoorConnectionSub &&
      !camera.failed &&
      (camera as types.Camera).connected,
    always: streamQualityMode === "main",
    mainStream: camera.mainstream,
    frames: playedFrames,
  });

  let activeTier: LiveStreamTier = "main";
  if (mainUnplayable) {
    activeTier = "sub";
  } else if (subSrc && !substreamFailed) {
    // Fullscreen (and digital-zoom) always show HD main, regardless of the
    // selected quality mode — a single large view has the decoder headroom and
    // the operator wants full resolution. This overrides explicit SD too.
    if (isFullscreen || zoomUpgraded) {
      activeTier = "main";
    } else if (forcePoorConnectionSub) {
      activeTier = "sub";
    } else if (sharesHd) {
      activeTier = hdGranted ? "main" : "sub";
    } else if (streamQualityMode === "main") {
      activeTier = "main";
    } else if (streamQualityMode === "sub") {
      activeTier = "sub";
    } else {
      activeTier = preferredTier;
    }
  }

  let tierHint: string | null = null;
  if (streamQualityMode === "sub" && !isFullscreen && !zoomUpgraded) {
    if (!subSrc) {
      tierHint = "This camera has no sub stream, so it stays on HD.";
    } else if (substreamFailed) {
      tierHint = "The sub stream of this camera does not work, so it shows HD.";
    }
  } else if (
    streamQualityMode === "main" &&
    sharesHd &&
    !hdGranted &&
    !substreamFailed
  ) {
    tierHint = hdExhausted
      ? "This computer can not show more tiles in HD at the same time. Open the tile or zoom in for HD."
      : "Changes to HD in a moment, if this computer can show more tiles in HD.";
  }

  const effectiveSrc = activeTier === "sub" && subSrc ? subSrc : src;
  const resolvedStreamMode = isFullscreen ? "webrtc,mse,hls,mjpeg" : streamMode;
  const streamMedia = resolveLiveStreamMedia({ totalTiles, isFullscreen });

  const {
    status: playerStatus,
    hasError,
    isLoading,
    clearError,
  } = usePlayerStatus(elementRef, effectiveSrc);

  const cameraConnected = camera.failed || (camera as types.Camera).connected;
  const isCameraOff = !camera.failed && !(camera as types.Camera).is_on;
  const isDisconnected = !camera.failed && !cameraConnected && !isCameraOff;
  const isUnavailable = Boolean(
    isCameraOff || camera.failed || isDisconnected || hasError,
  );
  const codecMismatch = hasError && isCodecMismatchError(playerStatus);
  const prevConnectedRef = useRef<boolean>(Boolean(cameraConnected));
  const streamRetryCycleRef = useRef<number>(0);

  const handleManualRetry = () => {
    clearError();
    setFailedSubKey(null);
    streamRetryCycleRef.current = 0;
    reconnectStreamTarget(elementRef.current);
    onRetry?.();
  };

  const handleAutoStreamRetry = () => {
    streamRetryCycleRef.current += 1;
    clearError();
    // Periodically clear failed substream fallback so AUTO/SD returns to substream
    if (
      subSrc &&
      streamQualityMode !== "main" &&
      streamRetryCycleRef.current % 2 === 0
    ) {
      setFailedSubKey(null);
    }
    if (reconnectStreamTarget(elementRef.current)) {
      return;
    }
    onAutoRetry?.();
  };

  const handleAutoBackendRetry = () => {
    clearError();
    reconnectStreamTarget(elementRef.current);
    onAutoRetry?.();
  };

  useEffect(() => {
    const wasConnected = prevConnectedRef.current;
    prevConnectedRef.current = Boolean(cameraConnected);
    if (!wasConnected && cameraConnected && !camera.failed) {
      clearError();
      reconnectStreamTarget(elementRef.current);
    }
  }, [camera.failed, cameraConnected, clearError, elementRef]);

  const waitingForSubFallback = Boolean(
    activeTier === "sub" && currentSubKey && hasError && !mainUnplayable,
  );
  const streamAutoRetryActive = Boolean(
    cameraConnected &&
    !camera.failed &&
    !isCameraOff &&
    hasError &&
    !codecMismatch &&
    !waitingForSubFallback &&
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
    const shouldUpgradeForZoom = scale > 1.25;
    if (shouldUpgradeForZoom === zoomUpgraded) {
      return undefined;
    }
    const delayMs = shouldUpgradeForZoom ? 220 : 80;
    const timer = setTimeout(() => {
      setZoomUpgraded(shouldUpgradeForZoom);
    }, delayMs);
    return () => clearTimeout(timer);
  }, [scale, zoomUpgraded]);

  const handleResetZoomPan = () => {
    setZoomUpgraded(false);
    resetTransform();
  };

  useEffect(() => {
    if (!codecMismatch || effectiveSrc !== src) {
      return undefined;
    }
    markLiveSrcIncompatible(src);
    const blockTimer = setTimeout(() => {
      setCodecBlockedSrc(src);
    }, 0);
    return () => clearTimeout(blockTimer);
  }, [codecMismatch, effectiveSrc, src]);

  useEffect(() => {
    if (activeTier !== "sub" || !currentSubKey || !hasError || mainUnplayable) {
      return undefined;
    }
    const fallbackTimer = setTimeout(() => {
      setFailedSubKey(currentSubKey);
    }, 0);
    return () => clearTimeout(fallbackTimer);
  }, [activeTier, currentSubKey, hasError, mainUnplayable]);

  useEffect(() => {
    const el = elementRef.current;
    if (!el) {
      return undefined;
    }
    const applyStream = () => {
      const target = elementRef.current;
      if (!target) {
        return;
      }
      // Keep WS/MSE alive when the browser tab is minimized or switched away.
      // Do not set background=true — that also skips disconnect on unmount.
      target.visibilityCheck = false;
      if (resolvedStreamMode) {
        target.mode = resolvedStreamMode;
      }
      target.media = streamMedia;
      target.src = effectiveSrc;
      target.controls = false; // Always hide native controls
      hasConnectedOnceRef.current = true;
    };

    if (!hasConnectedOnceRef.current && connectDelayMs > 0) {
      const timer = setTimeout(applyStream, connectDelayMs);
      return () => clearTimeout(timer);
    }

    applyStream();
    return undefined;
  }, [
    elementRef,
    effectiveSrc,
    resolvedStreamMode,
    streamMedia,
    connectDelayMs,
  ]);

  const canCaptureSnapshot = Boolean(
    cameraConnected && !hasError && !isLoading,
  );

  const { can } = usePermissions();
  const savePicture = useSavePicture();
  const handleSavePicture = () => {
    const video = findLiveVideoElement(containerRef.current);
    const { width, height } = camera.mainstream;
    savePicture.mutate({
      cameraIdentifier: camera.identifier,
      picture: video
        ? captureVideoFrameJpeg(video, 0, 0.95, height ? width / height : 0)
        : Promise.resolve(null),
    });
  };

  useEffect(() => {
    if (!canCaptureSnapshot) {
      return undefined;
    }
    hasRenderedPlaybackRef.current = true;
    if (activeTier === "sub") {
      const video = findLiveVideoElement(containerRef.current);
      rememberSubStream({
        width: video?.videoWidth ?? 0,
        height: video?.videoHeight ?? 0,
      });
    }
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
  }, [
    activeTier,
    camera.identifier,
    canCaptureSnapshot,
    effectiveSrc,
    rememberSubStream,
  ]);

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
      onDoubleClick={isZoomPanDisabled ? undefined : handleResetZoomPan}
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
                handleResetZoomPan();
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
        onSavePicture={
          canCaptureSnapshot && !camera.failed && can(PERMISSIONS.liveSnapshot)
            ? handleSavePicture
            : undefined
        }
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
              camera.failed
                ? (camera as types.FailedCamera).error
                : playerStatus
            }
            retrying={retrying}
            autoRetrying={streamAutoRetryActive || backendAutoRetryActive}
            onRetry={handleManualRetry}
          />
        )}

        {/* Always render video-stream element, hiding visually while unavailable */}
        <video-stream
          ref={elementRef}
          data-stream-tier={activeTier}
          style={{
            ...style,
            userSelect: "none",
            pointerEvents: "none",
            transform: flipView ? "rotate(180deg)" : "none",
            transition: "transform 0.3s ease-in-out",
            display: isUnavailable ? "none" : "block",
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
        extraStatusHint={showTierBadge ? tierHint : null}
        extraStatusText={
          isPictureInPicture
            ? "Picture-in-Picture Mode"
            : showTierBadge &&
                playerStatus &&
                TRANSPORT_STATUS_BADGES.has(playerStatus.toLowerCase())
              ? `${playerStatus} · ${activeTier === "sub" ? "SD" : "HD"}`
              : playerStatus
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
