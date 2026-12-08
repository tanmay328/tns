import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { useSourceFilterStore } from "stores/SourceFilterStore";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useCameraStore } from "components/camera/useCameraStore";
import { PlayerCard } from "components/events/PlayerCard";
import { TimelineCameraSelect } from "components/events/timeline/TimelineCameraSelect";
import { useReferencePlayerStore } from "components/events/utils";
import queryClient from "lib/api/client";
import * as types from "lib/types";

vi.mock("components/events/SyncManager", () => ({
  default: ({ children }: { children: React.ReactNode }) => children,
}));

vi.mock("components/player/hlsplayer/HlsPlayer", () => ({
  default: ({ camera }: { camera: types.Camera }) => (
    <div data-testid={`mock-hls-player-${camera.identifier}`} />
  ),
}));

vi.mock("components/player/CustomControls", () => ({
  CustomControls: () => null,
}));

const adminUser: types.AuthUserResponse = {
  id: "admin-1",
  name: "Admin",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

describe("TimelineCameraSelect", () => {
  beforeEach(() => {
    queryClient.clear();
    useSourceFilterStore.getState().resetSourceFilter();
    useCameraStore.getState().clearSelectedCameras();
    useReferencePlayerStore.setState({ requestedTimestamp: 1_700_000_000 });
  });

  afterEach(() => {
    queryClient.clear();
    useSourceFilterStore.getState().resetSourceFilter();
    useCameraStore.getState().clearSelectedCameras();
    useReferencePlayerStore.setState({ requestedTimestamp: 0 });
  });

  it("switches between All Cameras and an individual camera and updates PlayerCard immediately", async () => {
    // Start with all 3 cameras selected
    useCameraStore
      .getState()
      .selectAllCameras(["camera1", "camera2", "camera3"]);

    renderWithContext(
      <>
        <TimelineCameraSelect />
        <PlayerCard />
      </>,
      { user: adminUser, queryClient },
    );

    // Wait for cameras query to populate PlayerCard
    await waitFor(() => {
      expect(screen.getByTestId("events-auto-grid")).toHaveAttribute(
        "data-camera-count",
        "3",
      );
    });
    expect(screen.getByTestId("events-auto-grid")).toHaveAttribute(
      "data-columns",
      "2",
    );

    const selectRoot = screen.getByTestId("timeline-camera-select");
    const combobox = within(selectRoot).getByRole("combobox");
    expect(combobox).toHaveTextContent("All Cameras");

    // Pick Camera 2
    fireEvent.mouseDown(combobox);
    const listbox = await screen.findByRole("listbox");
    expect(within(listbox).getByText("All Cameras")).toBeInTheDocument();
    expect(within(listbox).getByText("Camera 1")).toBeInTheDocument();
    expect(within(listbox).getByText("Camera 2")).toBeInTheDocument();
    expect(within(listbox).getByText("Camera 3")).toBeInTheDocument();

    fireEvent.click(within(listbox).getByText("Camera 2"));

    await waitFor(() => {
      expect(useCameraStore.getState().selectedCameras).toEqual(["camera2"]);
    });
    expect(screen.getByTestId("events-auto-grid")).toHaveAttribute(
      "data-camera-count",
      "1",
    );
    expect(screen.getByTestId("events-auto-grid")).toHaveAttribute(
      "data-columns",
      "1",
    );
    expect(combobox).toHaveTextContent("Camera 2");

    // Switch back to All Cameras
    fireEvent.mouseDown(combobox);
    const listbox2 = await screen.findByRole("listbox");
    fireEvent.click(within(listbox2).getByText("All Cameras"));

    await waitFor(() => {
      expect(useCameraStore.getState().selectedCameras).toEqual([
        "camera1",
        "camera2",
        "camera3",
      ]);
    });
    expect(screen.getByTestId("events-auto-grid")).toHaveAttribute(
      "data-camera-count",
      "3",
    );
    expect(screen.getByTestId("events-auto-grid")).toHaveAttribute(
      "data-columns",
      "2",
    );
    expect(combobox).toHaveTextContent("All Cameras");
  });

  it("filters dropdown options by active Show Cameras / Show NVR / DVR source filter", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(
          {
            cam_front: {
              identifier: "cam_front",
              name: "Front Door",
              source_type: "camera",
              width: 1920,
              height: 1080,
              access_token: "t",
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
              is_recording: false,
              is_manual_recording: false,
              timelapse: false,
              notifications_configured: false,
              notifications_paused: false,
              notifications_paused_until: null,
            },
            nvr_ch1: {
              identifier: "nvr_ch1",
              name: "NVR Channel 1",
              source_type: "nvr",
              width: 1920,
              height: 1080,
              access_token: "t",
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
              is_recording: false,
              is_manual_recording: false,
              timelapse: false,
              notifications_configured: false,
              notifications_paused: false,
              notifications_paused_until: null,
            },
          } as types.Cameras,
          { status: 200 },
        ),
      ),
    );

    useSourceFilterStore.getState().setSourceFilter("nvr");
    renderWithContext(<TimelineCameraSelect />, {
      user: adminUser,
      queryClient,
    });

    const combobox = within(
      screen.getByTestId("timeline-camera-select"),
    ).getByRole("combobox");
    fireEvent.mouseDown(combobox);

    const listbox = await screen.findByRole("listbox");
    await waitFor(() => {
      expect(within(listbox).getByText("NVR Channel 1")).toBeInTheDocument();
    });
    expect(within(listbox).queryByText("Front Door")).toBeNull();
  });
});
