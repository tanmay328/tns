import Hls, { ErrorData, HlsConfig } from "hls.js";
import React from "react";
import { toast } from "react-toastify";

import { getToken } from "lib/tokens";
import * as types from "lib/types";

// Default HLS configuration options shared between live and VOD players.
export const DEFAULT_HLS_CONFIG = {
  autoStartLoad: false,
  maxBufferLength: 30, // 30 seconds of forward buffer
  backBufferLength: 15, // 15 seconds of back buffer
  liveSyncDurationCount: 1, // Start from the second last segment
  maxStarvationDelay: 99999999, // Prevents auto seeking back on starvation
  liveDurationInfinity: false, // Has to be false to seek backwards
};

// Creates an HLS.js instance with standard configuration and authentication setup.
export function createHlsInstance(
  auth: types.AuthEnabledResponse,
  hlsClientIdRef: React.MutableRefObject<string>,
  config: Partial<HlsConfig> = {},
): Hls {
  return new Hls({
    ...DEFAULT_HLS_CONFIG,
    ...config,
    async xhrSetup(xhr, _url) {
      xhr.withCredentials = true;
      if (auth.enabled) {
        const token = await getToken();
        if (token) {
          xhr.setRequestHeader("X-Requested-With", "XMLHttpRequest");
          xhr.setRequestHeader("Authorization", `Bearer ${token}`);
        }
      }
      xhr.setRequestHeader("Hls-Client-Id", hlsClientIdRef.current);
    },
  });
}

// Ignorable HLS error details that don't require user notification.
// - FRAG_GAP: Natural since recordings are not necessarily continuous
// - BUFFER_STALLED_ERROR: Happens when too close to live edge, automatically stabilizes
// - BUFFER_SEEK_OVER_HOLE: Happens when seeking over a gap in the recording
const IGNORABLE_ERROR_DETAILS = new Set([
  Hls.ErrorDetails.FRAG_GAP,
  Hls.ErrorDetails.BUFFER_STALLED_ERROR,
  Hls.ErrorDetails.BUFFER_SEEK_OVER_HOLE,
]);

const STUCK_AFTER_MS = 1000;
const STUCK_MIN_BUFFERED_SECONDS = 0.5;

function secondsBuffered({ buffered, currentTime }: HTMLMediaElement): number {
  for (let i = 0; i < buffered.length; i++) {
    if (buffered.start(i) <= currentTime && currentTime < buffered.end(i)) {
      return buffered.end(i) - currentTime;
    }
  }
  return 0;
}

// Chrome can stop for good after a spot where the sound goes on without a picture, for
// example where the recorder was restarted. This happens at high playback speeds. Any
// seek gets it going again, but HLS.js does not try that when all data is there.
function resumeWhenStuck(hls: Hls): void {
  const { media } = hls;
  if (!media) {
    return;
  }
  const stuckAt = media.currentTime;
  setTimeout(() => {
    if (
      hls.media === media &&
      media.currentTime === stuckAt &&
      !media.paused &&
      !media.seeking &&
      !media.ended &&
      secondsBuffered(media) > STUCK_MIN_BUFFERED_SECONDS
    ) {
      media.currentTime = stuckAt + 0.01;
    }
  }, STUCK_AFTER_MS);
}

const MEDIA_ERR_DECODE = 3;
// Browsers round the position they are given
const POSITION_TOLERANCE_SECONDS = 0.1;
const DAMAGE_TOAST_ID = "damagedRecording";

const TRACK_NAMES = ["audio", "video", "audiovideo"];
// The last picture before a change can come this long before the first one after it
const TRACK_CHANGE_LEAD_SECONDS = 0.5;

const isBuffered = ({ buffered }: HTMLMediaElement, position: number) => {
  for (let i = 0; i < buffered.length; i++) {
    if (position >= buffered.start(i) && position < buffered.end(i)) {
      return true;
    }
  }
  return false;
};

// Handles what the browser can only do from the start:
// - It stops for good at a picture that was damaged on its way from the camera, and HLS.js
//   does not react to that. Every fragment begins with a complete picture, so playback can
//   go on with the next one.
// - It cannot add or drop the sound of a recording, for example where the sound of the
//   camera was turned off. HLS.js then gives up as soon as it loads ahead.
// Returns if an error of HLS.js only comes from such a change.
function setupRestarts(hls: Hls, retryLater: () => void): () => boolean {
  let video: HTMLMediaElement | null = null;
  let wasPlaying = false;
  let tracks: string | null = null;
  let loaded = 0;
  let changeAt: number | null = null;
  let hasJustChanged = false;

  const restartAt = (position: number) => {
    const media = video;
    if (!media) {
      return;
    }
    const { playbackRate } = media;
    const play = wasPlaying || !media.paused;
    hls.detachMedia();
    hls.attachMedia(media);
    hls.startLoad(position);
    media.currentTime = position;
    media.playbackRate = playbackRate;
    if (play) {
      media.play().catch(() => {
        // Ignore play errors
      });
    }
  };

  const onError = () => {
    const details = hls.latestLevelDetails;
    if (video?.error?.code !== MEDIA_ERR_DECODE || !details) {
      return;
    }
    const { currentTime } = video;
    const { fragments, live } = details;
    const next = fragments.findIndex(
      ({ start }) => start > currentTime + POSITION_TOLERANCE_SECONDS,
    );
    if (next === -1) {
      if (live) {
        retryLater();
      } else {
        toast.warning("The rest of this recording is damaged.", {
          toastId: DAMAGE_TOAST_ID,
        });
      }
      return;
    }

    // Other players must not be kept in step with a part that cannot be shown
    if (next > 0) {
      fragments[next - 1].gap = true;
    }
    restartAt(fragments[next].start);
    toast.warning("Skipped a damaged part of the recording.", {
      toastId: DAMAGE_TOAST_ID,
    });
    hls.trigger(Hls.Events.ERROR, {
      type: Hls.ErrorTypes.MEDIA_ERROR,
      details: Hls.ErrorDetails.BUFFER_SEEK_OVER_HOLE,
      fatal: false,
      error: new Error(`Skipped a damaged part at ${currentTime}`),
    });
  };

  const onTimeUpdate = () => {
    if (
      video &&
      changeAt !== null &&
      video.currentTime >= changeAt - TRACK_CHANGE_LEAD_SECONDS
    ) {
      // Always further on, or it could begin before the change again and again
      restartAt(
        Math.max(changeAt, video.currentTime) + POSITION_TOLERANCE_SECONDS,
      );
    }
  };

  const onInitSegment = (_event: string, data: { tracks?: object }) => {
    const names = Object.keys(data.tracks ?? {})
      .filter((name) => TRACK_NAMES.includes(name))
      .sort()
      .join();
    if (!names || names === tracks) {
      return;
    }
    if (tracks === null) {
      tracks = names;
      return;
    }
    changeAt = loaded;
    hasJustChanged = true;
    setTimeout(() => {
      hasJustChanged = false;
    });
    hls.stopLoad();
    onTimeUpdate();
  };

  // A stopped video still takes these, but does nothing with them
  const onSeeking = () => {
    if (
      video &&
      (video.error ||
        (changeAt !== null && !isBuffered(video, video.currentTime)))
    ) {
      restartAt(video.currentTime);
    }
  };
  const onPlay = () => {
    wasPlaying = true;
    if (video?.error) {
      restartAt(0);
    }
  };
  // The browser also pauses a video that it stops because of an error
  const onPause = () => {
    if (video?.paused && !video.error) {
      wasPlaying = false;
    }
  };

  const forget = () => {
    video?.removeEventListener("error", onError);
    video?.removeEventListener("seeking", onSeeking);
    video?.removeEventListener("play", onPlay);
    video?.removeEventListener("pause", onPause);
    video?.removeEventListener("timeupdate", onTimeUpdate);
    video?.removeEventListener("waiting", onTimeUpdate);
    video = null;
    tracks = null;
    changeAt = null;
  };
  const watch = (media: HTMLMediaElement) => {
    forget();
    video = media;
    video.addEventListener("error", onError);
    video.addEventListener("seeking", onSeeking);
    video.addEventListener("play", onPlay);
    video.addEventListener("pause", onPause);
    video.addEventListener("timeupdate", onTimeUpdate);
    video.addEventListener("waiting", onTimeUpdate);
  };

  hls.on(Hls.Events.MEDIA_ATTACHING, (_event, { media }) => watch(media));
  hls.on(Hls.Events.MEDIA_DETACHING, forget);
  hls.on(Hls.Events.FRAG_LOADING, (_event, { frag }) => {
    if (frag.sn !== "initSegment") {
      loaded = frag.start;
    }
  });
  hls.on(Hls.Events.FRAG_PARSING_INIT_SEGMENT, onInitSegment);
  if (hls.media) {
    watch(hls.media);
  }
  return () => changeAt !== null || hasJustChanged;
}

export interface HlsErrorHandlerOptions {
  hlsRef: React.MutableRefObject<Hls | null>;
  setHlsRefsError: (
    hlsRef: React.MutableRefObject<Hls | null>,
    error: string | null,
  ) => void;
  delayedInitializationTimeoutRef: React.MutableRefObject<
    NodeJS.Timeout | undefined
  >;
  delayedRecoveryTimeoutRef: React.MutableRefObject<NodeJS.Timeout | undefined>;
  onReinitialize: () => void;
}

// Sets up standardized error handling for an HLS.js instance.
// Handles both recoverable and fatal errors with appropriate retry strategies.
export function setupHlsErrorHandling(
  hls: Hls,
  options: HlsErrorHandlerOptions,
): void {
  const {
    hlsRef,
    setHlsRefsError,
    delayedInitializationTimeoutRef,
    delayedRecoveryTimeoutRef,
    onReinitialize,
  } = options;

  // Reset error state when a fragment is loaded successfully
  hls.on(Hls.Events.FRAG_LOADED, () => {
    setHlsRefsError(hlsRef, null);
  });

  // Delayed initialization retry for fatal errors
  const delayedInitialization = () => {
    if (delayedInitializationTimeoutRef.current) {
      return;
    }

    delayedInitializationTimeoutRef.current = setTimeout(() => {
      onReinitialize();
      delayedInitializationTimeoutRef.current = undefined;
    }, 5000);
  };

  // Delayed recovery for media errors
  const delayedRecovery = () => {
    if (delayedRecoveryTimeoutRef.current) {
      return;
    }

    delayedRecoveryTimeoutRef.current = setTimeout(() => {
      hlsRef.current?.recoverMediaError();
      delayedRecoveryTimeoutRef.current = undefined;
    }, 5000);
  };

  const waitsForTrackChange = setupRestarts(hls, delayedRecovery);

  // Main error handler
  const handleError = (data: ErrorData) => {
    // Check if this is an ignorable error
    if (!IGNORABLE_ERROR_DETAILS.has(data.details)) {
      console.log("HLSJS Error:", data);
      setHlsRefsError(hlsRef, data.error.message.slice(0, 200));
    }

    if (data.details === Hls.ErrorDetails.BUFFER_STALLED_ERROR) {
      resumeWhenStuck(hls);
    }

    if (data.fatal) {
      switch (data.type) {
        case Hls.ErrorTypes.NETWORK_ERROR:
          if (data.details === Hls.ErrorDetails.MANIFEST_LOAD_ERROR) {
            delayedInitialization();
          }
          hlsRef.current?.startLoad();
          break;

        case Hls.ErrorTypes.MEDIA_ERROR:
          delayedRecovery();
          break;

        default:
          delayedInitialization();
          break;
      }
    }
  };

  hls.on(Hls.Events.ERROR, (_event, data) => {
    if (data.details !== Hls.ErrorDetails.BUFFER_APPEND_ERROR) {
      handleError(data);
      return;
    }
    // HLS.js fails before it says that the tracks have changed
    queueMicrotask(() => {
      if (!waitsForTrackChange()) {
        handleError(data);
      }
    });
  });
}

// Cleans up an HLS instance and associated timeouts.
export function cleanupHlsInstance(
  hlsRef: React.MutableRefObject<Hls | null>,
  removeHlsRef: (ref: React.MutableRefObject<Hls | null>) => void,
  delayedInitializationTimeoutRef: React.MutableRefObject<
    NodeJS.Timeout | undefined
  >,
  delayedRecoveryTimeoutRef?: React.MutableRefObject<
    NodeJS.Timeout | undefined
  >,
): void {
  if (hlsRef.current) {
    hlsRef.current.destroy();
    removeHlsRef(hlsRef);
    hlsRef.current = null;
  }
  if (delayedInitializationTimeoutRef.current) {
    clearTimeout(delayedInitializationTimeoutRef.current);
  }
  if (delayedRecoveryTimeoutRef?.current) {
    clearTimeout(delayedRecoveryTimeoutRef.current);
  }
}
