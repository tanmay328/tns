import Hls, { ErrorData } from "hls.js";
import { toast } from "react-toastify";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setupHlsErrorHandling } from "components/player/hlsplayer/utils";

type FakeMedia = {
  currentTime: number;
  paused: boolean;
  seeking: boolean;
  ended: boolean;
  buffered: { length: number; start: () => number; end: () => number };
  addEventListener: () => void;
};

const makeMedia = (overrides: Partial<FakeMedia> = {}): FakeMedia => ({
  currentTime: 100,
  paused: false,
  seeking: false,
  ended: false,
  buffered: { length: 1, start: () => 90, end: () => 130 },
  addEventListener: () => {},
  ...overrides,
});

const setup = (media: FakeMedia | null) => {
  const handlers: Record<string, (event: string, data: unknown) => void> = {};
  const hls = {
    media,
    on: (event: string, handler: (event: string, data: unknown) => void) => {
      handlers[event] = handler;
    },
  };
  const hlsRef = { current: hls as unknown as Hls };
  const setHlsRefsError = vi.fn();
  setupHlsErrorHandling(hlsRef.current, {
    hlsRef,
    setHlsRefsError,
    delayedInitializationTimeoutRef: { current: undefined },
    delayedRecoveryTimeoutRef: { current: undefined },
    onReinitialize: vi.fn(),
  });
  const fail = (data: Partial<ErrorData>) =>
    handlers[Hls.Events.ERROR](Hls.Events.ERROR, {
      type: Hls.ErrorTypes.MEDIA_ERROR,
      fatal: false,
      error: new Error("stalled"),
      ...data,
    });
  return { hls, fail, setHlsRefsError };
};

const STALLED = { details: Hls.ErrorDetails.BUFFER_STALLED_ERROR };

describe("setupHlsErrorHandling", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("pushes a player that stands still although everything is buffered", () => {
    const media = makeMedia();
    const { fail, setHlsRefsError } = setup(media);
    fail(STALLED);
    vi.advanceTimersByTime(900);
    expect(media.currentTime).toBe(100);
    vi.advanceTimersByTime(200);
    expect(media.currentTime).toBeCloseTo(100.01, 5);
    expect(setHlsRefsError).not.toHaveBeenCalled();
  });

  it.each([
    ["it is paused", { paused: true }],
    ["it is seeking", { seeking: true }],
    ["it has ended", { ended: true }],
    [
      "it waits for data",
      { buffered: { length: 1, start: () => 90, end: () => 100.2 } },
    ],
    [
      "nothing is buffered here",
      { buffered: { length: 1, start: () => 110, end: () => 130 } },
    ],
  ])("leaves the player alone when %s", (_reason, state) => {
    const media = makeMedia(state);
    const { fail } = setup(media);
    fail(STALLED);
    vi.advanceTimersByTime(5000);
    expect(media.currentTime).toBe(100);
  });

  it("leaves the player alone when it moves on by itself", () => {
    const media = makeMedia();
    const { fail } = setup(media);
    fail(STALLED);
    media.currentTime = 101;
    vi.advanceTimersByTime(5000);
    expect(media.currentTime).toBe(101);
  });

  it("does not touch a video that was replaced or closed in the meantime", () => {
    const media = makeMedia();
    const { hls, fail } = setup(media);
    fail(STALLED);
    hls.media = null;
    vi.advanceTimersByTime(5000);
    expect(media.currentTime).toBe(100);
    expect(() => setup(null).fail(STALLED)).not.toThrow();
  });
});

describe("a damaged picture", () => {
  const DECODE_ERROR = 3;

  const setupRecording = ({ live = false } = {}) => {
    const video = document.createElement("video");
    const state = { error: null as { code: number } | null, paused: true };
    Object.defineProperties(video, {
      error: { get: () => state.error },
      paused: { get: () => state.paused },
    });
    video.play = vi.fn(async () => {
      state.paused = false;
      video.dispatchEvent(new Event("play"));
    });
    const fragments = [0, 5, 10].map((start) => ({ start, gap: false }));
    const handlers: Record<
      string,
      Array<(event: string, data: any) => void>
    > = {};
    const emit = (event: string, data: unknown) =>
      (handlers[event] ?? []).forEach((handler) => handler(event, data));
    const hls = {
      media: null as HTMLMediaElement | null,
      latestLevelDetails: { live, fragments },
      on: (event: string, handler: (event: string, data: any) => void) => {
        handlers[event] = [...(handlers[event] ?? []), handler];
      },
      trigger: vi.fn(emit),
      attachMedia: vi.fn((media: HTMLMediaElement) => {
        hls.media = media;
        emit(Hls.Events.MEDIA_ATTACHING, { media });
      }),
      // A new source resets all of this in a browser
      detachMedia: vi.fn(() => {
        emit(Hls.Events.MEDIA_DETACHING, {});
        hls.media = null;
        Object.assign(state, { error: null, paused: true });
        video.playbackRate = 1;
        video.currentTime = 0;
      }),
      startLoad: vi.fn(),
      stopLoad: vi.fn(),
      recoverMediaError: vi.fn(),
    };
    const hlsRef = { current: hls as unknown as Hls };
    const setHlsRefsError = vi.fn();
    setupHlsErrorHandling(hlsRef.current, {
      hlsRef,
      setHlsRefsError,
      delayedInitializationTimeoutRef: { current: undefined },
      delayedRecoveryTimeoutRef: { current: undefined },
      onReinitialize: vi.fn(),
    });
    hls.attachMedia(video);

    const stopAt = (position: number, code = DECODE_ERROR) => {
      video.currentTime = position;
      Object.assign(state, { error: { code }, paused: true });
      video.dispatchEvent(new Event("error"));
      video.dispatchEvent(new Event("pause"));
    };
    const loadTracks = (start: number, ...names: string[]) => {
      emit(Hls.Events.FRAG_LOADING, { frag: { sn: start / 5, start } });
      emit(Hls.Events.FRAG_LOADING, { frag: { sn: "initSegment", start: 0 } });
      emit(Hls.Events.FRAG_PARSING_INIT_SEGMENT, {
        tracks: Object.fromEntries(names.map((name) => [name, {}])),
      });
    };
    const bufferUntil = (end: number) =>
      Object.defineProperty(video, "buffered", {
        configurable: true,
        value: { length: 1, start: () => 0, end: () => end },
      });
    return {
      video,
      state,
      hls,
      fragments,
      stopAt,
      setHlsRefsError,
      loadTracks,
      bufferUntil,
      emit,
    };
  };

  beforeEach(() => {
    vi.useFakeTimers();
    vi.spyOn(toast, "warning").mockReturnValue("id");
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it("is skipped at the same speed, and the viewer is told", () => {
    const { video, hls, fragments, stopAt, setHlsRefsError } = setupRecording();
    video.play();
    video.playbackRate = 5;
    stopAt(3.2);

    expect(hls.detachMedia).toHaveBeenCalledTimes(1);
    expect(hls.attachMedia).toHaveBeenLastCalledWith(video);
    expect(hls.startLoad).toHaveBeenCalledWith(5);
    expect(video.currentTime).toBe(5);
    expect(video.playbackRate).toBe(5);
    expect(video.paused).toBe(false);
    expect(fragments.map(({ gap }) => gap)).toEqual([true, false, false]);
    expect(toast.warning).toHaveBeenCalledWith(
      "Skipped a damaged part of the recording.",
      expect.anything(),
    );
    expect(hls.trigger).toHaveBeenCalledWith(
      Hls.Events.ERROR,
      expect.objectContaining({
        details: Hls.ErrorDetails.BUFFER_SEEK_OVER_HOLE,
        fatal: false,
      }),
    );
    expect(setHlsRefsError).not.toHaveBeenCalled();
  });

  it("is skipped again when the next part is damaged too", () => {
    const { video, fragments, stopAt } = setupRecording();
    video.play();
    stopAt(3.2);
    // Browsers round the position they are given
    stopAt(4.999999);

    expect(video.currentTime).toBe(10);
    expect(video.paused).toBe(false);
    expect(fragments.map(({ gap }) => gap)).toEqual([true, true, false]);
  });

  it("does not start a video that the user had paused", () => {
    const { video, state, stopAt } = setupRecording();
    video.play();
    state.paused = true;
    video.dispatchEvent(new Event("pause"));
    stopAt(3.2);

    expect(video.currentTime).toBe(5);
    expect(video.paused).toBe(true);
  });

  it("ends a finished recording, which can then be played from elsewhere", () => {
    const { video, hls, stopAt } = setupRecording();
    video.play();
    stopAt(12);
    vi.advanceTimersByTime(10000);

    expect(hls.detachMedia).not.toHaveBeenCalled();
    expect(hls.recoverMediaError).not.toHaveBeenCalled();
    expect(toast.warning).toHaveBeenCalledWith(
      "The rest of this recording is damaged.",
      expect.anything(),
    );

    video.currentTime = 7;
    video.dispatchEvent(new Event("seeking"));
    expect(hls.startLoad).toHaveBeenLastCalledWith(7);
    expect(video.currentTime).toBe(7);

    stopAt(12);
    video.play();
    expect(hls.startLoad).toHaveBeenLastCalledWith(0);
    expect(video.paused).toBe(false);
  });

  it("at the end of a running recording is tried again when more has arrived", () => {
    const { video, hls, fragments, stopAt } = setupRecording({ live: true });
    video.play();
    stopAt(12);
    expect(hls.detachMedia).not.toHaveBeenCalled();
    vi.advanceTimersByTime(5000);
    expect(hls.recoverMediaError).toHaveBeenCalledTimes(1);

    fragments.push({ start: 15, gap: false });
    stopAt(12);
    expect(video.currentTime).toBe(15);
  });

  it("does not matter for other errors or for a video that is no longer shown", () => {
    const { hls, stopAt } = setupRecording();
    stopAt(3.2, 4);
    expect(hls.detachMedia).not.toHaveBeenCalled();

    hls.detachMedia();
    stopAt(3.2);
    expect(hls.attachMedia).toHaveBeenCalledTimes(1);
    expect(hls.startLoad).not.toHaveBeenCalled();
  });

  describe("where the sound begins or ends", () => {
    const APPEND_ERROR = {
      type: Hls.ErrorTypes.MEDIA_ERROR,
      details: Hls.ErrorDetails.BUFFER_APPEND_ERROR,
      fatal: true,
      error: new Error("SourceBuffer does not exist"),
    };

    const setupChange = () => {
      const player = setupRecording();
      player.video.play();
      player.video.playbackRate = 5;
      player.bufferUntil(5);
      player.loadTracks(0, "audiovideo", "tracks");
      // In this order, HLS.js reports the error before it tells the tracks
      player.emit(Hls.Events.ERROR, APPEND_ERROR);
      player.loadTracks(5, "video");
      return player;
    };

    it("plays until there, and goes on behind it without an error", async () => {
      const { video, hls, setHlsRefsError } = setupChange();
      await Promise.resolve();
      expect(hls.stopLoad).toHaveBeenCalledTimes(1);
      video.currentTime = 3;
      video.dispatchEvent(new Event("timeupdate"));
      expect(hls.detachMedia).not.toHaveBeenCalled();

      video.currentTime = 4.9;
      video.dispatchEvent(new Event("waiting"));
      expect(hls.startLoad).toHaveBeenLastCalledWith(5.1);
      expect(video.currentTime).toBe(5.1);
      expect(video.playbackRate).toBe(5);
      expect(video.paused).toBe(false);

      vi.advanceTimersByTime(10000);
      expect(hls.recoverMediaError).not.toHaveBeenCalled();
      expect(setHlsRefsError).not.toHaveBeenCalled();
      expect(toast.warning).not.toHaveBeenCalled();
    });

    it("loads again when the user goes to a part that is not there", () => {
      const { video, hls } = setupChange();
      video.currentTime = 2;
      video.dispatchEvent(new Event("seeking"));
      expect(hls.startLoad).not.toHaveBeenCalled();
      video.currentTime = 12;
      video.dispatchEvent(new Event("seeking"));
      expect(hls.startLoad).toHaveBeenLastCalledWith(12);
    });

    it("does nothing when only the format changes", async () => {
      const { hls, loadTracks, emit } = setupRecording();
      loadTracks(0, "audiovideo");
      loadTracks(5, "audiovideo");
      expect(hls.stopLoad).not.toHaveBeenCalled();
      emit(Hls.Events.ERROR, APPEND_ERROR);
      await Promise.resolve();
      vi.advanceTimersByTime(5000);
      expect(hls.recoverMediaError).toHaveBeenCalledTimes(1);
    });
  });
});
