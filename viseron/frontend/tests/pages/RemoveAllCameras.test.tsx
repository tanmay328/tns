import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { useSourceFilterStore } from "stores/SourceFilterStore";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import Cameras from "pages/Cameras";

import { server } from "../mocks/server";
import { renderWithContext } from "../utils/renderWithContext";

beforeAll(() => {
  function IntersectionObserverMock() {
    return {
      observe: () => {},
      unobserve: () => {},
      disconnect: () => {},
    };
  }
  Object.defineProperty(globalThis, "IntersectionObserver", {
    writable: true,
    value: IntersectionObserverMock,
  });
});

describe("Remove all cameras per section on Cameras page", () => {
  beforeEach(() => {
    useSourceFilterStore.setState({ sourceFilter: "camera" });
    server.use(
      http.get("/api/v1/cameras", () =>
        HttpResponse.json({
          cam_1: {
            identifier: "cam_1",
            name: "Front Cam",
            width: 1920,
            height: 1080,
            access_token: "tok1",
            mainstream: { width: 1920, height: 1080 },
            still_image: {
              refresh_interval: 10,
              available: true,
              width: 1920,
              height: 1080,
            },
            is_on: true,
            connected: true,
            live_stream_available: true,
            source_type: "camera",
          },
          cam_2: {
            identifier: "cam_2",
            name: "Back Cam",
            width: 1920,
            height: 1080,
            access_token: "tok2",
            mainstream: { width: 1920, height: 1080 },
            still_image: {
              refresh_interval: 10,
              available: true,
              width: 1920,
              height: 1080,
            },
            is_on: true,
            connected: true,
            live_stream_available: true,
            source_type: "camera",
          },
          nvr_ch1: {
            identifier: "nvr_ch1",
            name: "NVR Ch 1",
            width: 1920,
            height: 1080,
            access_token: "tok3",
            mainstream: { width: 1920, height: 1080 },
            still_image: {
              refresh_interval: 10,
              available: true,
              width: 1920,
              height: 1080,
            },
            is_on: true,
            connected: true,
            live_stream_available: true,
            source_type: "nvr",
          },
          nvr_ch2: {
            identifier: "nvr_ch2",
            name: "NVR Ch 2",
            width: 1920,
            height: 1080,
            access_token: "tok4",
            mainstream: { width: 1920, height: 1080 },
            still_image: {
              refresh_interval: 10,
              available: true,
              width: 1920,
              height: 1080,
            },
            is_on: true,
            connected: true,
            live_stream_available: true,
            source_type: "nvr",
          },
        }),
      ),
      http.get("/api/v1/cameras/failed", () => HttpResponse.json({})),
    );
  });

  it("removes only standalone cameras from Show Cameras and only NVR channels from Show NVR / DVR", async () => {
    const removedBatches: string[][] = [];
    server.use(
      http.delete("/api/v1/cameras/remove", ({ request }) => {
        const url = new URL(request.url);
        const ids = (url.searchParams.get("identifiers") || "")
          .split(",")
          .filter(Boolean);
        removedBatches.push(ids);
        return HttpResponse.json({ removed: ids, requested: ids });
      }),
    );

    renderWithContext(<Cameras />, {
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

    // 1. Standalone cameras section
    const removeAllBtn = await screen.findByTestId(
      "remove-all-section-cameras-button",
    );
    expect(removeAllBtn).toHaveTextContent("Remove All Cameras (2)");
    fireEvent.click(removeAllBtn);

    const confirmBtn = await screen.findByTestId(
      "confirm-remove-all-section-cameras",
    );
    fireEvent.click(confirmBtn);

    await waitFor(() => {
      expect(removedBatches).toEqual([["cam_1", "cam_2"]]);
    });

    // 2. Switch to NVR / DVR section
    fireEvent.click(screen.getByTestId("source-filter-nvr"));

    const removeAllNvrBtn = await screen.findByTestId(
      "remove-all-section-cameras-button",
    );
    expect(removeAllNvrBtn).toHaveTextContent(
      "Remove All NVR / DVR Cameras (2)",
    );
    fireEvent.click(removeAllNvrBtn);

    const confirmNvrBtn = await screen.findByTestId(
      "confirm-remove-all-section-cameras",
    );
    fireEvent.click(confirmNvrBtn);

    await waitFor(() => {
      expect(removedBatches).toEqual([
        ["cam_1", "cam_2"],
        ["nvr_ch1", "nvr_ch2"],
      ]);
    });
  });

  it("hides Remove All button for read-only users", async () => {
    renderWithContext(<Cameras />, {
      auth: { enabled: true, onboarding_complete: true },
      user: {
        id: "read-1",
        name: "Viewer",
        username: "viewer",
        role: "read",
        assigned_cameras: ["cam_1"],
        preferences: null,
      },
    });

    await waitFor(() => {
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    });
    expect(
      screen.queryByTestId("remove-all-section-cameras-button"),
    ).toBeNull();
  });
});
