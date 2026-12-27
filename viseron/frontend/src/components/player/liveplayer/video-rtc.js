/**
 * VideoRTC v1.6.0 - Video player for go2rtc streaming application.
 *
 * All modern web technologies are supported in almost any browser except Apple Safari.
 *
 * Support:
 * - ECMAScript 2017 (ES8) = ES6 + async
 * - RTCPeerConnection for Safari iOS 11.0+
 * - IntersectionObserver for Safari iOS 12.2+
 * - ManagedMediaSource for Safari 17+
 *
 * Doesn't support:
 * - MediaSource for Safari iOS
 * - Customized built-in elements (extends HTMLVideoElement) because Safari
 * - Autoplay for WebRTC in Safari
 */
const LOCAL_PRIVATE_HOST_RE =
  /^(localhost|127\.\d+\.\d+\.\d+|10\.\d+\.\d+\.\d+|192\.168\.\d+\.\d+|172\.(?:1[6-9]|2\d|3[0-1])\.\d+\.\d+|\[?::1\]?|.*\.local|.*\.lan)$/i;

/**
 * Returns true for localhost and RFC1918/mDNS LAN hostnames where host ICE
 * candidates connect directly without querying an external STUN server.
 * @param {string} hostname
 * @return {boolean}
 */
export function isLocalOrPrivateHost(hostname) {
  return Boolean(hostname && LOCAL_PRIVATE_HOST_RE.test(hostname.trim()));
}

// Live pictures always fill their tile, whole and without bars. Sub streams are
// often squeezed by the camera (704x576 for a 16:9 picture), so the shape of the
// stream is not the shape of the picture: keeping it ("contain") shows bars and
// thin people, and "cover" cuts parts off. The grids give tiles a camera's shape.
export const LIVE_PICTURE_FIT = "fill";

export const MSE_MAX_BUFFER_SEC = 10;
export const MSE_KEEP_BUFFER_SEC = 4;
export const MSE_TRIM_INTERVAL_MS = 3000;
// Live MSE never changes playback speed (no fast-forward / slow-motion catch-up).
// Like a native VMS player it drops stale video instead: once the playhead is
// more than MSE_LIVE_JUMP_GAP_SEC behind the newest buffered frame it skips to
// MSE_LIVE_EDGE_TARGET_SEC behind that frame. The small target is a cushion so
// the playhead does not sit exactly on the buffer end and stall on every chunk.
export const MSE_LIVE_JUMP_GAP_SEC = 1.0;
export const MSE_LIVE_EDGE_TARGET_SEC = 0.5;
// Explicit skips (tab/window return, stall, reattach) act on smaller lag.
export const MSE_LIVE_FORCE_JUMP_GAP_SEC = 0.75;
export const MSE_MAX_QUEUE_BYTES = 8 * 1024 * 1024;
export const MSE_COALESCE_LIMIT_BYTES = 1024 * 1024;
export const LIVE_WATCHDOG_INTERVAL_MS = 3000;
export const LIVE_STALL_RECOVERY_MS = 4000;
export const LIVE_FEED_TIMEOUT_MS = 8000;
// go2rtc's answer when no track fits the codecs this browser advertised (e.g.
// an H.265 main stream without HEVC decode). Deterministic: never retried.
export const CODEC_MISMATCH_RE = /codecs not matched/i;
// Anything beyond H.264 that a browser may advertise yet fail to decode.
const NON_BASELINE_VIDEO_CODEC_RE = /\b(hvc1|hev1|av01|vp09|vp08)\b/i;
const MEDIA_ERR_DECODE = 3;
const MEDIA_ERR_SRC_NOT_SUPPORTED = 4;
// First decodable frame can lag far behind connect on cameras with a long GOP
// (keyframe interval of 9-20s is common on NVR substreams). Tearing the stream
// down at LIVE_FEED_TIMEOUT_MS while packets are still flowing guarantees a
// reconnect loop that never shows a frame, so give the first keyframe a much
// larger budget as long as media is actually arriving.
export const LIVE_FIRST_FRAME_TIMEOUT_MS = 25000;
export const RECONNECT_MIN_DELAY_MS = 2000;
export const RECONNECT_MAX_DELAY_MS = 15000;
// How long a removed player keeps its stream before releasing it. A DOM move
// (React reordering tiles, drag-swap) fires disconnectedCallback and
// connectedCallback back-to-back, so any small grace survives it; a real
// unmount (layout change, single-camera view) never reattaches. Releasing
// fast stops abandoned tiles from holding NVR substream pulls open, which on
// a multi-channel recorder stack up into RTSP resets.
export const LIVE_DETACH_GRACE_MS = 2000;
// Live tiles try WebRTC alone first: it is a real-time path (small adaptive
// jitter buffer, late frames dropped, browser-native decode) that never builds
// up lag, and its media bypasses the backend relay. Starting MSE in parallel
// would double every tile's consumers and decoders during startup, so MSE is
// only started on the same WebSocket when WebRTC fails. Two budgets: the
// transport must connect within WEBRTC_FIRST_TIMEOUT_MS (a page opening a
// 16-64 tile grid is busy, so this is not a LAN round-trip budget); once it is
// connected the network clearly works and the first frame only waits for the
// source's next keyframe, so it gets WEBRTC_FIRST_FRAME_TIMEOUT_MS.
export const WEBRTC_FIRST_TIMEOUT_MS = 8000;
export const WEBRTC_FIRST_FRAME_TIMEOUT_MS = 12000;
// After a fallback, this tile's reconnects go straight to MSE for a while so a
// network that blocks WebRTC (e.g. remote access through the web port only)
// does not pay the timeout on every reconnect. WebRTC is retried afterwards.
export const WEBRTC_FALLBACK_STICKY_MS = 5 * 60 * 1000;
// A playing WebRTC tile whose transport reports "disconnected" gets this long
// to recover by itself before it is rebuilt ("failed" rebuilds at once).
export const WEBRTC_DISCONNECT_GRACE_MS = 3000;

/**
 * Whether a live connection should negotiate WebRTC alone before falling back
 * to MSE on the same signalling socket.
 * @param {{ mode: string, hasRtc: boolean, hasMse: boolean, fallbackUntil: number, now: number }} opts
 * @return {boolean}
 */
export function shouldStartWebrtcFirst({
  mode,
  hasRtc,
  hasMse,
  fallbackUntil,
  now,
}) {
  const wanted = String(mode || "");
  return Boolean(
    hasRtc &&
    hasMse &&
    wanted.indexOf("webrtc") >= 0 &&
    wanted.indexOf("mse") >= 0 &&
    !(fallbackUntil > now),
  );
}

/**
 * Compute progressive reconnect backoff delay for transient stream disconnects.
 * Starts fast (2s) on the first drop and backs off up to 15s, subtracting any
 * elapsed time already spent trying to connect.
 * @param {number} attempt
 * @param {number} elapsedMs
 * @return {number}
 */
export function computeReconnectDelayMs(attempt = 0, elapsedMs = 0) {
  const safeAttempt = Math.max(0, Math.min(Number(attempt) || 0, 3));
  const target = Math.min(
    RECONNECT_MAX_DELAY_MS,
    RECONNECT_MIN_DELAY_MS * Math.pow(2, safeAttempt),
  );
  const safeElapsed = Math.max(0, Number(elapsedMs) || 0);
  return Math.max(target - safeElapsed, 500);
}

/**
 * Live MSE policy: skip to just behind the newest frame when the playhead has
 * fallen more than `maxLagSec` behind it (or sits before the buffer), else
 * leave playback alone. Playback speed is never changed.
 * @param {number} currentTime
 * @param {number} start
 * @param {number} end
 * @param {boolean} paused
 * @param {number} maxLagSec
 * @return {{ jumpToTime: number | null, lagSec: number }}
 */
export function computeLiveMsePlaybackAction(
  currentTime,
  start,
  end,
  paused = false,
  maxLagSec = MSE_LIVE_JUMP_GAP_SEC,
) {
  if (
    paused ||
    !Number.isFinite(currentTime) ||
    !Number.isFinite(start) ||
    !Number.isFinite(end) ||
    end <= start
  ) {
    return { jumpToTime: null, lagSec: 0 };
  }

  const liveTarget = Math.max(end - MSE_LIVE_EDGE_TARGET_SEC, start);
  const lagSec = Math.max(0, end - currentTime);
  if (currentTime < start || lagSec > maxLagSec) {
    return { jumpToTime: liveTarget, lagSec };
  }
  return { jumpToTime: null, lagSec };
}

/**
 * Determine whether old MSE buffered media should be evicted on this update.
 * Throttles removal to avoid 30Hz SourceBuffer.remove() storms across 16+ streams,
 * and always keeps a safety margin behind `currentTime`.
 * @param {number} start0
 * @param {number} end
 * @param {number} currentTime
 * @param {number} lastTrimTs
 * @param {number} nowTs
 * @param {boolean} force
 * @return {{ removeStart: number, removeEnd: number, seekRangeStart: number } | null}
 */
export function computeMseTrimRange(
  start0,
  end,
  currentTime,
  lastTrimTs,
  nowTs,
  force = false,
) {
  if (
    !Number.isFinite(start0) ||
    !Number.isFinite(end) ||
    !Number.isFinite(currentTime) ||
    end <= start0
  ) {
    return null;
  }

  if (!force) {
    if (nowTs - lastTrimTs < MSE_TRIM_INTERVAL_MS) {
      return null;
    }
    if (end - start0 <= MSE_MAX_BUFFER_SEC) {
      return null;
    }
  }

  const keepSec = force ? 1.0 : MSE_KEEP_BUFFER_SEC;
  const minEvictSec = force ? 0.25 : 1.0;
  const playheadMargin = force ? 0.2 : 1.0;
  // Force/quota path may trim past a lagged playhead so recovery can proceed.
  const safeEnd = force
    ? end - keepSec
    : Math.min(end - keepSec, currentTime - playheadMargin);

  if (safeEnd > start0 + minEvictSec) {
    return {
      removeStart: start0,
      removeEnd: safeEnd,
      seekRangeStart: Math.min(safeEnd, Math.max(currentTime - playheadMargin, start0)),
    };
  }
  return null;
}

export class VideoRTC extends HTMLElement {
  constructor() {
    super();

    this.DISCONNECT_TIMEOUT = LIVE_DETACH_GRACE_MS;
    this.RECONNECT_TIMEOUT = RECONNECT_MAX_DELAY_MS;

    this.CODECS = [
      "avc1.640029", // H.264 high 4.1 (Chromecast 1st and 2nd Gen)
      "avc1.64002A", // H.264 high 4.2 (Chromecast 3rd Gen)
      "avc1.640033", // H.264 high 5.1 (Chromecast with Google TV)
      "hvc1.1.6.L153.B0", // H.265 main 5.1 (Chromecast Ultra)
      "mp4a.40.2", // AAC LC
      "mp4a.40.5", // AAC HE
      "flac", // FLAC (PCM compatible)
      "opus", // OPUS Chrome, Firefox
    ];

    /**
     * [config] Supported modes (webrtc, webrtc/tcp, mse, hls, mp4, mjpeg).
     * @type {string}
     */
    this.mode = "webrtc,mse,hls,mjpeg";

    /**
     * [Config] Requested medias (video, audio, microphone).
     * @type {string}
     */
    this.media = "video,audio";

    /**
     * [config] Run stream when not displayed on the screen. Default `false`.
     * @type {boolean}
     */
    this.background = false;

    /**
     * [config] Run stream only when player in the viewport. Stop when user scroll out player.
     * Value is percentage of visibility from `0` (not visible) to `1` (full visible).
     * Default `0` - disable;
     * @type {number}
     */
    this.visibilityThreshold = 0;

    /**
     * [config] Run stream only when browser page on the screen. Stop when user change browser
     * tab or minimise browser windows.
     * @type {boolean}
     */
    this.visibilityCheck = true;

    /**
     * [config] WebRTC configuration
     * @type {RTCConfiguration}
     */
    const hostname =
      typeof window !== "undefined" && window.location
        ? window.location.hostname
        : "";
    this.pcConfig = {
      bundlePolicy: "max-bundle",
      iceServers: isLocalOrPrivateHost(hostname)
        ? []
        : [{ urls: "stun:stun.l.google.com:19302" }],
      sdpSemantics: "unified-plan", // important for Chromecast 1
    };

    /**
     * [info] WebSocket connection state. Values: CONNECTING, OPEN, CLOSED
     * @type {number}
     */
    this.wsState = WebSocket.CLOSED;

    /**
     * [info] WebRTC connection state.
     * @type {number}
     */
    this.pcState = WebSocket.CLOSED;

    /**
     * @type {HTMLVideoElement}
     */
    this.video = null;

    /**
     * @type {WebSocket}
     */
    this.ws = null;

    /**
     * @type {string|URL}
     */
    this.wsURL = "";

    /**
     * @type {RTCPeerConnection}
     */
    this.pc = null;

    /**
     * @type {number}
     */
    this.connectTS = 0;

    /**
     * @type {string}
     */
    this.mseCodecs = "";

    /**
     * [internal] Disconnect TimeoutID.
     * @type {number}
     */
    this.disconnectTID = 0;

    /**
     * [internal] Reconnect TimeoutID.
     * @type {number}
     */
    this.reconnectTID = 0;

    /** wsURL that failed with a codec mismatch; reconnects to it are skipped. */
    this._permanentErrorURL = "";

    /** Set once the current MSE pipeline has decoded a frame. */
    this._decodedSinceConnect = false;

    /**
     * [internal] Live stall watchdog interval ID.
     * @type {number}
     */
    this._watchdogTID = 0;

    /**
     * [internal] Cleanups for active MSE pipeline / listeners.
     * @type {Function|null}
     */
    this._mseCleanup = null;

    /**
     * [internal] Snap MSE video element to live buffered edge.
     * @type {Function|null}
     */
    this._mseJumpToLive = null;

    /**
     * [internal] Document visibilitychange handler reference for teardown.
     * @type {Function|null}
     */
    this._visibilityHandler = null;

    /**
     * [internal] IntersectionObserver reference for teardown.
     * @type {IntersectionObserver|null}
     */
    this._intersectionObserver = null;

    /**
     * [internal] Timestamps for watchdog stall detection.
     */
    this._lastMediaTS = 0;
    this._lastVideoProgressTS = 0;
    this._lastVideoTime = -1;
    this._recovering = false;
    this._reconnectAttempts = 0;
    /**
     * [internal] Timestamp of the one-shot snap-to-live attempted on a stall,
     * before escalating to a full reconnect. Reset once playback progresses.
     * @type {number}
     */
    this._stallJumpTriedTS = 0;
    /** Whether the page was actively rendering on the previous watchdog tick. */
    this._lastPageActive = true;
    /** Consecutive no-frame recoveries; after threshold force MJPEG (no H.264 HW). */
    this._noFrameRecoveries = 0;
    /** WebRTC is negotiating alone; MSE starts on failure or timeout. */
    this._webrtcFirstPending = false;
    this._webrtcFallbackTID = 0;
    /** Until this time, reconnects skip WebRTC and use MSE directly. */
    this._webrtcFallbackUntil = 0;
    /** Last decoded-frame count seen on the WebRTC video receiver. */
    this._rtcFramesSeen = -1;
    /** Pending rebuild of a playing WebRTC session after "disconnected". */
    this._rtcDisconnectTID = 0;

    /**
     * [internal] Handler for receiving Binary from WebSocket.
     * @type {Function}
     */
    this.ondata = null;

    /**
     * [internal] Handlers list for receiving JSON from WebSocket.
     * @type {Object.<string,Function>}
     */
    this.onmessage = null;
  }

  /**
   * Set video source (WebSocket URL). Support relative path.
   * @param {string|URL} value
   */
  set src(value) {
    if (!value) {
      if (this.reconnectTID) {
        clearTimeout(this.reconnectTID);
        this.reconnectTID = 0;
      }
      if (this.ws || this.pc) {
        if (this.video) {
          this.ondisconnect();
        } else {
          this.wsState = WebSocket.CLOSED;
          if (this.ws) {
            this.ws.close();
            this.ws = null;
          }
        }
      }
      this.wsURL = "";
      return;
    }
    if (typeof value !== "string") value = value.toString();
    if (value.startsWith("http")) {
      value = `ws${value.substring(4)}`;
    } else if (value.startsWith("/")) {
      value = `ws${location.origin.substring(4)}${value}`;
    }

    if (this.wsURL !== value) {
      this._permanentErrorURL = "";
    }

    if (this.wsURL === value && (this.ws || this.pc)) {
      return;
    }

    if (this.wsURL && this.wsURL !== value) {
      if (this.reconnectTID) {
        clearTimeout(this.reconnectTID);
        this.reconnectTID = 0;
      }
      if (this.ws || this.pc) {
        if (this.video) {
          this.ondisconnect();
        } else {
          this.wsState = WebSocket.CLOSED;
          if (this.ws) {
            this.ws.close();
            this.ws = null;
          }
        }
      }
    }

    this.wsURL = value;

    this.onconnect();
  }

  /**
   * Play video. Support automute when autoplay blocked.
   * https://developer.chrome.com/blog/autoplay/
   */
  play() {
    this.video.play().catch(() => {
      if (!this.video.muted) {
        this.video.muted = true;
        this.video.play().catch((er) => {
          console.warn(er);
        });
      }
    });
  }

  /**
   * Send message to server via WebSocket
   * @param {Object} value
   */
  send(value) {
    if (this.ws) this.ws.send(JSON.stringify(value));
  }

  /** @param {Function} isSupported */
  codecs(isSupported) {
    return this.CODECS.filter(
      (codec) =>
        this.media.indexOf(codec.indexOf("vc1") > 0 ? "video" : "audio") >= 0,
    )
      .filter((codec) => isSupported(`video/mp4; codecs="${codec}"`))
      .join();
  }

  /**
   * `CustomElement`. Invoked each time the custom element is appended into a
   * document-connected element.
   */
  static get observedAttributes() {
    return ["fit"];
  }

  attributeChangedCallback(name) {
    if (name === "fit") this._applyFit();
  }

  _applyFit() {
    if (!this.video) return;
    const forced = this.getAttribute("fit");
    this.video.style.objectFit =
      forced === "contain" || forced === "cover" ? forced : LIVE_PICTURE_FIT;
  }

  connectedCallback() {
    if (this.disconnectTID) {
      clearTimeout(this.disconnectTID);
      this.disconnectTID = 0;
    }

    // because video autopause on disconnected from DOM. Skip back to live with
    // a cushion: seeking to the exact buffer end stalls on the next chunk.
    if (this.video) {
      if (this._mseJumpToLive) {
        this._mseJumpToLive();
      }
      this.play();
    } else {
      this.oninit();
    }

    this.onconnect();
  }

  /**
   * `CustomElement`. Invoked each time the custom element is disconnected from the
   * document's DOM.
   */
  disconnectedCallback() {
    if (!this.isConnected) {
      this._teardownObservers();
    }
    if (this.background || this.disconnectTID) return;
    if (this.wsState === WebSocket.CLOSED && this.pcState === WebSocket.CLOSED)
      return;

    // Don't disconnect if video is in Picture-in-Picture mode
    if (this.video && document.pictureInPictureElement === this.video) {
      return;
    }

    this.disconnectTID = setTimeout(() => {
      // Double-check PiP status before disconnecting
      if (this.video && document.pictureInPictureElement === this.video) {
        this.disconnectTID = 0;
        return;
      }

      if (this.reconnectTID) {
        clearTimeout(this.reconnectTID);
        this.reconnectTID = 0;
      }

      this.disconnectTID = 0;

      this.ondisconnect();
    }, this.DISCONNECT_TIMEOUT);
  }

  _teardownObservers() {
    if (this._visibilityHandler && typeof document !== "undefined") {
      document.removeEventListener("visibilitychange", this._visibilityHandler);
      this._visibilityHandler = null;
    }
    if (this._intersectionObserver) {
      this._intersectionObserver.disconnect();
      this._intersectionObserver = null;
    }
  }

  _startWatchdog() {
    this._stopWatchdog();
    const now = Date.now();
    this._lastMediaTS = now;
    this._lastVideoProgressTS = now;
    this._lastVideoTime = this.video ? this.video.currentTime : -1;
    this._stallJumpTriedTS = 0;

    this._lastPageActive = true;
    this._watchdogTID = setInterval(() => {
      if (!this.isConnected || !this.video || this._recovering) {
        return;
      }
      // Only a hidden page (background tab, minimised or fully covered window)
      // stops rendering; there currentTime freezes and recovery would misfire,
      // so stand down and snap to the live edge on return. A visible window
      // without focus (operator in another app, TNS on a second monitor or a
      // video wall) keeps rendering and must keep recovering frozen tiles.
      const pageActive =
        typeof document === "undefined" ? true : !document.hidden;
      if (!pageActive) {
        this._lastPageActive = false;
        this._lastVideoProgressTS = Date.now();
        this._lastMediaTS = Date.now();
        return;
      }
      if (!this._lastPageActive) {
        this._lastPageActive = true;
        this._lastVideoProgressTS = Date.now();
        this._lastVideoTime = this.video.currentTime;
        if (this._mseJumpToLive) {
          this._mseJumpToLive();
        }
        return;
      }

      // Paused-but-should-play tiles used to skip stall recovery forever.
      if (this.video.paused) {
        this.play();
      }

      const currentNow = Date.now();

      // WebRTC-first negotiation owns its own connect/first-frame budgets and
      // always resolves (video or MSE fallback); the socket carries no media
      // meanwhile, so the generic feed/connect timeouts must not fire here.
      if (this._webrtcFirstPending) {
        this._lastMediaTS = currentNow;
        this._lastVideoProgressTS = currentNow;
        return;
      }

      // A MediaStream's currentTime keeps ticking when frames stop, so WebRTC
      // liveness comes from the receiver's decoded-frame counter instead.
      if (this.pcState === WebSocket.OPEN && this.pc) {
        this._sampleRtcFrames(this.pc);
      }

      // Transport is open but no media arrived recently: dead feed.
      if (
        (this.wsState === WebSocket.OPEN || this.pcState === WebSocket.OPEN) &&
        this._lastMediaTS > 0 &&
        currentNow - this._lastMediaTS > LIVE_FEED_TIMEOUT_MS
      ) {
        this._recoverStream("feed-timeout");
        return;
      }

      // Catch stuck initial WS/WebRTC handshakes before first frame decodes
      if (
        this.connectTS > 0 &&
        currentNow - this.connectTS > LIVE_FEED_TIMEOUT_MS &&
        this.video.readyState < 2 &&
        (this.wsState === WebSocket.CONNECTING ||
          this.pcState === WebSocket.CONNECTING)
      ) {
        this._recoverStream("connect-timeout");
        return;
      }

      const streamActive =
        this.wsState === WebSocket.OPEN || this.pcState === WebSocket.OPEN;

      // Packets can keep arriving while the decoder never reaches HAVE_CURRENT_DATA
      // (HW decoder ceiling / missing keyframe). Old logic reset the stall clock and
      // never recovered, leaving tiles on Loading forever.
      if (streamActive && this.video.readyState < 2) {
        // Packets flowing but no decodable frame yet: almost always waiting for
        // the camera's first keyframe. The feed-timeout check above already
        // catches a truly dead feed (WS open, no packets for 8s), so here we
        // can afford to wait the full long-GOP first-frame budget before
        // tearing down — this is what stops long-GOP cameras from looping on
        // Loading and never appearing.
        const firstFrameBudget = Math.max(
          LIVE_FIRST_FRAME_TIMEOUT_MS,
          LIVE_FEED_TIMEOUT_MS,
        );
        if (this.connectTS > 0 && currentNow - this.connectTS > firstFrameBudget) {
          this._noFrameRecoveries = (this._noFrameRecoveries || 0) + 1;
          this._recoverStream("no-frame");
        }
        return;
      }

      // First decoded frame — reset the no-frame streak
      if (this._noFrameRecoveries) {
        this._noFrameRecoveries = 0;
      }

      if (!streamActive) {
        this._lastVideoProgressTS = currentNow;
        return;
      }

      // Still paused after play() attempt — treat as stall candidate
      if (this.video.paused) {
        const pausedForMs = currentNow - this._lastVideoProgressTS;
        if (pausedForMs > LIVE_STALL_RECOVERY_MS) {
          this._recoverStream("paused-stall");
        }
        return;
      }

      const curTime = this.video.currentTime;
      if (Math.abs(curTime - this._lastVideoTime) > 0.01) {
        this._lastVideoTime = curTime;
        this._lastVideoProgressTS = currentNow;
        this._stallJumpTriedTS = 0;
        return;
      }

      const stalledForMs = currentNow - this._lastVideoProgressTS;
      if (stalledForMs > LIVE_STALL_RECOVERY_MS) {
        // Production VMS never tear down and visibly re-open a stream on a
        // buffer hiccup — they drop stale video and resume at the live edge.
        // When the transport is still OPEN and media is still arriving, do the
        // same: snap to live + play() FIRST, and only escalate to a full
        // reconnect if that did not unstick playback by the next tick (the
        // one-shot _stallJumpTriedTS guard). A genuinely dead feed never
        // reaches here — it trips feed-timeout/connect-timeout/no-frame above.
        const mediaArriving =
          this._lastMediaTS > 0 &&
          currentNow - this._lastMediaTS < LIVE_FEED_TIMEOUT_MS;
        if (mediaArriving && this._mseJumpToLive && !this._stallJumpTriedTS) {
          this._stallJumpTriedTS = currentNow;
          this._mseJumpToLive();
          if (this.video.paused) {
            this.play();
          }
          return;
        }
        this._stallJumpTriedTS = 0;
        this._recoverStream("stalled");
      } else if (
        stalledForMs > LIVE_STALL_RECOVERY_MS / 2 &&
        this._mseJumpToLive
      ) {
        this._mseJumpToLive();
      }
    }, LIVE_WATCHDOG_INTERVAL_MS);
  }

  _stopWatchdog() {
    if (this._watchdogTID) {
      clearInterval(this._watchdogTID);
      this._watchdogTID = 0;
    }
  }

  /**
   * Refresh the media clock while the WebRTC receiver keeps decoding frames.
   * @param {RTCPeerConnection} pc
   */
  _sampleRtcFrames(pc) {
    if (typeof pc.getStats !== "function") {
      this._lastMediaTS = Date.now();
      return;
    }
    pc.getStats()
      .then((report) => {
        if (this.pc !== pc) return;
        let frames = -1;
        report.forEach((stat) => {
          if (stat.type !== "inbound-rtp" || stat.kind !== "video") return;
          const count = Number(
            stat.framesDecoded ?? stat.framesReceived ?? stat.packetsReceived,
          );
          if (Number.isFinite(count)) frames = Math.max(frames, count);
        });
        // No counter exposed: never tear a stream down on missing telemetry.
        if (frames < 0 || frames !== this._rtcFramesSeen) {
          this._rtcFramesSeen = frames;
          this._lastMediaTS = Date.now();
        }
      })
      .catch(() => {});
  }

  /**
   * Tear down a WebRTC session that failed after it was playing and start a
   * fresh connection.
   * @param {RTCPeerConnection} pc
   */
  _dropWebrtcAndReconnect(pc) {
    if (this._rtcDisconnectTID) {
      clearTimeout(this._rtcDisconnectTID);
      this._rtcDisconnectTID = 0;
    }
    pc.close();
    if (this.pc !== pc) return;
    this.pcState = WebSocket.CLOSED;
    this.pc = null;
    this.onconnect();
  }

  /**
   * The WebRTC transport is up: swap the connect budget for the (longer)
   * first-frame budget, which only has to cover the source's next keyframe.
   * @param {RTCPeerConnection} pc
   */
  _onWebrtcTransportConnected(pc) {
    if (!this._webrtcFirstPending || this.pc !== pc) return;
    if (this._webrtcFallbackTID) {
      clearTimeout(this._webrtcFallbackTID);
    }
    this._webrtcFallbackTID = setTimeout(() => {
      this._webrtcFallbackTID = 0;
      this._fallbackFromWebrtc("no-frame");
    }, WEBRTC_FIRST_FRAME_TIMEOUT_MS);
  }

  /**
   * Abandon a WebRTC-first attempt and play the same stream over MSE on the
   * already-open signalling socket.
   * @param {string} reason
   */
  _fallbackFromWebrtc(reason) {
    if (!this._webrtcFirstPending) return;
    this._webrtcFirstPending = false;
    if (this._webrtcFallbackTID) {
      clearTimeout(this._webrtcFallbackTID);
      this._webrtcFallbackTID = 0;
    }
    this._webrtcFallbackUntil = Date.now() + WEBRTC_FALLBACK_STICKY_MS;
    console.debug("VideoRTC: WebRTC unavailable, using MSE due to", reason);

    delete this.onmessage.webrtc;
    this.pcState = WebSocket.CLOSED;
    if (this.pc) {
      const pc = this.pc;
      this.pc = null;
      pc.close();
    }

    if (this.ws && this.wsState === WebSocket.OPEN) {
      const now = Date.now();
      this.connectTS = now;
      this._lastMediaTS = now;
      this._lastVideoProgressTS = now;
      this.onmse();
    }
  }

  _recoverStream(reason) {
    if (this._recovering || !this.isConnected || !this.wsURL) {
      return;
    }
    if (this._permanentErrorURL === this.wsURL) {
      return;
    }
    this._recovering = true;
    console.debug("VideoRTC: recovering stream due to", reason);
    this.dispatchEvent(
      new CustomEvent("recovering", { detail: { reason: String(reason || "") } }),
    );
    if (this.reconnectTID) {
      clearTimeout(this.reconnectTID);
      this.reconnectTID = 0;
    }
    this.ondisconnect();
    this.reconnectTID = setTimeout(() => {
      this.reconnectTID = 0;
      this._recovering = false;
      if (this.isConnected && this.wsURL) {
        this.onconnect();
      }
    }, 250);
  }

  /**
   * Immediately reset and reconnect the live stream (e.g. from manual or
   * card-level retry).
   */
  reconnect() {
    if (this.disconnectTID) {
      clearTimeout(this.disconnectTID);
      this.disconnectTID = 0;
    }
    if (this.reconnectTID) {
      clearTimeout(this.reconnectTID);
      this.reconnectTID = 0;
    }
    this._recovering = false;
    this._reconnectAttempts = 0;
    this._permanentErrorURL = "";
    this.ondisconnect();
    if (this.isConnected && this.wsURL) {
      this.onconnect();
    }
  }

  /**
   * Creates child DOM elements. Called automatically once on `connectedCallback`.
   */
  oninit() {
    this.video = document.createElement("video");
    this.video.controls = true;
    this.video.playsInline = true;
    this.video.preload = "auto";

    this.video.style.display = "block"; // fix bottom margin 4px
    this.video.style.width = "100%";
    this.video.style.height = "100%";
    // A host style of object-fit does not reach this inner <video>, so the
    // element owns it. The `fit` attribute ("contain" | "cover") overrides it.
    this._applyFit();

    this.appendChild(this.video);

    this.video.addEventListener("error", (ev) => {
      // Ignore synthetic errors caused when video src is cleared during teardown/switch
      if (!this.video.getAttribute("src") && !this.video.srcObject) return;
      // console.warn(ev);
      const code = this.video.error ? this.video.error.code : 0;
      if (
        (code === MEDIA_ERR_DECODE || code === MEDIA_ERR_SRC_NOT_SUPPORTED) &&
        this._failUnsupportedCodec("decode-error")
      ) {
        return;
      }
      if (this.ws) this.ws.close(); // run reconnect for broken MSE stream
    });
    this.video.addEventListener("loadeddata", () => {
      this._decodedSinceConnect = true;
    });

    // Handle Picture-in-Picture events
    this.video.addEventListener("enterpictureinpicture", () => {
      // console.debug("VideoRTC: Entered Picture-in-Picture mode");
      // Cancel any pending disconnect timeout when entering PiP
      if (this.disconnectTID) {
        clearTimeout(this.disconnectTID);
        this.disconnectTID = 0;
      }
    });

    this.video.addEventListener("leavepictureinpicture", () => {
      // Ensure connection stays active after leaving PiP
      if (this.isConnected) {
        this.onconnect();
      }
    });

    // all Safari lies about supported audio codecs
    const m = window.navigator.userAgent.match(/Version\/(\d+).+Safari/);
    if (m) {
      // AAC from v13, FLAC from v14, OPUS - unsupported
      const skip = m[1] < "13" ? "mp4a.40.2" : m[1] < "14" ? "flac" : "opus";
      this.CODECS.splice(this.CODECS.indexOf(skip));
    }

    if (this.background) return;

    if (
      "hidden" in document &&
      this.visibilityCheck &&
      !this._visibilityHandler
    ) {
      this._visibilityHandler = () => {
        if (document.hidden) {
          this.disconnectedCallback();
        } else if (this.isConnected) {
          this.connectedCallback();
          if (this._mseJumpToLive) {
            this._mseJumpToLive();
          }
        }
      };
      document.addEventListener("visibilitychange", this._visibilityHandler);
    }

    if (
      "IntersectionObserver" in window &&
      this.visibilityThreshold &&
      !this._intersectionObserver
    ) {
      this._intersectionObserver = new IntersectionObserver(
        (entries) => {
          entries.forEach((entry) => {
            if (!entry.isIntersecting) {
              this.disconnectedCallback();
            } else if (this.isConnected) {
              this.connectedCallback();
            }
          });
        },
        { threshold: this.visibilityThreshold },
      );
      this._intersectionObserver.observe(this);
    }
  }

  /**
   * Connect to WebSocket. Called automatically on `connectedCallback`.
   * @return {boolean} true if the connection has started.
   */
  onconnect() {
    if (!this.isConnected || !this.wsURL || this.ws || this.pc) return false;

    if (
      this.visibilityCheck &&
      typeof document !== "undefined" &&
      !this._visibilityHandler
    ) {
      this._visibilityHandler = () => {
        if (document.hidden) {
          this.disconnectedCallback();
        } else if (this.isConnected) {
          this.connectedCallback();
          if (this._mseJumpToLive) {
            this._mseJumpToLive();
          }
        }
      };
      document.addEventListener("visibilitychange", this._visibilityHandler);
    }

    this._recovering = false;
    if (this.video) {
      this.video.playbackRate = 1.0;
    }

    // CLOSED or CONNECTING => CONNECTING
    this.wsState = WebSocket.CONNECTING;

    this.connectTS = Date.now();

    const ws = new WebSocket(this.wsURL);
    this.ws = ws;
    ws.binaryType = "arraybuffer";
    ws.addEventListener("open", () => {
      if (this.ws === ws) this.onopen();
    });
    ws.addEventListener("close", () => {
      if (this.ws === ws) this.onclose();
    });

    this._startWatchdog();

    return true;
  }

  ondisconnect() {
    this._stopWatchdog();
    if (this._rtcDisconnectTID) {
      clearTimeout(this._rtcDisconnectTID);
      this._rtcDisconnectTID = 0;
    }
    this._webrtcFirstPending = false;
    if (this._webrtcFallbackTID) {
      clearTimeout(this._webrtcFallbackTID);
      this._webrtcFallbackTID = 0;
    }
    if (this._mseCleanup) {
      this._mseCleanup();
      this._mseCleanup = null;
    }
    this._mseJumpToLive = null;
    this.ondata = null;
    this.onmessage = {};

    this.wsState = WebSocket.CLOSED;
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }

    this.pcState = WebSocket.CLOSED;
    if (this.pc) {
      this.pc.getSenders().forEach((sender) => {
        if (sender.track) sender.track.stop();
      });
      this.pc.close();
      this.pc = null;
    }

    if (this.video) {
      this.video.playbackRate = 1.0;
      this.video.srcObject = null;
      this.video.removeAttribute("src");
      this.video.load();
    }
  }

  /**
   * @returns {Array.<string>} of modes (mse, webrtc, etc.)
   */
  onopen() {
    // CONNECTING => OPEN
    this.wsState = WebSocket.OPEN;

    this.ondata = null;
    this.onmessage = {};

    const modes = [];
    let mjpegFallbackPending = false;

    this.ws.addEventListener("message", (ev) => {
      if (typeof ev.data === "string") {
        const msg = JSON.parse(ev.data);
        for (const mode in this.onmessage) {
          this.onmessage[mode](msg);
        }
        if (msg.type === "error") {
          const val = String(msg.value || "");
          if (this._webrtcFirstPending && val.indexOf("webrtc") >= 0) {
            this._fallbackFromWebrtc("error");
            return;
          }
          // A WebRTC failure is not fatal while another mode carries the
          // stream, including MSE started by a WebRTC-first fallback.
          const isWebrtcOnlyError =
            val.indexOf("webrtc") >= 0 &&
            (modes.some((m) => m !== "webrtc") || this._mseCleanup !== null);
          const handledByMjpegFallback = mjpegFallbackPending;
          mjpegFallbackPending = false;
          if (!isWebrtcOnlyError && !handledByMjpegFallback) {
            if (CODEC_MISMATCH_RE.test(val)) {
              this._permanentErrorURL = this.wsURL;
            }
            if ("localError" in this) {
              this.localError = val;
            } else {
              this.dispatchEvent(
                new CustomEvent("error", { detail: { value: val } }),
              );
            }
            if (this.ws) {
              // Closing the WS triggers progressive backoff reconnect in onclose()
              this.ws.close();
            }
          }
        }
      } else {
        this._reconnectAttempts = 0;
        if (this.ondata) {
          this.ondata(ev.data);
        }
      }
    });

    const now = Date.now();
    const hasMse = "MediaSource" in window || "ManagedMediaSource" in window;
    const hasRtc = "RTCPeerConnection" in window;
    const webrtcFirst = shouldStartWebrtcFirst({
      mode: this.mode,
      hasRtc,
      hasMse,
      fallbackUntil: this._webrtcFallbackUntil,
      now,
    });
    const webrtcOnHold =
      this._webrtcFallbackUntil > now && this.mode.indexOf("mse") >= 0 && hasMse;

    if (webrtcFirst) {
      modes.push("webrtc");
      // No MSE session yet, so a stale codec string must not outrank WebRTC.
      this.mseCodecs = "";
      this._webrtcFirstPending = true;
      this.onwebrtc();
      if (this._webrtcFallbackTID) {
        clearTimeout(this._webrtcFallbackTID);
      }
      this._webrtcFallbackTID = setTimeout(() => {
        this._webrtcFallbackTID = 0;
        this._fallbackFromWebrtc("timeout");
      }, WEBRTC_FIRST_TIMEOUT_MS);
    } else {
      if (this.mode.indexOf("mse") >= 0 && hasMse) {
        modes.push("mse");
        this.onmse();
      } else if (
        this.mode.indexOf("hls") >= 0 &&
        this.video.canPlayType("application/vnd.apple.mpegurl")
      ) {
        modes.push("hls");
        this.onhls();
      } else if (this.mode.indexOf("mp4") >= 0) {
        modes.push("mp4");
        this.onmp4();
      }

      if (!webrtcOnHold && this.mode.indexOf("webrtc") >= 0 && hasRtc) {
        modes.push("webrtc");
        this.onwebrtc();
      }
    }

    // MJPEG is the last resort behind the MSE path when WebRTC goes first.
    const mjpegAfter = webrtcFirst ? "mse" : modes[0];
    if (this.mode.indexOf("mjpeg") >= 0) {
      if (modes.length) {
        this.onmessage.mjpeg = (msg) => {
          if (msg.type !== "error" || msg.value.indexOf(mjpegAfter) !== 0) return;
          mjpegFallbackPending = true;
          delete this.onmessage.mjpeg;
          this.onmjpeg();
        };
      } else {
        modes.push("mjpeg");
        this.onmjpeg();
      }
    }

    return modes;
  }

  /**
   * @return {boolean} true if reconnection has started.
   */
  onclose() {
    if (this.wsState === WebSocket.CLOSED) return false;

    if (this._permanentErrorURL && this._permanentErrorURL === this.wsURL) {
      this.wsState = WebSocket.CLOSED;
      this.ws = null;
      this._stopWatchdog();
      return false;
    }

    // CONNECTING, OPEN => CONNECTING
    this.wsState = WebSocket.CONNECTING;
    this.ws = null;

    if (this.reconnectTID) {
      clearTimeout(this.reconnectTID);
      this.reconnectTID = 0;
    }

    const delay = computeReconnectDelayMs(
      this._reconnectAttempts,
      Date.now() - this.connectTS,
    );
    this._reconnectAttempts += 1;

    this.reconnectTID = setTimeout(() => {
      this.reconnectTID = 0;
      this.onconnect();
    }, delay);

    return true;
  }

  /**
   * A browser can advertise a codec (e.g. H.265) to go2rtc and still be unable
   * to decode it. When a non-H.264 MSE stream fails before its first frame,
   * report it like go2rtc's "codecs not matched" so the tile falls back to a
   * playable stream instead of reconnecting forever. Streams that already
   * showed frames keep the normal reconnect behaviour.
   * @param {string} reason
   * @returns {boolean} true when handled as a permanent codec failure
   */
  _failUnsupportedCodec(reason) {
    const codecs = String(this.mseCodecs || "");
    if (!codecs || this._decodedSinceConnect || !this.wsURL) return false;
    if (!NON_BASELINE_VIDEO_CODEC_RE.test(codecs)) return false;
    const val = `codecs not matched: browser cannot decode ${codecs} (${reason})`;
    this._permanentErrorURL = this.wsURL;
    if ("localError" in this) {
      this.localError = val;
    } else {
      this.dispatchEvent(new CustomEvent("error", { detail: { value: val } }));
    }
    if (this.ws) this.ws.close();
    return true;
  }

  onmse() {
    this._decodedSinceConnect = false;
    if (this._mseCleanup) {
      this._mseCleanup();
      this._mseCleanup = null;
    }

    /** @type {MediaSource} */
    let ms;
    let mseActive = true;
    let objectUrl = "";

    if ("ManagedMediaSource" in window) {
      const ManagedMS = window.ManagedMediaSource;

      ms = new ManagedMS();
      ms.addEventListener(
        "sourceopen",
        () => {
          if (!mseActive) return;
          this.send({
            type: "mse",
            value: this.codecs(ManagedMS.isTypeSupported),
          });
        },
        { once: true },
      );

      this.video.disableRemotePlayback = true;
      this.video.srcObject = ms;
    } else {
      ms = new MediaSource();
      objectUrl = URL.createObjectURL(ms);
      ms.addEventListener(
        "sourceopen",
        () => {
          URL.revokeObjectURL(objectUrl);
          objectUrl = "";
          if (!mseActive) return;
          this.send({
            type: "mse",
            value: this.codecs(MediaSource.isTypeSupported),
          });
        },
        { once: true },
      );

      this.video.src = objectUrl;
      this.video.srcObject = null;
    }

    this.play();

    this.mseCodecs = "";

    /** @type {Uint8Array[]} */
    const queue = [];
    let queuedBytes = 0;
    let lastTrimTs = Date.now();
    /** @type {SourceBuffer | null} */
    let sb = null;

    this._mseCleanup = () => {
      mseActive = false;
      queue.length = 0;
      queuedBytes = 0;
      this._mseJumpToLive = null;
      try {
        if (sb && ms && ms.readyState === "open") {
          try {
            if (sb.updating) {
              sb.abort();
            }
          } catch (err) {
            // ignore abort races during teardown
          }
          try {
            ms.removeSourceBuffer(sb);
          } catch (err) {
            // ignore already-removed SourceBuffer
          }
          try {
            if (ms.readyState === "open") {
              ms.endOfStream();
            }
          } catch (err) {
            // ignore endOfStream races
          }
        }
      } catch (err) {
        // ignore MediaSource teardown errors
      }
      sb = null;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
        objectUrl = "";
      }
      if (this.video) {
        try {
          this.video.removeAttribute("src");
          this.video.srcObject = null;
          this.video.load();
        } catch (err) {
          // ignore video element reset errors
        }
      }
    };

    this.onmessage.mse = (msg) => {
      if (msg.type !== "mse" || !mseActive || ms.readyState !== "open") return;

      this.mseCodecs = msg.value;

      try {
        sb = ms.addSourceBuffer(msg.value);
        sb.mode = "segments"; // segments or sequence
      } catch (err) {
        console.debug("VideoRTC: failed to add SourceBuffer", err);
        if (this._failUnsupportedCodec("add-sourcebuffer")) return;
        this._recoverStream("add-sourcebuffer");
        return;
      }

      const trimBuffer = (force = false) => {
        if (
          !mseActive ||
          ms.readyState !== "open" ||
          sb.updating ||
          !sb.buffered ||
          !sb.buffered.length
        ) {
          return false;
        }
        const start0 = sb.buffered.start(0);
        const end = sb.buffered.end(sb.buffered.length - 1);
        const trim = computeMseTrimRange(
          start0,
          end,
          this.video.currentTime,
          lastTrimTs,
          Date.now(),
          force,
        );
        if (!trim) {
          return false;
        }
        lastTrimTs = Date.now();
        try {
          sb.remove(trim.removeStart, trim.removeEnd);
          if (typeof ms.setLiveSeekableRange === "function") {
            ms.setLiveSeekableRange(trim.seekRangeStart, end);
          }
          return true;
        } catch (err) {
          console.debug("VideoRTC: SourceBuffer remove failed", err);
          return false;
        }
      };

      const syncPlayback = () => {
        if (!mseActive || !this.video || !sb.buffered || !sb.buffered.length) {
          return;
        }
        const start0 = sb.buffered.start(0);
        const end = sb.buffered.end(sb.buffered.length - 1);
        const action = computeLiveMsePlaybackAction(
          this.video.currentTime,
          start0,
          end,
          this.video.paused,
        );
        if (action.jumpToTime !== null) {
          this.video.currentTime = action.jumpToTime;
        }
        if (this.video.playbackRate !== 1.0) {
          this.video.playbackRate = 1.0;
        }
      };

      this._mseJumpToLive = () => {
        if (!mseActive || !this.video) return;
        try {
          if (sb.buffered && sb.buffered.length) {
            const action = computeLiveMsePlaybackAction(
              this.video.currentTime,
              sb.buffered.start(0),
              sb.buffered.end(sb.buffered.length - 1),
              false,
              MSE_LIVE_FORCE_JUMP_GAP_SEC,
            );
            if (action.jumpToTime !== null) {
              this.video.currentTime = action.jumpToTime;
            }
            this.video.playbackRate = 1.0;
          }
        } catch (err) {
          // SourceBuffer may already be detached during teardown
        }
      };

      const appendPayload = (payload, poppedBatch) => {
        if (!mseActive || ms.readyState !== "open" || sb.updating) return false;
        try {
          sb.appendBuffer(payload);
          return true;
        } catch (err) {
          if (err && err.name === "QuotaExceededError") {
            if (poppedBatch && poppedBatch.length) {
              for (let i = poppedBatch.length - 1; i >= 0; i -= 1) {
                queue.unshift(poppedBatch[i]);
                queuedBytes += poppedBatch[i].byteLength;
              }
            }
            if (!trimBuffer(true)) {
              this._recoverStream("quota");
            }
            return false;
          }
          console.debug("VideoRTC: appendBuffer error", err);
          this._recoverStream("append-error");
          return false;
        }
      };

      const drainQueue = () => {
        if (!mseActive || ms.readyState !== "open" || sb.updating) return;
        if (queue.length === 0) return;

        if (queue.length === 1) {
          const single = queue.shift();
          queuedBytes -= single.byteLength;
          appendPayload(single, [single]);
          return;
        }

        const batch = [];
        let batchBytes = 0;
        while (
          queue.length > 0 &&
          (batchBytes === 0 ||
            batchBytes + queue[0].byteLength <= MSE_COALESCE_LIMIT_BYTES)
        ) {
          const item = queue.shift();
          batch.push(item);
          batchBytes += item.byteLength;
          queuedBytes -= item.byteLength;
        }

        if (batch.length === 1) {
          appendPayload(batch[0], batch);
          return;
        }

        const merged = new Uint8Array(batchBytes);
        let offset = 0;
        for (let i = 0; i < batch.length; i += 1) {
          merged.set(batch[i], offset);
          offset += batch[i].byteLength;
        }
        appendPayload(merged, batch);
      };

      sb.addEventListener("error", () => {
        if (mseActive) {
          this._recoverStream("sourcebuffer-error");
        }
      });

      sb.addEventListener("updateend", () => {
        if (!mseActive || ms.readyState !== "open") return;
        try {
          if (sb.updating) return;

          if (sb.buffered && sb.buffered.length) {
            syncPlayback();
            if (trimBuffer(false)) {
              return;
            }
          }

          if (queue.length > 0) {
            drainQueue();
          }
        } catch (err) {
          // SourceBuffer removed during disconnect/reconnect
        }
      });

      this.ondata = (data) => {
        if (!mseActive || ms.readyState !== "open") return;
        this._lastMediaTS = Date.now();
        const chunk = new Uint8Array(data);
        if (!chunk.byteLength) return;

        try {
          if (sb.updating || queue.length > 0) {
            if (queuedBytes + chunk.byteLength > MSE_MAX_QUEUE_BYTES) {
              this._recoverStream("queue-overflow");
              return;
            }
            queue.push(chunk);
            queuedBytes += chunk.byteLength;
          } else {
            appendPayload(chunk, [chunk]);
          }
        } catch (err) {
          this._recoverStream("ondata-error");
        }
      };
    };
  }

  onwebrtc() {
    const pc = new RTCPeerConnection(this.pcConfig);

    pc.addEventListener("icecandidate", (ev) => {
      if (
        ev.candidate &&
        this.mode.indexOf("webrtc/tcp") >= 0 &&
        ev.candidate.protocol === "udp"
      )
        return;

      const candidate = ev.candidate ? ev.candidate.toJSON().candidate : "";
      this.send({ type: "webrtc/candidate", value: candidate });
    });

    pc.addEventListener("connectionstatechange", () => {
      if (pc.connectionState === "connected") {
        if (this._rtcDisconnectTID) {
          clearTimeout(this._rtcDisconnectTID);
          this._rtcDisconnectTID = 0;
        }
        // Recovered from a brief "disconnected": the tile is still showing
        // this stream, so do not rebuild it.
        if (this.pc === pc && this.pcState === WebSocket.OPEN) return;
        this._onWebrtcTransportConnected(pc);
        const tracks = pc
          .getTransceivers()
          .filter((tr) => tr.currentDirection === "recvonly") // skip inactive
          .map((tr) => tr.receiver.track);
        /** @type {HTMLVideoElement} */
        const video2 = document.createElement("video");
        video2.addEventListener("loadeddata", () => this.onpcvideo(video2), {
          once: true,
        });
        video2.srcObject = new MediaStream(tracks);
      } else if (
        pc.connectionState === "failed" ||
        pc.connectionState === "disconnected"
      ) {
        if (this.pc !== pc) {
          pc.close();
          return;
        }
        if (this._webrtcFirstPending) {
          this._fallbackFromWebrtc(`ice-${pc.connectionState}`);
          return;
        }
        if (pc.connectionState === "disconnected") {
          // ICE often recovers from a short network blip by itself; rebuilding
          // at once would reload the tile and orphan a go2rtc consumer.
          if (!this._rtcDisconnectTID) {
            this._rtcDisconnectTID = setTimeout(() => {
              this._rtcDisconnectTID = 0;
              if (this.pc === pc && pc.connectionState !== "connected") {
                this._dropWebrtcAndReconnect(pc);
              }
            }, WEBRTC_DISCONNECT_GRACE_MS);
          }
          return;
        }
        this._dropWebrtcAndReconnect(pc);
      }
    });

    this.onmessage.webrtc = (msg) => {
      switch (msg.type) {
        case "webrtc/candidate":
          if (
            this.mode.indexOf("webrtc/tcp") >= 0 &&
            msg.value.indexOf(" udp ") > 0
          )
            return;

          pc.addIceCandidate({ candidate: msg.value, sdpMid: "0" }).catch(
            (er) => {
              console.warn(er);
            },
          );
          break;
        case "webrtc/answer":
          pc.setRemoteDescription({ type: "answer", sdp: msg.value }).catch(
            (er) => {
              console.warn(er);
            },
          );
          break;
        case "error":
          if (msg.value.indexOf("webrtc/offer") < 0) return;
          pc.close();
      }
    };

    this.createOffer(pc).then((offer) => {
      this.send({ type: "webrtc/offer", value: offer.sdp });
    });

    this.pcState = WebSocket.CONNECTING;
    this.pc = pc;
  }

  /**
   * @param pc {RTCPeerConnection}
   * @return {Promise<RTCSessionDescriptionInit>}
   */
  async createOffer(pc) {
    try {
      if (this.media.indexOf("microphone") >= 0) {
        const media = await navigator.mediaDevices.getUserMedia({
          audio: true,
        });
        media.getTracks().forEach((track) => {
          pc.addTransceiver(track, { direction: "sendonly" });
        });
      }
    } catch (e) {
      console.warn(e);
    }

    for (const kind of ["video", "audio"]) {
      if (this.media.indexOf(kind) >= 0) {
        pc.addTransceiver(kind, { direction: "recvonly" });
      }
    }

    const offer = await pc.createOffer();
    await pc.setLocalDescription(offer);
    return offer;
  }

  /**
   * @param video2 {HTMLVideoElement}
   */
  onpcvideo(video2) {
    if (this.pc) {
      // Video+Audio > Video, H265 > H264, Video > Audio, WebRTC > MSE
      let rtcPriority = 0;
      let msePriority = 0;

      /** @type {MediaStream} */
      const stream = video2.srcObject;
      if (stream.getVideoTracks().length > 0) rtcPriority += 0x220;
      if (stream.getAudioTracks().length > 0) rtcPriority += 0x102;

      if (this.mseCodecs.indexOf("hvc1.") >= 0) msePriority += 0x230;
      if (this.mseCodecs.indexOf("avc1.") >= 0) msePriority += 0x210;
      if (this.mseCodecs.indexOf("mp4a.") >= 0) msePriority += 0x101;

      if (rtcPriority >= msePriority) {
        this._reconnectAttempts = 0;
        this._webrtcFirstPending = false;
        if (this._webrtcFallbackTID) {
          clearTimeout(this._webrtcFallbackTID);
          this._webrtcFallbackTID = 0;
        }
        this._webrtcFallbackUntil = 0;
        this._rtcFramesSeen = -1;
        this._lastMediaTS = Date.now();
        if (this._mseCleanup) {
          this._mseCleanup();
          this._mseCleanup = null;
        }
        this._mseJumpToLive = null;
        this.ondata = null;
        this.video.playbackRate = 1.0;
        this.video.srcObject = stream;
        this.play();

        this.pcState = WebSocket.OPEN;

        this.wsState = WebSocket.CLOSED;
        if (this.ws) {
          this.ws.close();
          this.ws = null;
        }
      } else {
        this.pcState = WebSocket.CLOSED;
        if (this.pc) {
          this.pc.close();
          this.pc = null;
        }
      }
    }

    video2.srcObject = null;
  }

  onmjpeg() {
    this.ondata = (data) => {
      this.video.controls = false;
      this.video.poster = `data:image/jpeg;base64,${VideoRTC.btoa(data)}`;
    };

    this.send({ type: "mjpeg" });
  }

  onhls() {
    this.onmessage.hls = (msg) => {
      if (msg.type !== "hls") return;

      const url = `http${this.wsURL.substring(2, this.wsURL.indexOf("/ws"))}/hls/`;
      const playlist = msg.value.replace("hls/", url);
      this.video.src = `data:application/vnd.apple.mpegurl;base64,${btoa(playlist)}`;
      this.play();
    };

    this.send({
      type: "hls",
      value: this.codecs((type) => this.video.canPlayType(type)),
    });
  }

  onmp4() {
    /** @type {HTMLCanvasElement} * */
    const canvas = document.createElement("canvas");
    /** @type {CanvasRenderingContext2D} */
    let context;

    /** @type {HTMLVideoElement} */
    const video2 = document.createElement("video");
    video2.autoplay = true;
    video2.playsInline = true;
    video2.muted = true;

    video2.addEventListener("loadeddata", () => {
      if (!context) {
        canvas.width = video2.videoWidth;
        canvas.height = video2.videoHeight;
        context = canvas.getContext("2d");
      }

      context.drawImage(video2, 0, 0, canvas.width, canvas.height);

      this.video.controls = false;
      this.video.poster = canvas.toDataURL("image/jpeg");
    });

    this.ondata = (data) => {
      video2.src = `data:video/mp4;base64,${VideoRTC.btoa(data)}`;
    };

    this.send({ type: "mp4", value: this.codecs(this.video.canPlayType) });
  }

  static btoa(buffer) {
    const bytes = new Uint8Array(buffer);
    const len = bytes.byteLength;
    let binary = "";
    for (let i = 0; i < len; i++) {
      binary += String.fromCharCode(bytes[i]);
    }
    return window.btoa(binary);
  }
}
