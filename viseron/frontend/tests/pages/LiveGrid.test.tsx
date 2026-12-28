import {
  act,
  fireEvent,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { NUMERIC_GRID_LAYOUTS } from "types/GridLayoutTypes";
import { beforeAll, beforeEach, describe, expect, test, vi } from "vitest";

import { useCameraStore } from "components/camera/useCameraStore";
import { usePlayerSettingsStore } from "components/player/UsePlayerSettingsStore";
import { GridLayoutSelectorDialog } from "components/player/grid/GridLayoutSelectorDialog";
import { SurveillanceGridMatrix } from "components/player/grid/SurveillanceGridMatrix";
import * as types from "lib/types";
import Live from "pages/Live";

vi.mock("screenfull", () => ({
  default: { isEnabled: false, on: vi.fn(), off: vi.fn() },
}));

vi.mock("components/player/liveplayer/video-stream.js", () => ({}));

class IntersectionObserverMock {
  observe = vi.fn();

  unobserve = vi.fn();

  disconnect = vi.fn();
}

function createMockCameras(count: number): types.Cameras {
  const cameras: types.Cameras = {};
  for (let i = 1; i <= count; i++) {
    const id = `camera${i}`;
    cameras[id] = {
      identifier: id,
      name: `Camera ${i}`,
      width: 1920,
      height: 1080,
      access_token: "testtoken",
      mainstream: {
        width: 1920,
        height: 1080,
      },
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
    };
  }
  return cameras;
}

describe("SurveillanceGridMatrix & Live Grid Layout", () => {
  beforeAll(() => {
    if (typeof globalThis.IntersectionObserver === "undefined") {
      globalThis.IntersectionObserver =
        IntersectionObserverMock as unknown as typeof IntersectionObserver;
    }
  });

  beforeEach(() => {
    useGridLayoutStore.getState().resetLayout();
    useCameraStore.getState().clearSelectedCameras();
    usePlayerSettingsStore.getState().setGlobalStreamQuality("auto");
  });

  test.each([...NUMERIC_GRID_LAYOUTS])(
    "renders exact %i slots for SurveillanceGridMatrix",
    (slotCount) => {
      const cameras = createMockCameras(2);
      renderWithContext(
        <SurveillanceGridMatrix
          slotCount={slotCount}
          cameras={cameras}
          renderPlayer={(camera) => (
            <div data-testid={`player-${camera.identifier}`}>{camera.name}</div>
          )}
        />,
      );

      const matrix = screen.getByTestId("surveillance-grid-matrix");
      expect(matrix).toHaveAttribute("data-slot-count", String(slotCount));

      const slots = within(matrix).getAllByTestId(/^matrix-slot-/);
      expect(slots).toHaveLength(slotCount);
      expect(screen.getByTestId("player-camera1")).toBeInTheDocument();
      expect(screen.getByTestId("player-camera2")).toBeInTheDocument();
    },
  );

  test.each([
    [4, false],
    [8, true],
    [16, false],
    [32, true],
  ])("in grid %i the first tile is the large one: %s", (slotCount, large) => {
    const main: Record<string, boolean | undefined> = {};
    renderWithContext(
      <SurveillanceGridMatrix
        slotCount={slotCount}
        cameras={createMockCameras(3)}
        renderPlayer={(camera, _ref, slotMeta) => {
          main[camera.identifier] = slotMeta?.isMainSlot;
          return <div />;
        }}
      />,
    );
    expect(main).toEqual({ camera1: large, camera2: false, camera3: false });
  });

  test("paginates 6 cameras across 2 pages when slotCount is 4", () => {
    const cameras = createMockCameras(6);
    renderWithContext(
      <SurveillanceGridMatrix
        slotCount={4}
        cameras={cameras}
        renderPlayer={(camera) => (
          <div data-testid={`player-${camera.identifier}`}>{camera.name}</div>
        )}
      />,
    );

    expect(screen.getByText("Page 1 of 2 (6 cameras)")).toBeInTheDocument();
    expect(screen.getByTestId("player-camera1")).toBeInTheDocument();
    expect(screen.getByTestId("player-camera2")).toBeInTheDocument();
    expect(screen.getByTestId("player-camera3")).toBeInTheDocument();
    expect(screen.getByTestId("player-camera4")).toBeInTheDocument();
    expect(screen.queryByTestId("player-camera5")).toBeNull();
    expect(screen.queryByText("Empty Slot")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Next camera page" }));

    expect(screen.getByText("Page 2 of 2 (6 cameras)")).toBeInTheDocument();
    expect(screen.queryByTestId("player-camera1")).toBeNull();
    expect(screen.getByTestId("player-camera5")).toBeInTheDocument();
    expect(screen.getByTestId("player-camera6")).toBeInTheDocument();
    expect(screen.getAllByText("Empty Slot")).toHaveLength(2);
    expect(screen.getByText("CAM 07")).toBeInTheDocument();
    expect(screen.getByText("CAM 08")).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: "Previous camera page" }),
    );
    expect(screen.getByText("Page 1 of 2 (6 cameras)")).toBeInTheDocument();
    expect(screen.getByTestId("player-camera1")).toBeInTheDocument();
  });

  test("clicking an empty slot invokes onEmptySlotClick and onAddCamera", () => {
    const onEmptySlotClick = vi.fn();
    const onAddCamera = vi.fn();
    const cameras = createMockCameras(1);

    renderWithContext(
      <SurveillanceGridMatrix
        slotCount={4}
        cameras={cameras}
        renderPlayer={(camera) => (
          <div data-testid={`player-${camera.identifier}`}>{camera.name}</div>
        )}
        onEmptySlotClick={onEmptySlotClick}
        onAddCamera={onAddCamera}
      />,
    );

    fireEvent.click(screen.getByTestId("matrix-slot-1"));
    expect(onEmptySlotClick).toHaveBeenCalledTimes(1);
    expect(onEmptySlotClick).toHaveBeenCalledWith(1);
    expect(onAddCamera).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByRole("button", { name: "Configure slot 3" }));
    expect(onEmptySlotClick).toHaveBeenCalledTimes(2);
    expect(onEmptySlotClick).toHaveBeenLastCalledWith(2);
    expect(onAddCamera).toHaveBeenCalledTimes(2);
  });

  test("GridLayoutSelectorDialog supports matrix presets without requiring main camera", () => {
    const onClose = vi.fn();
    const cameras = createMockCameras(2);

    renderWithContext(
      <GridLayoutSelectorDialog open onClose={onClose} cameras={cameras} />,
    );

    expect(screen.getByText("Matrix Presets")).toBeInTheDocument();
    expect(screen.getByText("Adaptive & Custom Layouts")).toBeInTheDocument();

    fireEvent.click(screen.getByText("16 Grid (4×4)"));

    const applyButton = screen.getByRole("button", { name: "Apply" });
    expect(applyButton).toBeEnabled();
    fireEvent.click(applyButton);

    expect(useGridLayoutStore.getState().currentLayout).toBe("16");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  test("Live integrates SurveillanceGridMatrix presets with existing LivePlayer streaming", async () => {
    useCameraStore.getState().setSelectedCameras(["camera1", "camera2"]);
    useCameraStore.getState().setSelectionOrder(["camera1", "camera2"]);

    renderWithContext(<Live />, {
      auth: { enabled: true, onboarding_complete: true },
      user: {
        id: "admin-1",
        name: "Super Admin",
        username: "admin",
        role: "admin",
        assigned_cameras: null,
        preferences: null,
      },
    });

    const presetGroup = await screen.findByRole("group", {
      name: "Live grid layout presets",
    });
    expect(presetGroup).toBeInTheDocument();

    fireEvent.click(within(presetGroup).getByRole("button", { name: "4" }));

    expect(useGridLayoutStore.getState().currentLayout).toBe("4");

    const matrix = await screen.findByTestId("surveillance-grid-matrix");
    expect(matrix).toHaveAttribute("data-slot-count", "4");

    const videoStreams = document.querySelectorAll("video-stream");
    expect(videoStreams).toHaveLength(2);
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toContain(
      "/live?src=camera1",
    );
    expect((videoStreams[1] as HTMLElement & { src: string }).src).toContain(
      "/live?src=camera2",
    );

    expect(within(matrix).getAllByText("Empty Slot")).toHaveLength(2);

    fireEvent.click(within(matrix).getByTestId("matrix-slot-2"));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Select Cameras")).toBeInTheDocument();

    const selectAllBtn = within(dialog).getByRole("button", {
      name: "Select All",
    });
    const deselectAllBtn = within(dialog).getByRole("button", {
      name: "Deselect All",
    });
    expect(within(dialog).getByText("2 / 3 selected")).toBeInTheDocument();
    expect(selectAllBtn).toBeEnabled();
    expect(deselectAllBtn).toBeEnabled();

    fireEvent.click(selectAllBtn);
    expect(useCameraStore.getState().selectedCameras).toEqual([
      "camera1",
      "camera2",
      "camera3",
    ]);
    expect(within(dialog).getByText("3 / 3 selected")).toBeInTheDocument();
    expect(selectAllBtn).toBeDisabled();
    expect(deselectAllBtn).toBeEnabled();

    fireEvent.click(deselectAllBtn);
    expect(useCameraStore.getState().selectedCameras).toEqual([]);
    expect(within(dialog).getByText("0 / 3 selected")).toBeInTheDocument();
    expect(deselectAllBtn).toBeDisabled();
    expect(selectAllBtn).toBeEnabled();

    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(within(presetGroup).getByRole("button", { name: "Auto" }));
    expect(useGridLayoutStore.getState().currentLayout).toBe("auto");
    expect(screen.queryByTestId("surveillance-grid-matrix")).toBeNull();
  });

  test("counts the cameras that are shown, and the large tile gets HD", async () => {
    const cameras = createMockCameras(13);
    server.use(http.get("/api/v1/cameras", () => HttpResponse.json(cameras)));
    const ids = Object.keys(cameras);
    useCameraStore.getState().setSelectedCameras(ids);
    useCameraStore.getState().setSelectionOrder(ids);
    vi.stubGlobal("matchMedia", (query: string) => ({
      matches: query.includes("min-width"),
      media: query,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
    }));
    try {
      renderWithContext(<Live />);
      const streamGroup = await screen.findByRole("group", {
        name: "Live stream quality mode",
      });
      const tiers = () =>
        [...document.querySelectorAll("video-stream")].map((stream) =>
          stream.getAttribute("data-stream-tier"),
        );
      const show = (layout: "3plus1" | "lshape" | "8" | "16", mode: string) => {
        act(() => useGridLayoutStore.getState().setLayout(layout));
        fireEvent.click(
          within(streamGroup).getByRole("button", { name: mode }),
        );
        return tiers();
      };
      const sub = (count: number) => Array(count).fill("sub");
      const inHd = (shown: Array<string | null>) =>
        shown.filter((tier) => tier === "main").length;

      show("16", "SD");
      expect(show("3plus1", "HD")).toEqual(Array(4).fill("main"));
      expect(show("3plus1", "AUTO")).toEqual(["main", ...sub(3)]);
      // The large tile, and as many others as every computer can play
      expect(show("lshape", "HD")[0]).toBe("main");
      expect(inHd(tiers())).toBe(1 + 4);
      expect(show("8", "AUTO")).toEqual(["main", ...sub(7)]);
      expect(show("8", "HD")[0]).toBe("main");
      expect(inHd(tiers())).toBe(1 + 4);
      expect(show("8", "SD")).toEqual(sub(8));
      expect(inHd(show("16", "HD"))).toBe(4);
    } finally {
      vi.unstubAllGlobals();
    }
  });

  test("defaults to AUTO stream mode: HD main in <=4 grid, SD __sub in 8-64 grid, HD on fullscreen, and manual HD/SD override", async () => {
    const cameras = createMockCameras(8);
    server.use(http.get("/api/v1/cameras", () => HttpResponse.json(cameras)));

    const cameraIds = Object.keys(cameras);
    useCameraStore.getState().setSelectedCameras(cameraIds);
    useCameraStore.getState().setSelectionOrder(cameraIds);

    renderWithContext(<Live />, {
      auth: { enabled: true, onboarding_complete: true },
      user: {
        id: "admin-1",
        name: "Super Admin",
        username: "admin",
        role: "admin",
        assigned_cameras: null,
        preferences: null,
      },
    });

    const presetGroup = await screen.findByRole("group", {
      name: "Live grid layout presets",
    });
    const streamGroup = await screen.findByRole("group", {
      name: "Live stream quality mode",
    });
    expect(
      within(streamGroup).getByRole("button", { name: "AUTO" }),
    ).toHaveAttribute("aria-pressed", "true");

    // 4-grid in AUTO -> Main stream (HD)
    fireEvent.click(within(presetGroup).getByRole("button", { name: "4" }));
    let videoStreams = document.querySelectorAll("video-stream");
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toContain(
      "/live?src=camera1",
    );
    expect(
      (videoStreams[0] as HTMLElement & { src: string }).src,
    ).not.toContain("__sub");

    // 16-grid in AUTO -> Substream (SD)
    fireEvent.click(within(presetGroup).getByRole("button", { name: "16" }));
    videoStreams = document.querySelectorAll("video-stream");
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toContain(
      "/live?src=camera1__sub",
    );
    expect((videoStreams[1] as HTMLElement & { src: string }).src).toContain(
      "/live?src=camera2__sub",
    );

    // Maximizing tile 1 to fullscreen in 16-grid upgrades ONLY tile 1 to HD main stream
    const players = screen.getAllByRole("button", { name: /video player/i });
    fireEvent.touchStart(players[0]);
    const fullscreenButtons = screen.getAllByRole("button", {
      name: "Fullscreen",
    });
    fireEvent.click(fullscreenButtons[0]);

    videoStreams = document.querySelectorAll("video-stream");
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toBe(
      "/live?src=camera1",
    );
    expect((videoStreams[1] as HTMLElement & { src: string }).src).toBe(
      "/live?src=camera2__sub",
    );

    // Exiting fullscreen drops tile 1 back to SD substream
    fireEvent.click(screen.getByRole("button", { name: "Exit fullscreen" }));
    videoStreams = document.querySelectorAll("video-stream");
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toBe(
      "/live?src=camera1__sub",
    );

    // HD in a 16-grid starts with a few tiles, the others follow in steps
    const hdButton = within(streamGroup).getByRole("button", { name: "HD" });
    expect(hdButton).toBeEnabled();
    fireEvent.click(hdButton);
    videoStreams = document.querySelectorAll("video-stream");
    expect(
      Array.from(videoStreams, (stream) =>
        stream.getAttribute("data-stream-tier"),
      ).filter((tier) => tier === "main"),
    ).toHaveLength(4);

    // ...while the 4-grid honours HD on every tile
    fireEvent.click(within(presetGroup).getByRole("button", { name: "4" }));
    videoStreams = document.querySelectorAll("video-stream");
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toBe(
      "/live?src=camera1",
    );

    // HD stays enabled across larger grid presets
    for (const layout of ["8", "32", "48", "64"] as const) {
      fireEvent.click(
        within(presetGroup).getByRole("button", { name: layout }),
      );
      expect(
        within(streamGroup).getByRole("button", { name: "HD" }),
      ).toBeEnabled();
    }

    // Manual SD override forces Substream even in 4-grid
    fireEvent.click(within(presetGroup).getByRole("button", { name: "4" }));
    fireEvent.click(within(streamGroup).getByRole("button", { name: "SD" }));
    videoStreams = document.querySelectorAll("video-stream");
    expect((videoStreams[0] as HTMLElement & { src: string }).src).toBe(
      "/live?src=camera1__sub",
    );
  });

  test("renders Retry buttons on all Live camera cards and calls backend retry for disconnected cameras", async () => {
    let retriedCameraId: string | null = null;
    server.use(
      http.get("/api/v1/cameras", () =>
        HttpResponse.json({
          camera1: { ...createMockCameras(2).camera1, connected: true },
          camera2: { ...createMockCameras(2).camera2, connected: false },
        }),
      ),
      http.post("/api/v1/cameras/:cameraId/retry", ({ params }) => {
        retriedCameraId = String(params.cameraId);
        return HttpResponse.json({
          identifier: retriedCameraId,
          retried: [retriedCameraId],
          message: `Retrying connection for '${retriedCameraId}'`,
        });
      }),
    );

    useCameraStore.getState().setSelectedCameras(["camera1", "camera2"]);
    useCameraStore.getState().setSelectionOrder(["camera1", "camera2"]);

    renderWithContext(<Live />, {
      auth: { enabled: true, onboarding_complete: true },
      user: {
        id: "admin-1",
        name: "Super Admin",
        username: "admin",
        role: "admin",
        assigned_cameras: null,
        preferences: null,
      },
    });

    const retryButtons = await screen.findAllByTestId(
      "live-player-retry-button",
    );
    expect(retryButtons).toHaveLength(2);

    // Disconnected camera2 card also renders an always-visible centered Retry button
    const overlayRetryBtn = await screen.findByTestId(
      "live-player-retry-overlay-button",
    );
    fireEvent.click(overlayRetryBtn);

    await waitFor(() => {
      expect(retriedCameraId).toBe("camera2");
    });
  });
});
