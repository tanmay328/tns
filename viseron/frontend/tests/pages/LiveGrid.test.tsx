import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useGridLayoutStore } from "stores/GridLayoutStore";
import { renderWithContext } from "tests/utils/renderWithContext";
import { beforeAll, beforeEach, describe, expect, test, vi } from "vitest";

import { useCameraStore } from "components/camera/useCameraStore";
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
  });

  test.each([4, 8, 16, 32, 48, 64])(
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

    renderWithContext(<Live />);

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

    fireEvent.click(within(dialog).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    fireEvent.click(within(presetGroup).getByRole("button", { name: "Auto" }));
    expect(useGridLayoutStore.getState().currentLayout).toBe("auto");
    expect(screen.queryByTestId("surveillance-grid-matrix")).toBeNull();
  });
});
