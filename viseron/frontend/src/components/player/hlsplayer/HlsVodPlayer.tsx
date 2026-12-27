import { useTheme } from "@mui/material/styles";
import Hls from "hls.js";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { v4 as uuidv4 } from "uuid";
import { useShallow } from "zustand/react/shallow";

import { useHlsStore } from "components/events/utils";
import { CustomControls } from "components/player/CustomControls";
import { HlsErrorOverlay } from "components/player/hlsplayer/HlsErrorOverlay";
import { useFullscreen } from "components/player/hlsplayer/useFullscreen";
import { useHlsPlayerControls } from "components/player/hlsplayer/useHlsPlayerControls";
import {
  cleanupHlsInstance,
  createHlsInstance,
  setupHlsErrorHandling,
} from "components/player/hlsplayer/utils";
import { useAuthContext } from "context/AuthContext";
import { BLANK_IMAGE } from "lib/helpers";
import { useCanHover } from "lib/hooks/useCanHover";
import * as types from "lib/types";

export type PlayableRecording = {
  id: string | number;
  hls_url: string;
  thumbnail_path: string;
  /** Direct MP4 when event-clip remux finished — avoids broken HLS timelines. */
  video_url?: string | null;
};

const useLoadSourceOnPlay = (
  hlsRef: React.MutableRefObject<Hls | null>,
  hlsClientIdRef: React.MutableRefObject<string>,
  videoRef: React.RefObject<HTMLVideoElement | null>,
  wantPlayRef: React.MutableRefObject<boolean>,
  recording: PlayableRecording | null,
  autoPlay: boolean,
) => {
  const [playPressed, setPlayPressed] = useState(false);
  const recordingId = recording?.id ?? null;
  const hlsUrl = recording?.hls_url ?? null;
  const directMp4 = recording?.video_url?.trim() || null;

  useEffect(() => {
    if (!hlsUrl && !directMp4) {
      return () => {};
    }
    const video = videoRef.current;
    if (!video) return () => {};

    let usingDirectMp4 = Boolean(directMp4);
    let fellBackToHls = false;
    let hlsSourceLoaded = false;
    let position = 0;

    const ensureHlsAttachedAndLoaded = () => {
      if (!hlsRef.current || !hlsUrl) {
        return;
      }
      if (hlsRef.current.media !== video) {
        hlsRef.current.attachMedia(video);
      }
      if (!hlsSourceLoaded) {
        hlsSourceLoaded = true;
        hlsClientIdRef.current = uuidv4();
        hlsRef.current.loadSource(hlsUrl);
        if (position > 0) {
          video.currentTime = position;
        }
      }
    };

    const resumeIfWanted = () => {
      if (wantPlayRef.current && video.paused && !video.ended) {
        video.play()?.catch(() => {});
      }
    };

    const handleDirectMp4Error = () => {
      if (!usingDirectMp4 || fellBackToHls || !hlsUrl) {
        return;
      }
      fellBackToHls = true;
      usingDirectMp4 = false;
      position = video.currentTime;
      video.removeAttribute("src");
      video.load?.();
      ensureHlsAttachedAndLoaded();
      setPlayPressed(true);
      resumeIfWanted();
    };

    const handlePlay = () => {
      wantPlayRef.current = true;
      setPlayPressed(true);
      if (!usingDirectMp4 || fellBackToHls) {
        ensureHlsAttachedAndLoaded();
      }
    };

    if (usingDirectMp4 && directMp4) {
      // Detach HLS before assigning native MP4 so clicking Play never swaps
      // src or detaches MediaSource mid-play() and aborts the 1st click.
      if (hlsRef.current?.media) {
        try {
          hlsRef.current.detachMedia();
        } catch {
          /* ignore */
        }
      }
      if (video.getAttribute("src") !== directMp4) {
        video.src = directMp4;
      }
    } else if (hlsRef.current && hlsRef.current.media !== video) {
      // Attach HLS MediaSource ahead of the 1st click so play() is not aborted.
      hlsRef.current.attachMedia(video);
    }

    video.addEventListener("error", handleDirectMp4Error);
    video.addEventListener("canplay", resumeIfWanted);
    video.addEventListener("loadeddata", resumeIfWanted);
    const hlsInstance = hlsRef.current;
    hlsInstance?.on(Hls.Events.MANIFEST_PARSED, resumeIfWanted);

    if (autoPlay) {
      wantPlayRef.current = true;
      handlePlay();
      video.play()?.catch(() => {});
      return () => {
        video.removeEventListener("error", handleDirectMp4Error);
        video.removeEventListener("canplay", resumeIfWanted);
        video.removeEventListener("loadeddata", resumeIfWanted);
        hlsInstance?.off(Hls.Events.MANIFEST_PARSED, resumeIfWanted);
      };
    }

    video.addEventListener("play", handlePlay);
    return () => {
      video.removeEventListener("play", handlePlay);
      video.removeEventListener("error", handleDirectMp4Error);
      video.removeEventListener("canplay", resumeIfWanted);
      video.removeEventListener("loadeddata", resumeIfWanted);
      hlsInstance?.off(Hls.Events.MANIFEST_PARSED, resumeIfWanted);
    };
  }, [
    hlsRef,
    hlsClientIdRef,
    videoRef,
    wantPlayRef,
    recordingId,
    hlsUrl,
    directMp4,
    autoPlay,
  ]);

  return { playPressed };
};

const initializePlayer = (
  hlsRef: React.MutableRefObject<Hls | null>,
  hlsClientIdRef: React.MutableRefObject<string>,
  videoRef: React.RefObject<HTMLVideoElement | null>,
  auth: types.AuthEnabledResponse,
  setHlsRefsError: (
    hlsRef: React.MutableRefObject<Hls | null>,
    error: string | null,
  ) => void,
  delayedInitializationTimeoutRef: React.MutableRefObject<
    NodeJS.Timeout | undefined
  >,
  delayedRecoveryTimeoutRef: React.MutableRefObject<NodeJS.Timeout | undefined>,
  attachOnInit = false,
) => {
  // Destroy the previous hls instance if it exists
  if (hlsRef.current) {
    hlsRef.current.destroy();
    hlsRef.current = null;
  }

  // Create a new hls instance using shared factory
  hlsRef.current = createHlsInstance(auth, hlsClientIdRef);

  // The shared config uses autoStartLoad: false, so nothing but the playlist is
  // fetched until startLoad is called. Register before loadSource so an early
  // MANIFEST_PARSED is not missed.
  hlsRef.current.on(Hls.Events.MANIFEST_PARSED, () => {
    hlsRef.current?.startLoad(videoRef.current?.currentTime ?? 0);
  });

  if (attachOnInit && videoRef.current) {
    hlsRef.current.attachMedia(videoRef.current);
  }

  // Setup error handling using shared utility
  setupHlsErrorHandling(hlsRef.current, {
    hlsRef,
    setHlsRefsError,
    delayedInitializationTimeoutRef,
    delayedRecoveryTimeoutRef,
    onReinitialize: () => {
      initializePlayer(
        hlsRef,
        hlsClientIdRef,
        videoRef,
        auth,
        setHlsRefsError,
        delayedInitializationTimeoutRef,
        delayedRecoveryTimeoutRef,
        true,
      );
    },
  });
};

const useInitializePlayer = (
  hlsRef: React.MutableRefObject<Hls | null>,
  hlsClientIdRef: React.MutableRefObject<string>,
  videoRef: React.RefObject<HTMLVideoElement | null>,
) => {
  const { auth } = useAuthContext();
  const { addHlsRef, removeHlsRef, setHlsRefsError } = useHlsStore(
    useShallow((state) => ({
      addHlsRef: state.addHlsRef,
      removeHlsRef: state.removeHlsRef,
      setHlsRefsError: state.setHlsRefsError,
    })),
  );

  const delayedInitializationTimeoutRef = useRef<NodeJS.Timeout>(undefined);
  const delayedRecoveryTimeoutRef = useRef<NodeJS.Timeout>(undefined);

  const reInitPlayer = useCallback(() => {
    if (Hls.isSupported()) {
      initializePlayer(
        hlsRef,
        hlsClientIdRef,
        videoRef,
        auth,
        setHlsRefsError,
        delayedInitializationTimeoutRef,
        delayedRecoveryTimeoutRef,
      );
    }
  }, [hlsRef, hlsClientIdRef, videoRef, auth, setHlsRefsError]);

  useEffect(() => {
    if (Hls.isSupported()) {
      addHlsRef(hlsRef);
      initializePlayer(
        hlsRef,
        hlsClientIdRef,
        videoRef,
        auth,
        setHlsRefsError,
        delayedInitializationTimeoutRef,
        delayedRecoveryTimeoutRef,
      );
    }
    return () => {
      cleanupHlsInstance(
        hlsRef,
        removeHlsRef,
        delayedInitializationTimeoutRef,
        delayedRecoveryTimeoutRef,
      );
    };
    // Must disable this warning since we dont want to ever run this twice
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  return {
    reInitPlayer,
  };
};

interface HlsVodPlayerProps {
  camera: types.Camera | types.FailedCamera;
  recording?: PlayableRecording | null;
  poster?: string;
  loop?: boolean;
  autoPlay?: boolean;
}

export function HlsVodPlayer({
  camera,
  recording = null,
  poster = BLANK_IMAGE,
  loop = false,
  autoPlay = false,
}: HlsVodPlayerProps) {
  const theme = useTheme();
  const canHover = useCanHover();
  const hlsRef = useRef<Hls | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const hlsClientIdRef = useRef<string>(uuidv4());
  const wantPlayRef = useRef<boolean>(autoPlay);
  const containerRef = useRef<HTMLDivElement>(null);

  const { hlsRefError } = useHlsStore(
    useShallow((state) => ({
      hlsRefError: state.hlsRefsError.get(hlsRef),
    })),
  );

  const {
    handlePlayPause,
    handleJumpBackward,
    handleJumpForward,
    handleVolumeChange,
    handleMuteToggle,
    handlePlaybackSpeedChange,
    playbackSpeed,
    handlePictureInPictureToggle,
    isPictureInPictureSupported,
    handleMouseEnter,
    handleMouseMove,
    handleMouseLeave,
    handleTouchStart,
    controlsVisible,
    isHovering,
    isPlaying,
    isMuted,
  } = useHlsPlayerControls(videoRef);

  const handlePlayPauseWithIntent = useCallback(() => {
    const video = videoRef.current;
    if (video) {
      wantPlayRef.current = video.paused;
    }
    handlePlayPause();
  }, [handlePlayPause]);

  const { isFullscreen, isFullscreenSupported, toggleFullscreen } =
    useFullscreen(videoRef, containerRef);

  useInitializePlayer(hlsRef, hlsClientIdRef, videoRef);
  const { playPressed } = useLoadSourceOnPlay(
    hlsRef,
    hlsClientIdRef,
    videoRef,
    wantPlayRef,
    recording,
    autoPlay,
  );

  const aspectRatio = camera.mainstream.width / camera.mainstream.height;

  return (
    <div
      ref={containerRef}
      data-testid="hls-vod-player"
      style={{
        position: "relative",
        width: "100%",
        height: "100%",
        display: "flex",
        aspectRatio,
      }}
      onMouseEnter={canHover ? handleMouseEnter : undefined}
      onMouseMove={canHover ? handleMouseMove : undefined}
      onMouseLeave={handleMouseLeave}
      onTouchStart={handleTouchStart}
    >
      {/* Always render video-element */}
      <video
        ref={videoRef}
        poster={poster}
        preload="none"
        onClick={handlePlayPauseWithIntent}
        style={{
          width: "100%",
          height: "100%",
          objectFit: "contain",
          backgroundColor: theme.palette.background.default,
        }}
        controls={false}
        loop={loop}
        playsInline
        muted
      />

      <CustomControls
        isPlaying={isPlaying}
        onPlayPause={handlePlayPauseWithIntent}
        onJumpBackward={handleJumpBackward}
        onJumpForward={handleJumpForward}
        isVisible={controlsVisible || isHovering}
        hasStarted={playPressed}
        onVolumeChange={handleVolumeChange}
        isMuted={isMuted}
        onMuteToggle={handleMuteToggle}
        onPlaybackSpeedChange={handlePlaybackSpeedChange}
        playbackSpeed={playbackSpeed}
        onPictureInPictureToggle={handlePictureInPictureToggle}
        isPictureInPictureSupported={isPictureInPictureSupported}
        videoRef={videoRef}
        showProgressBar={!!recording}
        isFullscreen={isFullscreen}
        onFullscreenToggle={toggleFullscreen}
        isFullscreenSupported={isFullscreenSupported}
      />

      {hlsRef.current && <HlsErrorOverlay error={hlsRefError} />}
    </div>
  );
}

export default HlsVodPlayer;
