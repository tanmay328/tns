import { act, fireEvent, screen } from "@testing-library/react";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { HlsVodPlayer } from "components/player/hlsplayer/HlsVodPlayer";
import * as types from "lib/types";

// Collects every mocked Hls instance created during a test so assertions can
// reach into the instance the component is driving.
const { hlsInstances, screenfullMock } = vi.hoisted(() => ({
  hlsInstances: [] as any[],
  screenfullMock: {
    isEnabled: true,
    isFullscreen: false,
    on: vi.fn(),
    off: vi.fn(),
    toggle: vi.fn(),
  },
}));

vi.mock("screenfull", () => ({ default: screenfullMock }));

vi.mock("hls.js", () => {
  const Events = {
    MEDIA_ATTACHED: "hlsMediaAttached",
    MANIFEST_PARSED: "hlsManifestParsed",
    LEVEL_LOADED: "hlsLevelLoaded",
    FRAG_LOADED: "hlsFragLoaded",
    ERROR: "hlsError",
  };
  const ErrorDetails = {
    FRAG_GAP: "fragGap",
    BUFFER_STALLED_ERROR: "bufferStalledError",
    BUFFER_SEEK_OVER_HOLE: "bufferSeekOverHole",
    MANIFEST_LOAD_ERROR: "manifestLoadError",
  };
  const ErrorTypes = {
    NETWORK_ERROR: "networkError",
    MEDIA_ERROR: "mediaError",
  };

  class MockHls {
    media: HTMLMediaElement | null = null;

    levels: any[] = [];

    currentLevel = 0;

    handlers: Record<string, Array<(...callbackArgs: any[]) => void>> = {};

    on = vi.fn((event: string, callback: (...callbackArgs: any[]) => void) => {
      if (!this.handlers[event]) {
        this.handlers[event] = [];
      }
      this.handlers[event].push(callback);
    });

    once = vi.fn(
      (event: string, callback: (...callbackArgs: any[]) => void) => {
        if (!this.handlers[event]) {
          this.handlers[event] = [];
        }
        this.handlers[event].push(callback);
      },
    );

    off = vi.fn((event: string, callback: (...callbackArgs: any[]) => void) => {
      if (this.handlers[event]) {
        this.handlers[event] = this.handlers[event].filter(
          (cb) => cb !== callback,
        );
      }
    });

    emit = (event: string, ...args: any[]) => {
      (this.handlers[event] ?? []).forEach((cb) => cb(...args));
    };

    attachMedia = vi.fn((media: HTMLMediaElement) => {
      this.media = media;
    });

    detachMedia = vi.fn(() => {
      this.media = null;
    });

    loadSource = vi.fn();

    startLoad = vi.fn();

    stopLoad = vi.fn();

    destroy = vi.fn();

    recoverMediaError = vi.fn();

    constructor() {
      hlsInstances.push(this);
    }

    static isSupported = () => true;

    static Events = Events;

    static ErrorDetails = ErrorDetails;

    static ErrorTypes = ErrorTypes;
  }

  return { default: MockHls };
});

const mockCamera: types.Camera = {
  width: 1920,
  height: 1080,
  identifier: "camera1",
  name: "Camera 1",
  access_token: "token",
  mainstream: {
    width: 1920,
    height: 1080,
  },
  still_image: {
    refresh_interval: 0,
    available: true,
    width: 1920,
    height: 1080,
  },
  failed: false,
  is_on: true,
  connected: true,
  live_stream_available: true,
  is_recording: false,
  is_manual_recording: false,
  timelapse: false,
  notifications_configured: true,
  notifications_paused: false,
  notifications_paused_until: null,
};

const mockRecording: types.Recording = {
  id: 1,
  camera_identifier: "camera1",
  start_time: "2026-01-01T00:00:00.000000+00:00",
  start_timestamp: 1767225600,
  end_time: "2026-01-01T00:01:00.000000+00:00",
  end_timestamp: 1767225660,
  trigger_type: "object",
  trigger_id: null,
  thumbnail_path: "/thumbnail.jpg",
  hls_url: "/api/v1/hls/camera1/1/index.m3u8",
};

const latestHls = () => hlsInstances[hlsInstances.length - 1];

const renderAndPlay = () => {
  renderWithContext(
    <HlsVodPlayer camera={mockCamera} recording={mockRecording} />,
  );
  const video = screen
    .getByTestId("hls-vod-player")
    .querySelector("video") as HTMLVideoElement;
  act(() => {
    fireEvent.play(video);
  });
  return latestHls();
};

beforeEach(() => {
  hlsInstances.length = 0;
});

describe("HlsVodPlayer", () => {
  it("loads the recording source when play is pressed", () => {
    const hls = renderAndPlay();

    expect(hls.loadSource).toHaveBeenCalledWith(mockRecording.hls_url);
  });

  it("registers the MANIFEST_PARSED handler before loadSource", () => {
    const hls = renderAndPlay();

    // The shared config uses autoStartLoad: false, so the handler that calls
    // startLoad must be registered before the manifest starts loading.
    const registrationOrder = hls.on.mock.invocationCallOrder.filter(
      (_order: number, index: number) =>
        hls.on.mock.calls[index][0] === "hlsManifestParsed",
    );
    const loadSourceOrder = hls.loadSource.mock.invocationCallOrder[0];
    expect(registrationOrder.length).toBeGreaterThanOrEqual(1);
    registrationOrder.forEach((order: number) => {
      expect(order).toBeLessThan(loadSourceOrder);
    });
  });

  it("starts playback on 1st click anywhere on the thumbnail overlay", () => {
    const mp4Recording: types.Recording = {
      ...mockRecording,
      video_url: "/files/C:/recordings/event_clips/camera1/2026-12-17/1_12-00-00.mp4",
    };

    renderWithContext(
      <HlsVodPlayer camera={mockCamera} recording={mp4Recording} />,
    );
    const video = screen
      .getByTestId("hls-vod-player")
      .querySelector("video") as HTMLVideoElement;
    const playSpy = vi.spyOn(video, "play").mockResolvedValue(undefined);

    const playButton = screen.getByTestId("player-play-pause-button");
    const overlay = playButton.parentElement as HTMLElement;
    fireEvent.click(overlay);

    expect(playSpy).toHaveBeenCalledTimes(1);
  });

  it("starts loading fragments when MANIFEST_PARSED fires and resumes play cleanly on 1st click", () => {
    renderWithContext(
      <HlsVodPlayer camera={mockCamera} recording={mockRecording} />,
    );
    const video = screen
      .getByTestId("hls-vod-player")
      .querySelector("video") as HTMLVideoElement;
    const playSpy = vi.spyOn(video, "play").mockResolvedValue(undefined);
    const hls = latestHls();

    // Attached once ahead of click so 1st click does not reset MediaSource.
    expect(hls.attachMedia).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId("player-play-pause-button"));
    fireEvent.play(video);

    expect(hls.attachMedia).toHaveBeenCalledTimes(1);
    expect(hls.loadSource).toHaveBeenCalledWith(mockRecording.hls_url);

    // Without startLoad the playlist is fetched but no segments are requested.
    act(() => {
      hls.emit("hlsManifestParsed");
    });

    expect(hls.startLoad).toHaveBeenCalledWith(0);
    // Resumes paused video once manifest/data is ready without needing a 2nd click.
    expect(playSpy.mock.calls.length).toBeGreaterThanOrEqual(2);
  });

  it("assigns direct video_url natively without HLS attachMedia churn and falls back to hls_url on error", () => {
    const mp4Recording: types.Recording = {
      ...mockRecording,
      video_url: "/files/C:/recordings/event_clips/camera1/2026-12-17/1_12-00-00.mp4",
    };

    renderWithContext(
      <HlsVodPlayer camera={mockCamera} recording={mp4Recording} />,
    );
    const video = screen
      .getByTestId("hls-vod-player")
      .querySelector("video") as HTMLVideoElement;
    const playSpy = vi.spyOn(video, "play").mockResolvedValue(undefined);
    const hls = latestHls();

    expect(video.getAttribute("src")).toBe(mp4Recording.video_url);
    expect(video.getAttribute("preload")).toBe("none");
    expect(hls.attachMedia).not.toHaveBeenCalled();

    act(() => {
      fireEvent.click(screen.getByTestId("player-play-pause-button"));
      fireEvent.play(video);
    });

    expect(playSpy).toHaveBeenCalledTimes(1);
    expect(hls.loadSource).not.toHaveBeenCalled();

    video.currentTime = 22.4;
    video.load = () => {
      video.currentTime = 0;
    };
    act(() => {
      fireEvent.error(video);
    });

    expect(hls.attachMedia).toHaveBeenCalledWith(video);
    expect(hls.loadSource).toHaveBeenCalledWith(mp4Recording.hls_url);
    expect(playSpy).toHaveBeenCalledTimes(2);

    // Goes on where the file could not be played any further
    expect(video.currentTime).toBe(22.4);
    act(() => {
      hls.emit("hlsManifestParsed");
    });
    expect(hls.startLoad).toHaveBeenCalledWith(22.4);
  });

  it("offers speed, picture in picture and fullscreen with its own buttons", async () => {
    const exit = vi.fn().mockResolvedValue(undefined);
    const request = vi.fn().mockResolvedValue(undefined);
    Object.defineProperties(document, {
      pictureInPictureEnabled: { value: true, configurable: true },
      pictureInPictureElement: { value: null, configurable: true },
      exitPictureInPicture: { value: exit, configurable: true },
    });
    screenfullMock.toggle.mockClear();
    renderWithContext(
      <HlsVodPlayer camera={mockCamera} recording={mockRecording} autoPlay />,
    );
    const player = screen.getByTestId("hls-vod-player");
    const video = player.querySelector("video") as HTMLVideoElement;
    video.requestPictureInPicture = request;

    fireEvent.click(screen.getByLabelText("Playback speed"));
    fireEvent.click(screen.getByRole("menuitem", { name: "2x" }));
    expect(video.playbackRate).toBe(2);
    expect(video.defaultPlaybackRate).toBe(2);

    await act(async () => {
      fireEvent.click(screen.getByLabelText("Picture in Picture"));
    });
    expect(request).toHaveBeenCalledTimes(1);
    Object.defineProperty(document, "pictureInPictureElement", {
      value: video,
      configurable: true,
    });
    await act(async () => {
      fireEvent.click(screen.getByLabelText("Picture in Picture"));
    });
    expect(exit).toHaveBeenCalledTimes(1);

    // The video alone would lose the buttons
    fireEvent.click(screen.getByLabelText("Fullscreen"));
    expect(screenfullMock.toggle).toHaveBeenCalledWith(player);
  });
});
