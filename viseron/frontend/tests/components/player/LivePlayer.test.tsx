import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, describe, expect, it, vi } from "vitest";

import { CustomControls } from "components/player/CustomControls";
import {
  LivePlayer,
  captureVideoFrameJpeg,
  findLiveVideoElement,
  uploadCachedSnapshot,
} from "components/player/liveplayer/LivePlayer";
import {
  MSE_KEEP_BUFFER_SEC,
  MSE_LIVE_EDGE_TARGET_SEC,
  MSE_LIVE_FORCE_JUMP_GAP_SEC,
  MSE_LIVE_JUMP_GAP_SEC,
  MSE_MAX_BUFFER_SEC,
  MSE_TRIM_INTERVAL_MS,
  RECONNECT_MAX_DELAY_MS,
  RECONNECT_MIN_DELAY_MS,
  computeLiveMsePlaybackAction,
  computeMseTrimRange,
  computeReconnectDelayMs,
  isLocalOrPrivateHost,
} from "components/player/liveplayer/video-rtc.js";
import { viseronAPI } from "lib/api/client";
import {
  computeGridConnectDelayMs,
  isLiveSrcIncompatible,
  resetIncompatibleLiveSrcs,
  resolveLiveStreamMedia,
  resolveLiveStreamMode,
} from "lib/streamUtils";
import * as types from "lib/types";

vi.mock("screenfull", () => ({
  default: { isEnabled: false, on: vi.fn(), off: vi.fn() },
}));

vi.mock("components/player/liveplayer/video-stream.js", () => ({}));

const camera: types.Camera = {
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
  notifications_configured: false,
  notifications_paused: false,
  notifications_paused_until: null,
};

function makeMockVideo(
  width: number,
  height: number,
  readyState = 2,
): HTMLVideoElement {
  const video = document.createElement("video");
  Object.defineProperty(video, "videoWidth", {
    configurable: true,
    value: width,
  });
  Object.defineProperty(video, "videoHeight", {
    configurable: true,
    value: height,
  });
  Object.defineProperty(video, "readyState", {
    configurable: true,
    value: readyState,
  });
  return video;
}

describe("LivePlayer fullscreen and View-First snapshot upload", () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    resetIncompatibleLiveSrcs();
  });

  it("toggles player fullscreen without the Fullscreen API", () => {
    const onPlayerFullscreenChange = vi.fn();
    renderWithContext(
      <LivePlayer
        camera={camera}
        src="/live?src=camera1"
        onPlayerFullscreenChange={onPlayerFullscreenChange}
      />,
    );
    const container = screen.getByRole("button", { name: "Video player" });
    fireEvent.touchStart(container);

    fireEvent.click(screen.getByRole("button", { name: "Fullscreen" }));

    expect(onPlayerFullscreenChange).toHaveBeenLastCalledWith(true);

    fireEvent.click(screen.getByRole("button", { name: "Exit fullscreen" }));

    expect(onPlayerFullscreenChange).toHaveBeenLastCalledWith(false);
    expect(container).toHaveStyle({ position: "relative" });
  });

  it("findLiveVideoElement locates direct video and shadowRoot video elements", () => {
    expect(findLiveVideoElement(null)).toBeNull();

    const directHost = document.createElement("div");
    const directVideo = document.createElement("video");
    directHost.appendChild(directVideo);
    expect(findLiveVideoElement(directHost)).toBe(directVideo);

    const shadowWrapper = document.createElement("div");
    const customEl = document.createElement("div");
    const shadow = customEl.attachShadow({ mode: "open" });
    const shadowVideo = document.createElement("video");
    shadow.appendChild(shadowVideo);
    shadowWrapper.appendChild(customEl);
    expect(findLiveVideoElement(shadowWrapper)).toBe(shadowVideo);
  });

  it("captureVideoFrameJpeg downscales to <=640px JPEG at 0.82 and handles invalid/tainted states", async () => {
    const unreadyVideo = makeMockVideo(1920, 1080, 1);
    expect(await captureVideoFrameJpeg(unreadyVideo)).toBeNull();

    const zeroVideo = makeMockVideo(0, 1080, 2);
    expect(await captureVideoFrameJpeg(zeroVideo)).toBeNull();

    const drawImageMock = vi.fn();
    const toBlobMock = vi.fn(
      (callback: BlobCallback, type?: string, quality?: number) => {
        expect(type).toBe("image/jpeg");
        expect(quality).toBe(0.82);
        callback(new Blob([new Uint8Array([0xff, 0xd8, 0xff])], { type }));
      },
    );

    const originalCreateElement = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((
      tagName: string,
    ) => {
      if (tagName.toLowerCase() === "canvas") {
        const canvas = originalCreateElement("canvas");
        canvas.getContext = vi.fn(() => ({
          drawImage: drawImageMock,
        })) as unknown as typeof canvas.getContext;
        canvas.toBlob = toBlobMock as unknown as typeof canvas.toBlob;
        return canvas;
      }
      return originalCreateElement(tagName);
    }) as typeof document.createElement);

    const hdVideo = makeMockVideo(1920, 1080, 2);
    const blob = await captureVideoFrameJpeg(hdVideo);
    expect(blob).not.toBeNull();
    expect(drawImageMock).toHaveBeenCalledWith(hdVideo, 0, 0, 640, 360);

    // Missing 2D context returns null safely
    vi.spyOn(document, "createElement").mockImplementation(((
      tagName: string,
    ) => {
      if (tagName.toLowerCase() === "canvas") {
        const canvas = originalCreateElement("canvas");
        canvas.getContext = vi.fn(() => null);
        return canvas;
      }
      return originalCreateElement(tagName);
    }) as typeof document.createElement);
    expect(await captureVideoFrameJpeg(hdVideo)).toBeNull();

    // Tainted canvas SecurityError returns null safely
    vi.spyOn(document, "createElement").mockImplementation(((
      tagName: string,
    ) => {
      if (tagName.toLowerCase() === "canvas") {
        const canvas = originalCreateElement("canvas");
        canvas.getContext = vi.fn(() => ({
          drawImage: drawImageMock,
        })) as unknown as typeof canvas.getContext;
        canvas.toBlob = vi.fn(() => {
          throw new DOMException(
            "Tainted canvases may not be exported",
            "SecurityError",
          );
        }) as unknown as typeof canvas.toBlob;
        return canvas;
      }
      return originalCreateElement(tagName);
    }) as typeof document.createElement);
    expect(await captureVideoFrameJpeg(hdVideo)).toBeNull();
  });

  it("uploadCachedSnapshot posts JPEG to /snapshot/cache and swallows errors gracefully", async () => {
    let capturedContentType: string | null = null;
    let capturedBytes = 0;
    server.use(
      http.post(
        `${API_BASE_URL}/camera/cam_alpha/snapshot/cache`,
        async ({ request }) => {
          capturedContentType = request.headers.get("content-type");
          const buf = await request.arrayBuffer();
          capturedBytes = buf.byteLength;
          return HttpResponse.json({ success: true, cached: true });
        },
      ),
    );

    const jpegBlob = new Blob([new Uint8Array([0xff, 0xd8, 0xff, 0xd9])], {
      type: "image/jpeg",
    });
    const postSpy = vi.spyOn(viseronAPI, "post");
    const ok = await uploadCachedSnapshot("cam_alpha", jpegBlob);
    expect(ok).toBe(true);
    expect(capturedContentType).toBe("image/jpeg");
    expect(capturedBytes).toBe(4);
    // The shared client is what attaches the auth header; a bare fetch was 401.
    expect(postSpy).toHaveBeenCalledWith(
      "/camera/cam_alpha/snapshot/cache",
      jpegBlob,
      expect.anything(),
    );
    postSpy.mockRestore();

    server.use(
      http.post(`${API_BASE_URL}/camera/cam_alpha/snapshot/cache`, () =>
        HttpResponse.error(),
      ),
    );
    expect(await uploadCachedSnapshot("cam_alpha", jpegBlob)).toBe(false);
  });

  it("captures on playback settle (~600ms) and on unmount only when >=3s elapsed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    vi.setSystemTime(new Date("2026-12-10T10:00:00Z"));

    const originalCreateElement = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((
      tagName: string,
    ) => {
      if (tagName.toLowerCase() === "canvas") {
        const canvas = originalCreateElement("canvas");
        canvas.getContext = vi.fn(() => ({
          drawImage: vi.fn(),
        })) as unknown as typeof canvas.getContext;
        canvas.toBlob = ((cb: BlobCallback) => {
          cb(
            new Blob([new Uint8Array([0xff, 0xd8, 0xff])], {
              type: "image/jpeg",
            }),
          );
        }) as unknown as typeof canvas.toBlob;
        return canvas;
      }
      return originalCreateElement(tagName);
    }) as typeof document.createElement);

    const uploadSpy = vi
      .spyOn(viseronAPI, "post")
      .mockResolvedValue({ data: { success: true } });

    const { container, unmount } = renderWithContext(
      <LivePlayer camera={camera} src="/live?src=camera1" />,
    );
    const streamEl = container.querySelector("video-stream")!;
    streamEl.appendChild(makeMockVideo(1280, 720, 2));

    // Playback becomes ready -> triggers 600ms settle capture
    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("status", { detail: { value: "playing" } }),
      );
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(650);
    });
    expect(uploadSpy).toHaveBeenCalledTimes(1);
    expect(uploadSpy.mock.calls[0][0]).toBe("/camera/camera1/snapshot/cache");

    // Unmounting <3s after settle upload skips duplicate upload
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    unmount();
    await act(async () => {
      await Promise.resolve();
    });
    expect(uploadSpy).toHaveBeenCalledTimes(1);

    // Fresh mount: settle uploads at 600ms, then unmount after >=3s uploads final frame
    const secondMount = renderWithContext(
      <LivePlayer camera={camera} src="/live?src=camera1" />,
    );
    const streamEl2 = secondMount.container.querySelector("video-stream")!;
    streamEl2.appendChild(makeMockVideo(1280, 720, 2));
    act(() => {
      streamEl2.dispatchEvent(
        new CustomEvent("status", { detail: { value: "RTC" } }),
      );
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(650);
    });
    expect(uploadSpy).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3100);
    });
    secondMount.unmount();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(uploadSpy).toHaveBeenCalledTimes(3);
  });

  it("CustomControls shows Starting recording... feedback while manual recording wakes camera", () => {
    // Manual recording changes server storage, so only a Super Admin sees it.
    const { rerender } = renderWithContext(
      <CustomControls
        isVisible
        onManualRecording={vi.fn()}
        isRecording={false}
        manualRecordingLoading
      />,
      {
        user: {
          id: "admin-1",
          name: "Admin",
          username: "admin",
          role: "admin",
          assigned_cameras: null,
          preferences: null,
        },
      },
    );
    expect(screen.getByTestId("manual-recording-button")).toHaveAttribute(
      "aria-label",
      "Starting recording...",
    );

    rerender(
      <CustomControls
        isVisible
        onManualRecording={vi.fn()}
        isRecording
        manualRecordingLoading
      />,
    );
    expect(screen.getByTestId("manual-recording-button")).toHaveAttribute(
      "aria-label",
      "Updating recording...",
    );
  });

  it("uses the sub stream in a grid while the camera loses video, but not when large or HD is chosen", async () => {
    server.use(
      http.get(`${API_BASE_URL}/system/recording_quality`, () =>
        HttpResponse.json({
          judged: 3,
          poor: ["camera1", "camera3"],
          not_saved: ["camera3"],
          on_sub_stream: ["camera4"],
          cause: "network",
        }),
      ),
    );
    const tile = (
      tiles: number,
      mode: "auto" | "main",
      shown: types.Camera = camera,
    ) => (
      <LivePlayer
        camera={shown}
        src="main"
        subSrc="sub"
        preferredTier="main"
        streamQualityMode={mode}
        totalTiles={tiles}
      />
    );
    const { container } = renderWithContext(
      <>
        {tile(4, "auto")}
        {tile(1, "auto")}
        {tile(4, "main")}
        {tile(4, "auto", { ...camera, identifier: "camera2" })}
        {tile(4, "auto", { ...camera, identifier: "camera3" })}
        {tile(4, "auto", { ...camera, identifier: "camera4" })}
      </>,
    );
    const sources = () =>
      Array.from(container.querySelectorAll("video-stream")).map(
        (element) => (element as HTMLElement & { src: string }).src,
      );
    expect(sources()).toEqual(Array(6).fill("main"));
    await waitFor(() =>
      expect(sources()).toEqual(["sub", "main", "main", "main", "main", "sub"]),
    );
  });

  it("automatically falls back from subSrc to main src if substream errors", async () => {
    const { container } = renderWithContext(
      <LivePlayer
        camera={camera}
        src="/live?src=camera1"
        subSrc="/live?src=camera1__sub"
        preferredTier="sub"
        streamQualityMode="auto"
        showTierBadge
      />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      src: string;
    };
    expect(streamEl.src).toBe("/live?src=camera1__sub");
    expect(streamEl).toHaveAttribute("data-stream-tier", "sub");

    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("status", {
          detail: { value: "Connection failed" },
        }),
      );
    });

    await act(async () => {
      await new Promise<void>((resolve) => {
        setTimeout(resolve, 20);
      });
    });

    expect(streamEl.src).toBe("/live?src=camera1");
    expect(streamEl).toHaveAttribute("data-stream-tier", "main");
  });

  it("switches to the substream when the browser cannot decode the main codec", async () => {
    const { container } = renderWithContext(
      <LivePlayer
        camera={camera}
        src="/live?src=camera1"
        subSrc="/live?src=camera1__sub"
        preferredTier="main"
        streamQualityMode="main"
        showTierBadge
      />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      src: string;
    };
    expect(streamEl.src).toBe("/live?src=camera1");

    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("error", {
          detail: {
            value: "mse: streams: codecs not matched: video:H265 => video:H264",
          },
        }),
      );
    });
    await act(async () => {
      await new Promise<void>((resolve) => {
        setTimeout(resolve, 20);
      });
    });

    expect(streamEl.src).toBe("/live?src=camera1__sub");
    expect(streamEl).toHaveAttribute("data-stream-tier", "sub");
    expect(isLiveSrcIncompatible("/live?src=camera1")).toBe(true);
  });

  it("explains a codec mismatch and does not auto-retry without a substream", async () => {
    vi.useFakeTimers();
    const { container } = renderWithContext(
      <LivePlayer camera={camera} src="/live?src=camera1" />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      src: string;
      reconnect?: () => void;
    };
    const reconnect = vi.fn();
    streamEl.reconnect = reconnect;

    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("error", {
          detail: { value: "mse: streams: codecs not matched: video:H265" },
        }),
      );
    });
    expect(
      screen.getByText(/can't decode this stream's video codec/i),
    ).toBeTruthy();
    act(() => {
      vi.advanceTimersByTime(60_000);
    });
    expect(reconnect).not.toHaveBeenCalled();
    expect(streamEl.src).toBe("/live?src=camera1");
  });

  it("keeps loading spinner on MSE status until first video frame renders", () => {
    const { container } = renderWithContext(
      <LivePlayer camera={camera} src="/live?src=camera1" showTierBadge />,
    );
    const streamEl = container.querySelector("video-stream")!;
    const unreadyVideo = makeMockVideo(704, 576, 0);
    streamEl.appendChild(unreadyVideo);

    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("status", { detail: { value: "MSE" } }),
      );
    });
    // Still waiting for keyframe -> spinner remains visible
    expect(container.querySelector(".MuiCircularProgress-root")).not.toBeNull();

    act(() => {
      unreadyVideo.dispatchEvent(new Event("loadeddata"));
    });
    // First frame decoded -> spinner disappears
    expect(container.querySelector(".MuiCircularProgress-root")).toBeNull();
  });

  it("staggers initial grid connection via connectDelayMs and applies streamMode", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    const { container } = renderWithContext(
      <LivePlayer
        camera={camera}
        src="/live?src=camera1"
        subSrc="/live?src=camera1__sub"
        preferredTier="sub"
        streamQualityMode="auto"
        connectDelayMs={400}
        streamMode="mse,hls,mjpeg"
      />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      src?: string;
      mode?: string;
    };

    expect(streamEl.src).toBeUndefined();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(400);
    });
    expect(streamEl.mode).toBe("mse,hls,mjpeg");
    expect(streamEl.src).toBe("/live?src=camera1__sub");
  });

  it("computes grid stagger delays, multi-cam MSE mode, and local LAN host detection", () => {
    expect(computeGridConnectDelayMs(0, 4)).toBe(0);
    expect(computeGridConnectDelayMs(3, 16)).toBe(0);
    expect(computeGridConnectDelayMs(4, 16)).toBe(400);
    expect(computeGridConnectDelayMs(8, 16)).toBe(800);
    expect(computeGridConnectDelayMs(15, 16)).toBe(1200);
    expect(computeGridConnectDelayMs(60, 64)).toBe(4000);

    // WebRTC-first at every grid size; MSE is the in-socket fallback.
    for (const totalTiles of [0, 1, 4, 16, 64]) {
      expect(resolveLiveStreamMode({ totalTiles, isFullscreen: false })).toBe(
        "webrtc,mse,hls",
      );
    }
    expect(
      resolveLiveStreamMode({
        totalTiles: 16,
        isFullscreen: false,
        slotIndex: 8,
      }),
    ).toBe("webrtc,mse,hls");
    expect(resolveLiveStreamMode({ totalTiles: 16, isFullscreen: true })).toBe(
      "webrtc,mse,hls",
    );
    // Muted grid tiles skip audio; single view / fullscreen keep it.
    expect(resolveLiveStreamMedia({ totalTiles: 16 })).toBe("video");
    expect(resolveLiveStreamMedia({ totalTiles: 4 })).toBe("video,audio");
    expect(resolveLiveStreamMedia({ totalTiles: 16, isFullscreen: true })).toBe(
      "video,audio",
    );

    expect(isLocalOrPrivateHost("localhost")).toBe(true);
    expect(isLocalOrPrivateHost("127.0.0.1")).toBe(true);
    expect(isLocalOrPrivateHost("192.168.11.75")).toBe(true);
    expect(isLocalOrPrivateHost("10.0.0.5")).toBe(true);
    expect(isLocalOrPrivateHost("172.16.0.2")).toBe(true);
    expect(isLocalOrPrivateHost("nvr.local")).toBe(true);
    expect(isLocalOrPrivateHost("cameras.example.com")).toBe(false);
  });

  it("ignores synthetic empty-src video error when switching HD/SD/AUTO tiers", () => {
    const { container, rerender } = renderWithContext(
      <LivePlayer
        camera={camera}
        src="/live?src=camera1"
        subSrc="/live?src=camera1__sub"
        preferredTier="sub"
        streamQualityMode="auto"
        showTierBadge
      />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      src?: string;
    };
    const innerVideo = makeMockVideo(704, 576, 2);
    streamEl.appendChild(innerVideo);

    // Switch from AUTO (SD) to HD (main): video has no src/srcObject during teardown
    rerender(
      <LivePlayer
        camera={camera}
        src="/live?src=camera1"
        subSrc="/live?src=camera1__sub"
        preferredTier="sub"
        streamQualityMode="main"
        showTierBadge
      />,
    );
    expect(streamEl.src).toBe("/live?src=camera1");

    act(() => {
      innerVideo.dispatchEvent(new Event("error"));
    });
    expect(screen.queryByText("Connection failed")).toBeNull();
  });

  it("only ever skips to the live edge and never changes playback speed", () => {
    expect(MSE_LIVE_EDGE_TARGET_SEC).toBeLessThan(MSE_LIVE_FORCE_JUMP_GAP_SEC);
    expect(MSE_LIVE_FORCE_JUMP_GAP_SEC).toBeLessThan(MSE_LIVE_JUMP_GAP_SEC);

    // Within the gap: leave playback alone (no slow-down, no speed-up).
    for (const end of [10.05, 10.5, 10.0 + MSE_LIVE_JUMP_GAP_SEC]) {
      const action = computeLiveMsePlaybackAction(10.0, 5.0, end, false);
      expect(action.jumpToTime).toBeNull();
      expect(action).not.toHaveProperty("targetPlaybackRate");
    }

    // Any lag past the gap skips to just behind the newest frame.
    for (const end of [11.5, 12.5, 16.0]) {
      const action = computeLiveMsePlaybackAction(10.0, 5.0, end, false);
      expect(action.jumpToTime).toBeCloseTo(end - MSE_LIVE_EDGE_TARGET_SEC, 5);
      expect(action.lagSec).toBeCloseTo(end - 10.0, 5);
      expect(action).not.toHaveProperty("targetPlaybackRate");
    }

    // Playhead before the buffered start skips forward.
    const behindStart = computeLiveMsePlaybackAction(2.0, 8.0, 12.0, false);
    expect(behindStart.jumpToTime).toBeCloseTo(
      12.0 - MSE_LIVE_EDGE_TARGET_SEC,
      5,
    );

    // The skip target never lands before the buffer on a short buffer.
    const shortBuffer = computeLiveMsePlaybackAction(1.0, 9.9, 10.1, false);
    expect(shortBuffer.jumpToTime).toBeCloseTo(9.9, 5);

    // Explicit skips (tab return / stall) use the smaller force gap.
    expect(
      computeLiveMsePlaybackAction(10.0, 5.0, 10.9, false).jumpToTime,
    ).toBeNull();
    expect(
      computeLiveMsePlaybackAction(
        10.0,
        5.0,
        10.9,
        false,
        MSE_LIVE_FORCE_JUMP_GAP_SEC,
      ).jumpToTime,
    ).toBeCloseTo(10.9 - MSE_LIVE_EDGE_TARGET_SEC, 5);

    // Paused or empty buffers are left alone.
    expect(computeLiveMsePlaybackAction(10, 5, 16, true).jumpToTime).toBeNull();
    expect(computeLiveMsePlaybackAction(10, 5, 5, false).jumpToTime).toBeNull();
  });

  it("throttles MSE buffer trimming and preserves playhead safety margin", () => {
    const now = 50_000;
    // Skipped if buffer <= MSE_MAX_BUFFER_SEC
    expect(
      computeMseTrimRange(0, MSE_MAX_BUFFER_SEC - 1, 8.5, 0, now, false),
    ).toBeNull();

    // Skipped if trimmed too recently
    expect(
      computeMseTrimRange(
        0,
        MSE_MAX_BUFFER_SEC + 5,
        14.0,
        now - MSE_TRIM_INTERVAL_MS + 100,
        now,
        false,
      ),
    ).toBeNull();

    // Trims safely behind currentTime once interval elapsed & buffer > threshold
    const trim = computeMseTrimRange(
      0,
      20.0,
      19.0,
      now - MSE_TRIM_INTERVAL_MS - 10,
      now,
      false,
    );
    expect(trim).toEqual({
      removeStart: 0,
      removeEnd: 20.0 - MSE_KEEP_BUFFER_SEC,
      seekRangeStart: 20.0 - MSE_KEEP_BUFFER_SEC,
    });

    // Does not evict active frames if playhead lagged far behind end
    expect(computeMseTrimRange(0, 20.0, 0.5, 0, now, false)).toBeNull();

    // Force trim (QuotaExceededError path) bypasses interval check
    expect(computeMseTrimRange(0, 6.0, 5.5, now, now, true)).toEqual({
      removeStart: 0,
      removeEnd: 5.0,
      seekRangeStart: 5.0,
    });

    // Force trim may proceed even when playhead lag blocked normal trim
    expect(computeMseTrimRange(0, 20.0, 0.5, 0, now, true)).toEqual({
      removeStart: 0,
      removeEnd: 19.0,
      seekRangeStart: 0.3,
    });
  });

  it("computes progressive reconnect backoff delays and exposes manual Retry on every card", () => {
    expect(computeReconnectDelayMs(0, 0)).toBe(RECONNECT_MIN_DELAY_MS);
    expect(computeReconnectDelayMs(1, 0)).toBe(4000);
    expect(computeReconnectDelayMs(2, 0)).toBe(8000);
    expect(computeReconnectDelayMs(3, 0)).toBe(RECONNECT_MAX_DELAY_MS);
    expect(computeReconnectDelayMs(0, 1200)).toBe(800);
    expect(computeReconnectDelayMs(0, 1800)).toBe(500);

    const onRetry = vi.fn();
    const { container } = renderWithContext(
      <LivePlayer camera={camera} src="/live?src=camera1" onRetry={onRetry} />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      reconnect?: () => void;
    };
    const reconnectSpy = vi.fn();
    streamEl.reconnect = reconnectSpy;

    const cardRetryBtn = screen.getByTestId("live-player-retry-button");
    fireEvent.click(cardRetryBtn);

    expect(reconnectSpy).toHaveBeenCalledTimes(1);
    expect(onRetry).toHaveBeenCalledTimes(1);
  });

  it("renders unavailable retry overlay (hiding raw MSE status) and auto-retries failed/disconnected streams", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: false });
    const onAutoRetry = vi.fn();

    const { container, rerender } = renderWithContext(
      <LivePlayer
        camera={{ ...camera, connected: false }}
        src="/live?src=camera1"
        onAutoRetry={onAutoRetry}
      />,
    );
    const streamEl = container.querySelector("video-stream") as HTMLElement & {
      reconnect?: () => void;
    };
    const reconnectSpy = vi.fn();
    streamEl.reconnect = reconnectSpy;

    // Even if go2rtc sent "MSE" while disconnected, overlay shows human label + Retry button
    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("status", { detail: { value: "MSE" } }),
      );
    });
    const overlay = screen.getByTestId("live-player-unavailable-overlay");
    expect(overlay).toHaveTextContent("Camera Disconnected");
    expect(overlay).toHaveTextContent("Retrying automatically...");
    expect(overlay).not.toHaveTextContent(/^MSE$/);
    expect(
      screen.getByTestId("live-player-retry-overlay-button"),
    ).toBeInTheDocument();

    // Disconnected camera triggers backend + player auto-retry after 5000ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(onAutoRetry).toHaveBeenCalledTimes(1);
    expect(reconnectSpy).toHaveBeenCalledTimes(1);

    // Connected camera hitting a go2rtc stream error auto-retries in 3000ms
    rerender(
      <LivePlayer
        camera={{ ...camera, connected: true }}
        src="/live?src=camera1"
        onAutoRetry={onAutoRetry}
      />,
    );
    act(() => {
      streamEl.dispatchEvent(
        new CustomEvent("error", { detail: { value: "Connection failed" } }),
      );
    });
    expect(
      screen.getByTestId("live-player-unavailable-overlay"),
    ).toHaveTextContent("Connection failed");

    reconnectSpy.mockClear();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(3000);
    });
    expect(reconnectSpy).toHaveBeenCalledTimes(1);
  });
});
