import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import { useSourceFilterStore } from "stores/SourceFilterStore";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import {
  afterEach,
  beforeAll,
  beforeEach,
  describe,
  expect,
  test,
  vi,
} from "vitest";

import {
  useCameraStore,
  useFilteredCameras,
} from "components/camera/useCameraStore";
import AppDrawer from "components/header/Drawer";
import queryClient from "lib/api/client";
import * as types from "lib/types";
import Cameras from "pages/Cameras";
import Events from "pages/Events";
import Live from "pages/Live";
import Recordings from "pages/recordings/Recordings";

vi.mock("screenfull", () => ({
  default: { isEnabled: false, on: vi.fn(), off: vi.fn() },
}));

vi.mock("components/player/liveplayer/video-stream.js", () => ({}));

vi.mock("components/camera/CameraCard", () => ({
  CameraCard: ({ camera_identifier }: { camera_identifier: string }) => (
    <div data-testid={`camera-card-${camera_identifier}`}>
      {camera_identifier}
    </div>
  ),
}));

vi.mock("components/recording/RecordingCardLatest", () => ({
  default: ({ camera_identifier }: { camera_identifier: string }) => (
    <div data-testid={`recording-card-${camera_identifier}`}>
      {camera_identifier}
    </div>
  ),
}));

vi.mock("components/events/Layouts", () => ({
  Layout: () => {
    const filtered = useFilteredCameras();
    return (
      <div data-testid="events-filtered-cameras">
        {Object.keys(filtered).join(",")}
      </div>
    );
  },
}));

const adminUser: types.AuthUserResponse = {
  id: "admin-1",
  name: "Super Admin",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

function makeCamera(
  identifier: string,
  name: string,
  sourceType: types.CameraSourceType,
): types.Camera {
  return {
    identifier,
    name,
    source_type: sourceType,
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
    connected: true,
    live_stream_available: true,
    is_recording: false,
    is_manual_recording: false,
    timelapse: false,
    notifications_configured: false,
    notifications_paused: false,
    notifications_paused_until: null,
  };
}

const mixedCameras: types.Cameras = {
  cam_front: makeCamera("cam_front", "Front Door", "camera"),
  nvr_ch1: makeCamera("nvr_ch1", "NVR Channel 1", "nvr"),
};

const standaloneOnlyCameras: types.Cameras = {
  cam_front: makeCamera("cam_front", "Front Door", "camera"),
};

describe("Camera vs NVR/DVR SourceFilterToggle & Drawer navigation", () => {
  beforeAll(() => {
    if (typeof globalThis.IntersectionObserver === "undefined") {
      class IntersectionObserverMock {
        observe = vi.fn();

        unobserve = vi.fn();

        disconnect = vi.fn();
      }
      globalThis.IntersectionObserver =
        IntersectionObserverMock as unknown as typeof IntersectionObserver;
    }
  });

  beforeEach(() => {
    queryClient.clear();
    window.localStorage.clear();
    useSourceFilterStore.getState().resetSourceFilter();
    useCameraStore.getState().clearSelectedCameras();
    useGridLayoutStore.getState().resetLayout();
  });

  afterEach(() => {
    queryClient.clear();
    window.localStorage.clear();
    useSourceFilterStore.getState().resetSourceFilter();
    useCameraStore.getState().clearSelectedCameras();
    useGridLayoutStore.getState().resetLayout();
  });

  test("Cameras page filters standalone cameras vs NVR/DVR channels and shows empty state when 0 match", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(mixedCameras, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
    );

    const { unmount } = renderWithContext(<Cameras />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByTestId("source-filter-toggle"),
    ).toBeInTheDocument();
    expect(screen.getByTestId("camera-card-cam_front")).toBeInTheDocument();
    expect(screen.queryByTestId("camera-card-nvr_ch1")).toBeNull();

    // Switch to NVR / DVR
    fireEvent.click(screen.getByTestId("source-filter-nvr"));
    expect(
      await screen.findByTestId("camera-card-nvr_ch1"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("camera-card-cam_front")).toBeNull();
    unmount();

    // Verify contextual empty state when 0 NVR channels exist, keeping toolbar visible
    queryClient.clear();
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(standaloneOnlyCameras, { status: 200 }),
      ),
    );
    renderWithContext(<Cameras />, { user: adminUser, queryClient });

    expect(
      await screen.findByTestId("source-filter-empty-state"),
    ).toHaveTextContent("No NVR / DVR channels configured");
    expect(screen.getByTestId("source-filter-toggle")).toBeInTheDocument();
    expect(screen.getByTestId("retry-all-cameras-button")).toBeInTheDocument();
  });

  test("Recordings page filters standalone cameras vs NVR/DVR channels", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(mixedCameras, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
    );

    renderWithContext(<Recordings />, { user: adminUser, queryClient });

    expect(
      await screen.findByTestId("recording-card-cam_front"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("recording-card-nvr_ch1")).toBeNull();

    fireEvent.click(screen.getByTestId("source-filter-nvr"));
    expect(
      await screen.findByTestId("recording-card-nvr_ch1"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("recording-card-cam_front")).toBeNull();
  });

  test("Events page filters selected cameras via useFilteredCameras and shows empty state when 0 match", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(mixedCameras, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
    );

    useCameraStore.getState().setSelectedCameras(["cam_front", "nvr_ch1"]);
    useCameraStore.getState().setSelectionOrder(["cam_front", "nvr_ch1"]);

    const { unmount } = renderWithContext(<Events />, {
      user: adminUser,
      queryClient,
      initialEntries: ["/events"],
    });

    expect(
      await screen.findByTestId("source-filter-toggle"),
    ).toBeInTheDocument();
    expect(
      await screen.findByTestId("events-filtered-cameras"),
    ).toHaveTextContent("cam_front");

    fireEvent.click(screen.getByTestId("source-filter-nvr"));
    await waitFor(() => {
      expect(screen.getByTestId("events-filtered-cameras")).toHaveTextContent(
        "nvr_ch1",
      );
    });
    unmount();

    // Empty state when switching to NVR with only standalone cameras
    queryClient.clear();
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(standaloneOnlyCameras, { status: 200 }),
      ),
    );
    renderWithContext(<Events />, {
      user: adminUser,
      queryClient,
      initialEntries: ["/events"],
    });
    expect(
      await screen.findByTestId("source-filter-empty-state"),
    ).toHaveTextContent("No NVR / DVR channels configured");
  });

  test("Live page filters live streams by sourceFilter and shows empty state when 0 match", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(mixedCameras, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
    );

    useCameraStore.getState().setSelectedCameras(["cam_front", "nvr_ch1"]);
    useCameraStore.getState().setSelectionOrder(["cam_front", "nvr_ch1"]);
    useGridLayoutStore.getState().setLayout("4");

    const { unmount } = renderWithContext(<Live />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByTestId("source-filter-toggle"),
    ).toBeInTheDocument();
    await waitFor(() => {
      const players = document.querySelectorAll("[data-camera-player]");
      expect(players).toHaveLength(1);
      expect(players[0]).toHaveAttribute("data-camera-player", "cam_front");
    });

    fireEvent.click(screen.getByTestId("source-filter-nvr"));
    await waitFor(() => {
      const players = document.querySelectorAll("[data-camera-player]");
      expect(players).toHaveLength(1);
      expect(players[0]).toHaveAttribute("data-camera-player", "nvr_ch1");
    });

    // Both kinds can share one grid.
    fireEvent.click(screen.getByTestId("source-filter-all"));
    await waitFor(() => {
      expect(document.querySelectorAll("[data-camera-player]")).toHaveLength(2);
    });

    // Selecting everything in one section keeps the cameras of the other one.
    fireEvent.click(screen.getByTestId("source-filter-nvr"));
    fireEvent.click(
      screen.getAllByRole("button", { name: "Select Cameras" })[0],
    );
    fireEvent.click(
      await screen.findByRole("button", { name: "Deselect All" }),
    );
    expect(useCameraStore.getState().selectedCameras).toEqual(["cam_front"]);
    fireEvent.click(screen.getByRole("button", { name: "Select All" }));
    expect(useCameraStore.getState().selectionOrder).toEqual([
      "cam_front",
      "nvr_ch1",
    ]);
    unmount();

    // Empty state when 0 NVR channels exist
    queryClient.clear();
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(standaloneOnlyCameras, { status: 200 }),
      ),
    );
    renderWithContext(<Live />, { user: adminUser, queryClient });
    expect(
      await screen.findByTestId("source-filter-empty-state"),
    ).toHaveTextContent("No NVR / DVR channels configured");
  });

  test("AppDrawer does not include Timeline link under Pages", async () => {
    renderWithContext(<AppDrawer drawerOpen setDrawerOpen={() => {}} />, {
      auth: { enabled: true, onboarding_complete: true },
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("link", { name: "Events" }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Timeline" })).toBeNull();
  });
});
