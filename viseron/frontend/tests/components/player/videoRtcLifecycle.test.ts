import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  LIVE_DETACH_GRACE_MS,
  LIVE_STALL_RECOVERY_MS,
  LIVE_WATCHDOG_INTERVAL_MS,
  VideoRTC,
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

  it("uses a short grace instead of holding abandoned pulls for 30s", () => {
    expect(LIVE_DETACH_GRACE_MS).toBeGreaterThan(0);
    expect(LIVE_DETACH_GRACE_MS).toBeLessThanOrEqual(5000);
  });
});
