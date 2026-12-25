import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  LIVE_DETACH_GRACE_MS,
  LIVE_FEED_TIMEOUT_MS,
  LIVE_STALL_RECOVERY_MS,
  LIVE_WATCHDOG_INTERVAL_MS,
  VideoRTC,
  WEBRTC_DISCONNECT_GRACE_MS,
  WEBRTC_FALLBACK_STICKY_MS,
  WEBRTC_FIRST_FRAME_TIMEOUT_MS,
  WEBRTC_FIRST_TIMEOUT_MS,
  shouldStartWebrtcFirst,
} from "components/player/liveplayer/video-rtc.js";

class TestVideoRTC extends VideoRTC {}
if (!customElements.get("test-video-rtc")) {
  customElements.define("test-video-rtc", TestVideoRTC);
}

/** The internal surface these tests drive, decoupled from the public typing. */
interface PlayerInternals {
  video: unknown;
  wsURL: string;
  wsState: number;
  _lastMediaTS: number;
  _stallJumpTriedTS: number;
  _mseJumpToLive: (() => void) | null;
  _startWatchdog: () => void;
  _stopWatchdog: () => void;
  _recoverStream: (reason: string) => void;
  ondisconnect: () => void;
  play: () => void;
}

interface StubVideo {
  currentTime: number;
  paused: boolean;
  readyState: number;
  playbackRate: number;
  seekable: { length: number };
  play: () => Promise<void>;
  removeAttribute: (name: string) => void;
  load: () => void;
}

function mountPlayer(): {
  node: HTMLElement;
  el: PlayerInternals;
  video: StubVideo;
} {
  const node = document.createElement("test-video-rtc");
  document.body.appendChild(node);
  const el = node as unknown as PlayerInternals;
  const video: StubVideo = {
    currentTime: 10,
    paused: false,
    readyState: 4,
    playbackRate: 1,
    seekable: { length: 0 },
    play: () => Promise.resolve(),
    removeAttribute: () => {},
    load: () => {},
  };
  el.video = video;
  return { node, el, video };
}

describe("VideoRTC stall handling (skip to live instead of reconnecting)", () => {
  let node: HTMLElement;
  let el: PlayerInternals;
  let video: StubVideo;
  let jump: ReturnType<typeof vi.fn<() => void>>;
  let recover: ReturnType<typeof vi.fn<(reason: string) => void>>;

  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(document, "hasFocus").mockReturnValue(true);
    ({ node, el, video } = mountPlayer());
    el.wsURL = "ws://localhost/live?src=cam";
    el.wsState = WebSocket.OPEN;
    jump = vi.fn<() => void>();
    recover = vi.fn<(reason: string) => void>();
    el._mseJumpToLive = jump;
    el._recoverStream = recover;
    el._startWatchdog();
  });

  afterEach(() => {
    el._stopWatchdog();
    node.remove();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const tick = () => {
    // Media keeps arriving (transport is healthy); only playback is stuck.
    el._lastMediaTS = Date.now();
    vi.advanceTimersByTime(LIVE_WATCHDOG_INTERVAL_MS);
  };

  it("snaps to the live edge first and only reconnects if still stuck", () => {
    expect(LIVE_WATCHDOG_INTERVAL_MS * 2).toBeGreaterThan(
      LIVE_STALL_RECOVERY_MS,
    );
    tick(); // soft stall: nudge to live
    expect(recover).not.toHaveBeenCalled();
    const softJumps = jump.mock.calls.length;

    tick(); // hard stall: jump first, no teardown
    expect(jump.mock.calls.length).toBeGreaterThan(softJumps);
    expect(recover).not.toHaveBeenCalled();
    expect(el._stallJumpTriedTS).toBeGreaterThan(0);

    tick(); // the jump did not help: escalate to a reconnect once
    expect(recover).toHaveBeenCalledWith("stalled");
    expect(el._stallJumpTriedTS).toBe(0);
  });

  it("never reconnects when the snap to live gets playback moving", () => {
    tick();
    tick(); // hard stall -> jump first
    expect(el._stallJumpTriedTS).toBeGreaterThan(0);

    video.currentTime = 25; // playback resumed at the live edge
    tick();
    expect(el._stallJumpTriedTS).toBe(0);
    expect(recover).not.toHaveBeenCalled();
  });

  it("still reconnects a dead feed via feed-timeout (no media arriving)", () => {
    vi.advanceTimersByTime(LIVE_WATCHDOG_INTERVAL_MS * 3);
    expect(recover).toHaveBeenCalledWith("feed-timeout");
  });

  it("keeps recovering while visible but unfocused (operator in another app)", () => {
    vi.spyOn(document, "hasFocus").mockReturnValue(false);
    tick();
    tick();
    tick();
    expect(recover).toHaveBeenCalledWith("stalled");
  });

  it("stands down while hidden and snaps to live once visible again", () => {
    const hidden = vi.spyOn(document, "hidden", "get").mockReturnValue(true);
    vi.advanceTimersByTime(LIVE_WATCHDOG_INTERVAL_MS * 5);
    expect(recover).not.toHaveBeenCalled();
    expect(jump).not.toHaveBeenCalled();

    hidden.mockReturnValue(false);
    vi.advanceTimersByTime(LIVE_WATCHDOG_INTERVAL_MS);
    expect(jump).toHaveBeenCalledTimes(1);
    expect(recover).not.toHaveBeenCalled();
  });
});

describe("VideoRTC release on removal (demand-gated live pulls)", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("releases the stream shortly after a tile is really removed", () => {
    const { node, el } = mountPlayer();
    el.wsState = WebSocket.OPEN;
    const disconnect = vi.fn<() => void>();
    el.ondisconnect = disconnect;

    node.remove();
    vi.advanceTimersByTime(LIVE_DETACH_GRACE_MS - 1);
    expect(disconnect).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(disconnect).toHaveBeenCalledTimes(1);
  });

  it("keeps the stream when a tile is only moved in the DOM", () => {
    const { node, el } = mountPlayer();
    el.wsState = WebSocket.OPEN;
    const disconnect = vi.fn<() => void>();
    el.ondisconnect = disconnect;
    el.play = vi.fn<() => void>();

    const newParent = document.createElement("div");
    document.body.appendChild(newParent);
    newParent.appendChild(node); // detach + reattach in the same task

    vi.advanceTimersByTime(LIVE_DETACH_GRACE_MS * 5);
    expect(disconnect).not.toHaveBeenCalled();
    newParent.remove();
  });

  it("skips back to live with a cushion on reattach instead of the raw buffer end", () => {
    const { node, el, video } = mountPlayer();
    const jump = vi.fn<() => void>();
    el._mseJumpToLive = jump;
    el.play = vi.fn<() => void>();
    el.ondisconnect = vi.fn<() => void>();
    video.currentTime = 3;

    const newParent = document.createElement("div");
    document.body.appendChild(newParent);
    newParent.appendChild(node);

    expect(jump).toHaveBeenCalled();
    expect(video.currentTime).toBe(3);
    newParent.remove();
  });

  it("uses a short grace instead of holding abandoned pulls for 30s", () => {
    expect(LIVE_DETACH_GRACE_MS).toBeGreaterThan(0);
    expect(LIVE_DETACH_GRACE_MS).toBeLessThanOrEqual(5000);
  });
});

interface WebrtcInternals extends PlayerInternals {
  ws: unknown;
  pc: unknown;
  pcState: number;
  mode: string;
  media: string;
  mseCodecs: string;
  _webrtcFirstPending: boolean;
  _webrtcFallbackUntil: number;
  onopen: () => string[];
  onmse: () => void;
  onwebrtc: () => void;
  onpcvideo: (video2: unknown) => void;
  _onWebrtcTransportConnected: (pc: unknown) => void;
}

interface FakeSocket {
  close: ReturnType<typeof vi.fn>;
  send: ReturnType<typeof vi.fn>;
  addEventListener: (type: string, fn: (ev: { data: unknown }) => void) => void;
  emit: (data: unknown) => void;
}

function makeSocket(): FakeSocket {
  const handlers: ((ev: { data: unknown }) => void)[] = [];
  return {
    close: vi.fn(),
    send: vi.fn(),
    addEventListener: (type, fn) => {
      if (type === "message") handlers.push(fn);
    },
    emit: (data) => handlers.forEach((fn) => fn({ data })),
  };
}

describe("shouldStartWebrtcFirst", () => {
  const base = {
    mode: "webrtc,mse,hls",
    hasRtc: true,
    hasMse: true,
    fallbackUntil: 0,
    now: 1000,
  };

  it("goes WebRTC-first only when both paths are available", () => {
    expect(shouldStartWebrtcFirst(base)).toBe(true);
    expect(shouldStartWebrtcFirst({ ...base, hasRtc: false })).toBe(false);
    expect(shouldStartWebrtcFirst({ ...base, hasMse: false })).toBe(false);
    expect(shouldStartWebrtcFirst({ ...base, mode: "mse,hls" })).toBe(false);
    expect(shouldStartWebrtcFirst({ ...base, mode: "webrtc" })).toBe(false);
  });

  it("holds WebRTC off while a recent fallback is sticky", () => {
    expect(shouldStartWebrtcFirst({ ...base, fallbackUntil: 5000 })).toBe(
      false,
    );
    expect(shouldStartWebrtcFirst({ ...base, fallbackUntil: 999 })).toBe(true);
  });
});

describe("VideoRTC WebRTC-first live with MSE fallback", () => {
  let node: HTMLElement;
  let el: WebrtcInternals;
  let socket: FakeSocket;
  let onmse: ReturnType<typeof vi.fn<() => void>>;
  let onwebrtc: ReturnType<typeof vi.fn<() => void>>;

  beforeEach(() => {
    vi.useFakeTimers();
    // The player only feature-detects these; it never constructs them here.
    vi.stubGlobal("MediaSource", vi.fn());
    vi.stubGlobal("RTCPeerConnection", vi.fn());
    vi.spyOn(console, "debug").mockImplementation(() => {});
    ({ node } = mountPlayer());
    el = node as unknown as WebrtcInternals;
    el.wsURL = "ws://localhost/live?src=cam__sub";
    el.mode = "webrtc,mse,hls";
    onmse = vi.fn<() => void>();
    onwebrtc = vi.fn<() => void>(() => {
      el.pc = { close: vi.fn(), getSenders: () => [] };
    });
    el.onmse = onmse;
    el.onwebrtc = onwebrtc;
    el.play = vi.fn<() => void>();
    socket = makeSocket();
    el.ws = socket;
  });

  afterEach(() => {
    el.ondisconnect();
    node.remove();
    vi.unstubAllGlobals();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("negotiates WebRTC alone, with no parallel MSE consumer", () => {
    expect(el.onopen()).toEqual(["webrtc"]);
    expect(onwebrtc).toHaveBeenCalledTimes(1);
    expect(onmse).not.toHaveBeenCalled();
    expect(el._webrtcFirstPending).toBe(true);
  });

  it("falls back to MSE on the same socket when WebRTC times out", () => {
    el.onopen();
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS - 1);
    expect(onmse).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(onmse).toHaveBeenCalledTimes(1);
    expect(socket.close).not.toHaveBeenCalled();
    expect(el.pc).toBeNull();
    expect(el._webrtcFallbackUntil).toBeGreaterThan(Date.now());
  });

  it("falls back immediately when go2rtc rejects the WebRTC offer", () => {
    el.onopen();
    socket.emit(
      JSON.stringify({
        type: "error",
        value: "webrtc/offer: codecs not matched",
      }),
    );
    expect(onmse).toHaveBeenCalledTimes(1);
    expect(socket.close).not.toHaveBeenCalled();
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS);
    expect(onmse).toHaveBeenCalledTimes(1);
  });

  it("reconnects straight to MSE while the fallback is sticky, then retries WebRTC", () => {
    el.onopen();
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS);
    onmse.mockClear();
    onwebrtc.mockClear();

    el.ws = makeSocket();
    expect(el.onopen()).toEqual(["mse"]);
    expect(onmse).toHaveBeenCalledTimes(1);
    expect(onwebrtc).not.toHaveBeenCalled();

    vi.advanceTimersByTime(WEBRTC_FALLBACK_STICKY_MS);
    el.ondisconnect();
    onmse.mockClear();
    el.ws = makeSocket();
    expect(el.onopen()).toEqual(["webrtc"]);
    expect(onmse).not.toHaveBeenCalled();
  });

  it("gives a connected transport the longer first-frame budget", () => {
    expect(WEBRTC_FIRST_FRAME_TIMEOUT_MS).toBeGreaterThan(
      WEBRTC_FIRST_TIMEOUT_MS,
    );
    el.onopen();
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS - 1000);
    el._onWebrtcTransportConnected(el.pc);
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS);
    expect(onmse).not.toHaveBeenCalled();
    vi.advanceTimersByTime(
      WEBRTC_FIRST_FRAME_TIMEOUT_MS - WEBRTC_FIRST_TIMEOUT_MS,
    );
    expect(onmse).toHaveBeenCalledTimes(1);
  });

  it("keeps the watchdog from tearing down a tile mid-negotiation", () => {
    vi.spyOn(document, "hasFocus").mockReturnValue(true);
    const recover = vi.fn<(reason: string) => void>();
    el._recoverStream = recover;
    el.onopen();
    el._startWatchdog();
    el._onWebrtcTransportConnected(el.pc);
    vi.advanceTimersByTime(WEBRTC_FIRST_FRAME_TIMEOUT_MS - 1);
    expect(recover).not.toHaveBeenCalled();
    el._stopWatchdog();
  });

  it("keeps WebRTC once video arrives and closes the signalling socket", () => {
    el.mseCodecs = "hvc1.1.6.L153.B0";
    el.onopen();
    const stream = {
      getVideoTracks: () => [{}],
      getAudioTracks: () => [],
    };
    el.onpcvideo({ srcObject: stream });
    expect(el.pcState).toBe(WebSocket.OPEN);
    expect(socket.close).toHaveBeenCalled();
    expect(el._webrtcFirstPending).toBe(false);
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS * 2);
    expect(onmse).not.toHaveBeenCalled();
  });
});

describe("VideoStream error routing (WebRTC errors never fail a tile MSE can carry)", () => {
  let node: HTMLElement;
  let el: WebrtcInternals & { _mseCleanup: (() => void) | null };
  let socket: FakeSocket;
  let errors: string[];

  beforeEach(async () => {
    await import("components/player/liveplayer/video-stream");
    vi.useFakeTimers();
    vi.stubGlobal("MediaSource", vi.fn());
    vi.stubGlobal("RTCPeerConnection", vi.fn());
    vi.spyOn(console, "debug").mockImplementation(() => {});
    node = document.createElement("video-stream");
    document.body.appendChild(node);
    el = node as unknown as typeof el;
    el.wsURL = "ws://localhost/live?src=cam__sub";
    el.mode = "webrtc,mse,hls";
    el.play = vi.fn<() => void>();
    el.onwebrtc = vi.fn<() => void>(() => {
      el.pc = { close: vi.fn(), getSenders: () => [] };
    });
    el.onmse = vi.fn<() => void>(() => {
      el._mseCleanup = () => {};
    });
    errors = [];
    node.addEventListener("error", (ev: Event) => {
      errors.push(
        String((ev as CustomEvent<{ value?: string }>).detail?.value),
      );
    });
    socket = makeSocket();
    el.ws = socket;
    el.onopen();
  });

  afterEach(() => {
    el.ondisconnect();
    node.remove();
    vi.unstubAllGlobals();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const emitError = (value: string) =>
    socket.emit(JSON.stringify({ type: "error", value }));

  it("falls back to MSE without reporting a tile error", () => {
    emitError("webrtc/offer: codecs not matched");
    expect(el.onmse).toHaveBeenCalledTimes(1);
    expect(errors).toEqual([]);
    expect(socket.close).not.toHaveBeenCalled();
  });

  it("ignores a late WebRTC error once MSE carries the stream", () => {
    vi.advanceTimersByTime(WEBRTC_FIRST_TIMEOUT_MS);
    expect(el.onmse).toHaveBeenCalledTimes(1);
    emitError("webrtc: ice failed");
    expect(errors).toEqual([]);
    expect(socket.close).not.toHaveBeenCalled();
  });

  it("still reports a real stream error once", () => {
    emitError("streams: source unavailable");
    expect(errors).toEqual(["streams: source unavailable"]);
    expect(socket.close).toHaveBeenCalled();
  });
});

describe("VideoRTC WebRTC disconnect grace", () => {
  interface FakePc {
    connectionState: string;
    close: ReturnType<typeof vi.fn>;
    fire: (state: string) => void;
  }

  function makePc(): FakePc & Record<string, unknown> {
    const listeners: Record<string, (() => void)[]> = {};
    const pc = {
      connectionState: "new",
      close: vi.fn(),
      addEventListener: (type: string, fn: () => void) => {
        (listeners[type] ||= []).push(fn);
      },
      addTransceiver: () => {},
      getTransceivers: () => [],
      getSenders: () => [],
      createOffer: () => Promise.resolve({ sdp: "v=0" }),
      setLocalDescription: () => Promise.resolve(),
      fire: (state: string) => {
        pc.connectionState = state;
        (listeners.connectionstatechange || []).forEach((fn) => fn());
      },
    };
    return pc;
  }

  let node: HTMLElement;
  let el: WebrtcInternals & { onconnect: () => boolean };
  let pc: ReturnType<typeof makePc>;
  let reconnect: ReturnType<typeof vi.fn<() => boolean>>;

  beforeEach(() => {
    vi.useFakeTimers();
    pc = makePc();
    vi.stubGlobal(
      "RTCPeerConnection",
      // eslint-disable-next-line prefer-arrow-callback -- called with `new`
      vi.fn(function FakeRTCPeerConnection() {
        return pc;
      }),
    );
    ({ node } = mountPlayer());
    el = node as unknown as WebrtcInternals & { onconnect: () => boolean };
    el.ws = makeSocket();
    el.media = "video";
    (el as unknown as { onmessage: object }).onmessage = {};
    el.onwebrtc();
    // The session already won and is playing.
    el.pcState = WebSocket.OPEN;
    el._webrtcFirstPending = false;
    reconnect = vi.fn<() => boolean>(() => true);
    el.onconnect = reconnect;
  });

  afterEach(() => {
    node.remove();
    vi.unstubAllGlobals();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("rides out a brief disconnect without reloading the tile", () => {
    pc.fire("disconnected");
    vi.advanceTimersByTime(WEBRTC_DISCONNECT_GRACE_MS - 1);
    pc.fire("connected");
    vi.advanceTimersByTime(WEBRTC_DISCONNECT_GRACE_MS * 2);
    expect(reconnect).not.toHaveBeenCalled();
    expect(pc.close).not.toHaveBeenCalled();
    expect(el.pc).toBe(pc);
  });

  it("rebuilds the session when the disconnect does not recover", () => {
    pc.fire("disconnected");
    vi.advanceTimersByTime(WEBRTC_DISCONNECT_GRACE_MS);
    expect(pc.close).toHaveBeenCalled();
    expect(reconnect).toHaveBeenCalledTimes(1);
    expect(el.pc).toBeNull();
  });

  it("rebuilds at once when the transport fails outright", () => {
    pc.fire("failed");
    expect(pc.close).toHaveBeenCalled();
    expect(reconnect).toHaveBeenCalledTimes(1);
  });
});

describe("VideoRTC WebRTC frozen-feed detection", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  async function runWithFrames(nextFrames: () => number) {
    vi.useFakeTimers();
    vi.spyOn(document, "hasFocus").mockReturnValue(true);
    const { node, video } = mountPlayer();
    const el = node as unknown as WebrtcInternals;
    el.wsURL = "ws://localhost/live?src=cam__sub";
    el.wsState = WebSocket.CLOSED;
    el.pcState = WebSocket.OPEN;
    el.pc = {
      close: vi.fn(),
      getStats: () =>
        Promise.resolve([
          { type: "inbound-rtp", kind: "video", framesDecoded: nextFrames() },
        ]),
    };
    const recover = vi.fn<(reason: string) => void>();
    el._recoverStream = recover;
    el._startWatchdog();
    for (let i = 0; i < 5; i += 1) {
      // A MediaStream clock keeps advancing even when frames stop.
      video.currentTime += LIVE_WATCHDOG_INTERVAL_MS / 1000;
      // eslint-disable-next-line no-await-in-loop -- watchdog ticks must run in order
      await vi.advanceTimersByTimeAsync(LIVE_WATCHDOG_INTERVAL_MS);
    }
    el._stopWatchdog();
    node.remove();
    return recover;
  }

  it("reconnects a WebRTC tile whose decoded-frame count stops moving", async () => {
    expect(LIVE_WATCHDOG_INTERVAL_MS * 5).toBeGreaterThan(
      LIVE_FEED_TIMEOUT_MS + LIVE_WATCHDOG_INTERVAL_MS,
    );
    const recover = await runWithFrames(() => 100);
    expect(recover).toHaveBeenCalledWith("feed-timeout");
  });

  it("leaves a WebRTC tile alone while frames keep decoding", async () => {
    let frames = 0;
    const recover = await runWithFrames(() => {
      frames += 15;
      return frames;
    });
    expect(recover).not.toHaveBeenCalled();
  });
});

describe("VideoRTC codec mismatch is permanent for that source", () => {
  let node: HTMLElement;
  let el: WebrtcInternals & {
    _mseCleanup: (() => void) | null;
    _permanentErrorURL: string;
    onclose: () => boolean;
    onconnect: () => boolean;
    reconnect: () => void;
    reconnectTID: number;
  };
  let socket: FakeSocket;
  let errors: string[];

  beforeEach(async () => {
    await import("components/player/liveplayer/video-stream");
    vi.useFakeTimers();
    vi.stubGlobal("MediaSource", vi.fn());
    vi.stubGlobal("RTCPeerConnection", vi.fn());
    vi.spyOn(console, "debug").mockImplementation(() => {});
    node = document.createElement("video-stream");
    document.body.appendChild(node);
    el = node as unknown as typeof el;
    el.wsURL = "ws://localhost/live?src=cam";
    el.mode = "mse";
    el.play = vi.fn<() => void>();
    el.onmse = vi.fn<() => void>(() => {
      el._mseCleanup = () => {};
    });
    errors = [];
    node.addEventListener("error", (ev: Event) => {
      errors.push(
        String((ev as CustomEvent<{ value?: string }>).detail?.value),
      );
    });
    socket = makeSocket();
    el.ws = socket;
    el.onopen();
  });

  afterEach(() => {
    el.ondisconnect();
    node.remove();
    vi.unstubAllGlobals();
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  const mismatch =
    "mse: streams: codecs not matched: video:H265 => video:H264, audio:AAC";

  it("reports the error once and never schedules a reconnect", () => {
    socket.emit(JSON.stringify({ type: "error", value: mismatch }));
    expect(errors).toEqual([mismatch]);
    expect(socket.close).toHaveBeenCalled();

    const onconnect = vi.spyOn(el, "onconnect");
    expect(el.onclose()).toBe(false);
    expect(el.reconnectTID).toBe(0);
    vi.advanceTimersByTime(60_000);
    expect(onconnect).not.toHaveBeenCalled();
  });

  it("still backs off and reconnects after an ordinary stream error", () => {
    socket.emit(
      JSON.stringify({ type: "error", value: "streams: source unavailable" }),
    );
    const onconnect = vi.spyOn(el, "onconnect").mockReturnValue(true);
    expect(el.onclose()).toBe(true);
    vi.advanceTimersByTime(60_000);
    expect(onconnect).toHaveBeenCalled();
  });

  it("clears the block on a manual reconnect or a new source", () => {
    socket.emit(JSON.stringify({ type: "error", value: mismatch }));
    expect(el._permanentErrorURL).toBe("ws://localhost/live?src=cam");
    vi.spyOn(el, "onconnect").mockReturnValue(true);
    el.reconnect();
    expect(el._permanentErrorURL).toBe("");

    el._permanentErrorURL = el.wsURL;
    (el as unknown as { src: string }).src = "ws://localhost/live?src=cam__sub";
    expect(el._permanentErrorURL).toBe("");
  });
});

describe("VideoRTC advertised-but-undecodable codec", () => {
  let node: HTMLElement;
  let el: PlayerInternals & {
    mseCodecs: string;
    ws: unknown;
    _decodedSinceConnect: boolean;
    _permanentErrorURL: string;
    _failUnsupportedCodec: (reason: string) => boolean;
  };
  let errors: string[];

  beforeEach(async () => {
    await import("components/player/liveplayer/video-stream");
    vi.spyOn(console, "debug").mockImplementation(() => {});
    node = document.createElement("video-stream");
    document.body.appendChild(node);
    el = node as unknown as typeof el;
    el.wsURL = "ws://localhost/live?src=cam";
    el.ws = { close: vi.fn() };
    errors = [];
    node.addEventListener("error", (ev: Event) => {
      errors.push(
        String((ev as CustomEvent<{ value?: string }>).detail?.value),
      );
    });
  });

  afterEach(() => {
    node.remove();
    vi.restoreAllMocks();
  });

  it("reports an H.265 stream that fails before its first frame as a codec mismatch", () => {
    el.mseCodecs = 'video/mp4; codecs="hvc1.1.6.L153.B0"';
    el._decodedSinceConnect = false;
    expect(el._failUnsupportedCodec("decode-error")).toBe(true);
    expect(errors).toHaveLength(1);
    expect(errors[0]).toMatch(/codecs not matched/);
    expect(el._permanentErrorURL).toBe("ws://localhost/live?src=cam");
  });

  it("leaves H.264 and already-playing streams on the normal reconnect path", () => {
    el.mseCodecs = 'video/mp4; codecs="avc1.4D4028"';
    expect(el._failUnsupportedCodec("decode-error")).toBe(false);

    el.mseCodecs = 'video/mp4; codecs="hvc1.1.6.L153.B0"';
    el._decodedSinceConnect = true;
    expect(el._failUnsupportedCodec("decode-error")).toBe(false);

    el.mseCodecs = "";
    el._decodedSinceConnect = false;
    expect(el._failUnsupportedCodec("decode-error")).toBe(false);
    expect(errors).toEqual([]);
    expect(el._permanentErrorURL).toBe("");
  });
});
