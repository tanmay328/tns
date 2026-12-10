import { act, fireEvent, screen } from "@testing-library/react";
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
    const ok = await uploadCachedSnapshot("cam_alpha", jpegBlob);
    expect(ok).toBe(true);
    expect(capturedContentType).toBe("image/jpeg");
    expect(capturedBytes).toBe(4);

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

    const fetchSpy = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(
        new Response(JSON.stringify({ success: true }), { status: 200 }),
      );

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
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy.mock.calls[0][0]).toContain(
      "/api/v1/camera/camera1/snapshot/cache",
    );

    // Unmounting <3s after settle upload skips duplicate upload
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    unmount();
    await act(async () => {
      await Promise.resolve();
    });
    expect(fetchSpy).toHaveBeenCalledTimes(1);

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
    expect(fetchSpy).toHaveBeenCalledTimes(2);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(3100);
    });
    secondMount.unmount();
    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(fetchSpy).toHaveBeenCalledTimes(3);
  });

  it("CustomControls shows Starting recording... feedback while manual recording wakes camera", () => {
    const { rerender } = renderWithContext(
      <CustomControls
        isVisible
        onManualRecording={vi.fn()}
        isRecording={false}
        manualRecordingLoading
      />,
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
});
