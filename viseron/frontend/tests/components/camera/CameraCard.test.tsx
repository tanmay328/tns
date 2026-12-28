import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import { CameraCard } from "components/camera/CameraCard";
import { FailedCameraCard } from "components/camera/FailedCameraCard";
import queryClient from "lib/api/client";
import * as types from "lib/types";

// IntersectionObserver only reports visibility after the first render
const { onScreenStore } = vi.hoisted(() => {
  const listeners = new Set<() => void>();
  return {
    onScreenStore: {
      value: false,
      subscribe(listener: () => void) {
        listeners.add(listener);
        return () => listeners.delete(listener);
      },
      set(value: boolean) {
        this.value = value;
        listeners.forEach((listener) => listener());
      },
    },
  };
});

vi.mock("hooks/UseOnScreen", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    default: function useOnScreenMock() {
      return useSyncExternalStore(
        (listener: () => void) => onScreenStore.subscribe(listener),
        () => onScreenStore.value,
      );
    },
  };
});

afterEach(() => {
  onScreenStore.value = false;
  queryClient.clear();
  vi.restoreAllMocks();
});

const adminUser: types.AuthUserResponse = {
  id: "admin-1",
  name: "Admin",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

const readUser: types.AuthUserResponse = {
  id: "read-1",
  name: "Viewer",
  username: "viewer",
  role: "read",
  assigned_cameras: null,
  preferences: null,
};

const renderCameraCard = () =>
  renderWithContext(<CameraCard camera_identifier="camera1" buttons={false} />);

/** Answer requests for the picture once send() was called. */
function snapshotAnswer(
  headers: Record<string, string> = {},
  camera = "camera1",
) {
  let send = () => {};
  const allowed = new Promise<void>((resolve) => {
    send = resolve;
  });
  const answer = { requests: 0, send };
  server.use(
    http.get(`${API_BASE_URL}/camera/${camera}/snapshot`, async () => {
      answer.requests += 1;
      await allowed;
      return HttpResponse.arrayBuffer(new Uint8Array([0xff, 0xd8]).buffer, {
        headers: { "Content-Type": "image/jpeg", ...headers },
      });
    }),
  );
  return answer;
}

let pictures = 0;
beforeEach(() => {
  pictures = 0;
  URL.createObjectURL = vi.fn(() => {
    pictures += 1;
    return `blob:${pictures}`;
  });
  URL.revokeObjectURL = vi.fn();
});

describe("CameraCard", () => {
  test("shows a loading indicator before the first snapshot is requested", async () => {
    renderCameraCard();

    expect(
      await screen.findByTestId("camera-snapshot-loading"),
    ).toBeInTheDocument();
    expect(screen.getByRole("progressbar")).toBeInTheDocument();
  });

  test("keeps the loading indicator up until the first picture is there", async () => {
    const answer = snapshotAnswer();
    renderCameraCard();
    await screen.findByText("Camera 1");
    act(() => onScreenStore.set(true));
    await waitFor(() => expect(answer.requests).toBe(1));
    expect(screen.getByRole("progressbar")).toBeInTheDocument();

    answer.send();
    expect(await screen.findByRole("img")).toHaveAttribute("src", "blob:1");
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    expect(screen.queryByTestId("camera-picture-time")).toBeNull();
    expect(screen.getByTestId("camera-mode-badge")).toHaveTextContent("Active");
  });

  test("tells when a picture that is not live was recorded", async () => {
    snapshotAnswer({ "X-Picture-Time": "1700000000" }).send();
    renderCameraCard();
    await screen.findByText("Camera 1");
    act(() => onScreenStore.set(true));
    expect(await screen.findByTestId("camera-picture-time")).toHaveTextContent(
      /^Recorded .*2023.* \d+:\d\d/,
    );
  });

  test("knows a recorder channel, although the camera itself does not tell", async () => {
    renderWithContext(
      <CameraCard camera_identifier="camera1" buttons sourceType="nvr" />,
      { user: adminUser },
    );
    await screen.findByText("Camera 1");
    fireEvent.click(screen.getByTestId("remove-camera-button"));
    expect(
      screen.getByRole("dialog", { name: "Remove NVR / DVR channel" }),
    ).toBeInTheDocument();
  });

  test("skips snapshot polling and renders Live View Ready placeholder when view_first_idle is true and cold", async () => {
    let snapshotRequests = 0;
    const setIntervalSpy = vi.spyOn(globalThis, "setInterval");
    server.use(
      http.get(`${API_BASE_URL}/camera/camera1`, () =>
        HttpResponse.json(
          {
            identifier: "camera1",
            name: "Camera 1",
            width: 1920,
            height: 1080,
            access_token: "testtoken",
            mainstream: { width: 1920, height: 1080 },
            still_image: {
              refresh_interval: 5,
              available: false,
              width: 1920,
              height: 1080,
            },
            failed: false,
            is_on: true,
            live_stream_available: true,
            connected: true,
            view_first_idle: true,
            is_recording: false,
            is_manual_recording: false,
            timelapse: false,
            notifications_configured: false,
            notifications_paused: false,
            notifications_paused_until: null,
          } satisfies types.Camera,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/camera/camera1/snapshot`, () => {
        snapshotRequests += 1;
        return new HttpResponse(null, { status: 404 });
      }),
    );

    renderWithContext(
      <CameraCard camera_identifier="camera1" buttons sourceType="camera" />,
      { user: adminUser, queryClient },
    );

    const placeholder = await screen.findByTestId(
      "camera-view-first-placeholder",
    );
    expect(placeholder).toHaveTextContent("Live View Ready");
    expect(screen.getByTestId("camera-source-badge")).toHaveTextContent(
      "Direct",
    );
    expect(screen.getByTestId("camera-mode-badge")).toHaveTextContent(
      "Live Only",
    );
    expect(screen.getByLabelText("Live View")).toBeInTheDocument();
    expect(
      screen.getByTestId("camera-edit-credentials-button"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("camera-retry-button")).toBeInTheDocument();

    act(() => onScreenStore.set(true));
    await new Promise((resolve) => {
      setTimeout(resolve, 60);
    });

    expect(snapshotRequests).toBe(0);
    const snapshotIntervalCalls = setIntervalSpy.mock.calls.filter(
      ([, delay]) => delay === 5000 || delay === 10000,
    );
    expect(snapshotIntervalCalls).toHaveLength(0);
  });

  test("fetches cached snapshot once without interval when view_first_idle is true and falls back cleanly on 404", async () => {
    let snapshotRequests = 0;
    const setIntervalSpy = vi.spyOn(globalThis, "setInterval");
    {
      server.use(
        http.get(`${API_BASE_URL}/camera/camera1`, () =>
          HttpResponse.json(
            {
              identifier: "camera1",
              name: "Camera 1",
              width: 1920,
              height: 1080,
              access_token: "testtoken",
              mainstream: { width: 1920, height: 1080 },
              still_image: {
                refresh_interval: 5,
                available: true,
                width: 1920,
                height: 1080,
              },
              failed: false,
              is_on: true,
              live_stream_available: true,
              connected: true,
              view_first_idle: true,
              is_recording: false,
              is_manual_recording: false,
              timelapse: false,
              notifications_configured: false,
              notifications_paused: false,
              notifications_paused_until: null,
            } satisfies types.Camera,
            { status: 200 },
          ),
        ),
        http.get(`${API_BASE_URL}/camera/camera1/snapshot`, () => {
          snapshotRequests += 1;
          return HttpResponse.arrayBuffer(
            new Uint8Array([0xff, 0xd8, 0xff]).buffer,
            {
              status: 200,
              headers: { "Content-Type": "image/jpeg" },
            },
          );
        }),
      );

      const { unmount } = renderWithContext(
        <CameraCard camera_identifier="camera1" buttons={false} />,
        { queryClient },
      );

      await screen.findByText("Camera 1");
      expect(snapshotRequests).toBe(0);

      act(() => onScreenStore.set(true));

      const img = await screen.findByRole("img");
      expect(img).toHaveAttribute("src", "blob:1");
      expect(snapshotRequests).toBe(1);
      expect(
        setIntervalSpy.mock.calls.filter(
          ([, delay]) => delay === 5000 || delay === 10000,
        ),
      ).toHaveLength(0);

      unmount();
      queryClient.clear();
      snapshotRequests = 0;

      // 404 clears cleanly back to "Live View Ready" placeholder without timer retries
      server.use(
        http.get(`${API_BASE_URL}/camera/camera1/snapshot`, () => {
          snapshotRequests += 1;
          return HttpResponse.json(
            { status: 404, error: "No cached snapshot available" },
            { status: 404 },
          );
        }),
      );

      renderWithContext(
        <CameraCard camera_identifier="camera1" buttons={false} />,
        { queryClient },
      );
      await screen.findByText("Camera 1");
      act(() => onScreenStore.set(true));

      const placeholder = await screen.findByTestId(
        "camera-view-first-placeholder",
      );
      expect(placeholder).toHaveTextContent("Live View Ready");
      expect(snapshotRequests).toBe(1);
      expect(
        setIntervalSpy.mock.calls.filter(
          ([, delay]) => delay === 5000 || delay === 10000,
        ),
      ).toHaveLength(0);
    }
  });

  test("preserves interval polling for active non-idle cameras", async () => {
    const setIntervalSpy = vi.spyOn(globalThis, "setInterval");
    snapshotAnswer().send();
    renderWithContext(
      <CameraCard camera_identifier="camera1" buttons={false} />,
      { queryClient },
    );
    await screen.findByText("Camera 1");

    act(() => onScreenStore.set(true));

    expect(await screen.findByRole("img")).toHaveAttribute("src", "blob:1");
    expect(setIntervalSpy).toHaveBeenCalledWith(expect.any(Function), 5000);
    expect(screen.getByTestId("camera-mode-badge")).toHaveTextContent("Active");
  });

  test("renders Open in File Explorer button for admin/write users and dispatches open-native API without card click propagation", async () => {
    const openNativeSpy = vi.fn();
    const cardClickSpy = vi.fn();
    server.use(
      http.post(
        `${API_BASE_URL}/recording/directories/open-native`,
        async ({ request }) => {
          const body = await request.json();
          openNativeSpy(body);
          return HttpResponse.json(
            {
              supported: true,
              opened: true,
              path: "D:\\TNS-Recordings\\camera1",
            },
            { status: 200 },
          );
        },
      ),
    );

    const { unmount } = renderWithContext(
      <div onClick={cardClickSpy}>
        <CameraCard camera_identifier="camera1" buttons />
      </div>,
      { user: adminUser },
    );

    const explorerBtn = await screen.findByTestId("open-file-explorer-button");
    fireEvent.click(explorerBtn);

    await waitFor(() => {
      expect(openNativeSpy).toHaveBeenCalledWith({
        camera_identifier: "camera1",
      });
    });
    expect(cardClickSpy).not.toHaveBeenCalled();
    unmount();

    // Read-only users do not see the Open in File Explorer button
    renderWithContext(<CameraCard camera_identifier="camera1" buttons />, {
      user: readUser,
    });
    await screen.findByText("Camera 1");
    expect(screen.queryByTestId("open-file-explorer-button")).toBeNull();
  });

  test("renders FailedCameraCard with unified compact TNS icon toolbar instead of legacy text buttons", () => {
    const failedCamera: types.FailedCamera = {
      name: "Car Parking 3",
      identifier: "cp_vnr_3216_ch13",
      width: 1280,
      height: 720,
      mainstream: { width: 1280, height: 720 },
      live_stream_available: false,
      failed: true,
      retrying: false,
      error: "FFprobe command timed out after 30s",
      source_type: "nvr",
    };

    renderWithContext(<FailedCameraCard failedCamera={failedCamera} />, {
      user: adminUser,
      queryClient,
    });

    expect(screen.getByTestId("failed-camera-mode-badge")).toHaveTextContent(
      "Failed Setup",
    );
    expect(screen.getByTestId("failed-camera-status-chip")).toHaveTextContent(
      "Failed",
    );
    expect(screen.getByText("Car Parking 3")).toBeInTheDocument();
    expect(
      screen.getByLabelText("Recordings for Car Parking 3"),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText("Edit Config for Car Parking 3"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("camera-retry-button")).toBeInTheDocument();
    expect(screen.getByTestId("open-file-explorer-button")).toBeInTheDocument();
    expect(screen.getByTestId("remove-camera-button")).toBeInTheDocument();
    expect(screen.queryByText(/Edit Config/i)).not.toBeInTheDocument();
  });

  test("renders TNS compact card immediately with initialCamera fallback and safe 16:9 ratio when dimensions are 0x0", () => {
    const unprobedCamera: types.Camera = {
      identifier: "camera_zero",
      name: "Zero Dimension Cam",
      width: 0,
      height: 0,
      access_token: "tok",
      mainstream: { width: 0, height: 0 },
      still_image: {
        refresh_interval: 0,
        available: false,
        width: 0,
        height: 0,
      },
      failed: false,
      is_on: true,
      connected: true,
      view_first_idle: true,
      live_stream_available: true,
      is_recording: false,
      is_manual_recording: false,
      timelapse: false,
      notifications_configured: false,
      notifications_paused: false,
      notifications_paused_until: null,
    };

    const { container } = renderWithContext(
      <CameraCard
        camera_identifier="camera_zero"
        initialCamera={unprobedCamera}
        buttons
      />,
      {
        user: adminUser,
        queryClient,
        viseronOverrides: { connected: false },
      },
    );

    expect(screen.getByTestId("camera-mode-badge")).toHaveTextContent(
      "Live Only",
    );
    expect(
      screen.getByTestId("camera-view-first-placeholder"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("remove-camera-button")).toBeInTheDocument();
    expect(container.querySelector(".MuiCardContent-root")).toBeNull();
  });

  test("locks 704x576 PAL substream camera cards to uniform 16:9 widescreen aspect ratio", async () => {
    const palSubstreamCamera: types.Camera = {
      identifier: "pal_sub_cam",
      name: "PAL Substream Cam",
      width: 704,
      height: 576,
      access_token: "tok",
      mainstream: { width: 1920, height: 1080 },
      still_image: {
        refresh_interval: 0,
        available: true,
        width: 704,
        height: 576,
      },
      failed: false,
      is_on: true,
      connected: true,
      view_first_idle: false,
      live_stream_available: true,
      is_recording: false,
      is_manual_recording: false,
      timelapse: false,
      notifications_configured: false,
      notifications_paused: false,
      notifications_paused_until: null,
    };

    snapshotAnswer({}, "pal_sub_cam").send();
    const { container } = renderWithContext(
      <CameraCard
        camera_identifier="pal_sub_cam"
        initialCamera={palSubstreamCamera}
        buttons
      />,
      {
        user: adminUser,
        queryClient,
        viseronOverrides: { connected: true },
      },
    );

    act(() => onScreenStore.set(true));

    const img = await screen.findByRole("img");
    expect(img).toHaveStyle({ objectFit: "fill" });
    const imageWrapper = img.parentElement as HTMLElement;
    expect(imageWrapper.style.paddingTop).toBe("calc(56.25%)");
    expect(container.querySelector(".MuiCardContent-root")).toBeNull();
  });
});
