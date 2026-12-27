import { act, render } from "@testing-library/react";
import Hls from "hls.js";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SyncManager from "components/events/SyncManager";
import { useHlsStore, useReferencePlayerStore } from "components/events/utils";

describe("SyncManager", () => {
  const players: Hls[] = [];

  const createPlayer = () => {
    const hls = new Hls();
    // Stands in for the error recovery that the player components register
    hls.on(Hls.Events.ERROR, vi.fn());
    players.push(hls);
    return { current: hls };
  };

  afterEach(() => {
    useHlsStore.setState({ hlsRefs: [] });
    players.splice(0).forEach((hls) => hls.destroy());
  });

  it("keeps the other error listeners of a player when another player is added", () => {
    const player = createPlayer();
    const otherListeners = player.current.listeners(Hls.Events.ERROR);
    useHlsStore.setState({ hlsRefs: [player] });
    render(<SyncManager>{null}</SyncManager>);

    act(() => {
      useHlsStore.setState({ hlsRefs: [player, createPlayer()] });
    });

    const listeners = player.current.listeners(Hls.Events.ERROR);
    expect(listeners).toEqual(expect.arrayContaining(otherListeners));
    expect(listeners).toHaveLength(otherListeners.length + 1);
  });

  it("removes only its own error listeners when unmounted", () => {
    const player = createPlayer();
    const otherListeners = player.current.listeners(Hls.Events.ERROR);
    useHlsStore.setState({ hlsRefs: [player] });
    const { unmount } = render(<SyncManager>{null}</SyncManager>);

    unmount();

    expect(player.current.listeners(Hls.Events.ERROR)).toEqual(otherListeners);
  });
});

describe("SyncManager with a damaged part in one recording", () => {
  const START = 1_700_000_000_000;

  const createPlayer = (playedSeconds: number, damaged: number[] = []) => {
    const media = {
      currentTime: playedSeconds,
      paused: false,
      muted: true,
      seekable: { length: 1, start: () => 0, end: () => 15 },
      play: vi.fn(async () => {}),
      pause: vi.fn(),
    };
    const fragments = [0, 5, 10].map((start) => ({
      start,
      duration: 5,
      programDateTime: START + start * 1000,
      gap: damaged.includes(start),
    }));
    const hls = {
      media,
      latestLevelDetails: { fragments },
      latency: 1000,
      get playingDate() {
        return new Date(START + media.currentTime * 1000);
      },
      on: vi.fn(),
      off: vi.fn(),
    };
    return { media, ref: { current: hls as unknown as Hls } };
  };

  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    useHlsStore.setState({ hlsRefs: [] });
    useReferencePlayerStore.setState({ isPlaying: false });
    vi.useRealTimers();
  });

  it("waits for the other cameras after the damaged part", async () => {
    const steady = createPlayer(7);
    const waiting = createPlayer(10, [5]);
    waiting.media.paused = true;
    useHlsStore.setState({ hlsRefs: [steady.ref, waiting.ref] });
    useReferencePlayerStore.setState({ isPlaying: true });
    render(<SyncManager>{null}</SyncManager>);
    const problem = () => useHlsStore.getState().hlsRefsError.get(waiting.ref);

    await act(() => vi.advanceTimersByTimeAsync(2000));
    expect(waiting.media.currentTime).toBe(10);
    expect(waiting.media.play).not.toHaveBeenCalled();
    expect(problem()).toBe("Video segment is missing for the selected period.");

    steady.media.currentTime = 11;
    await act(() => vi.advanceTimersByTimeAsync(500));
    expect(waiting.media.currentTime).toBe(11);
    expect(waiting.media.play).toHaveBeenCalled();
    expect(problem()).toBeNull();
  });
});
