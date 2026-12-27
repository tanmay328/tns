import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeAll, describe, expect, it } from "vitest";

import { useRetryCamera } from "lib/api/cameras";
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

describe("Camera individual retry and Retry All buttons", () => {
  it("calls POST /api/v1/cameras/retry and POST /api/v1/cameras/:id/retry for admins", async () => {
    let retryAllCalled = false;
    let retriedCameraId: string | null = null;

    server.use(
      http.post("/api/v1/cameras/retry", () => {
        retryAllCalled = true;
        return HttpResponse.json({
          retried: ["camera1"],
          count: 1,
          message: "Retrying connection for 1 camera",
        });
      }),
      http.post("/api/v1/cameras/:cameraId/retry", ({ params }) => {
        retriedCameraId = String(params.cameraId);
        return HttpResponse.json({
          identifier: retriedCameraId,
          retried: [retriedCameraId],
          message: `Retrying connection for '${retriedCameraId}'`,
        });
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

    const retryAllBtn = await screen.findByTestId("retry-all-cameras-button");
    fireEvent.click(retryAllBtn);
    await waitFor(() => {
      expect(retryAllCalled).toBe(true);
    });

    const retryCardButtons = await screen.findAllByTestId("camera-retry-button");
    fireEvent.click(retryCardButtons[0]);
    await waitFor(() => {
      expect(retriedCameraId).toBeTruthy();
    });
  });

  it("tells the server when nobody asked for a retry", async () => {
    const asked: (string | null)[] = [];
    server.use(
      http.post("/api/v1/cameras/:cameraId/retry", ({ request }) => {
        asked.push(new URL(request.url).searchParams.get("automatic"));
        return HttpResponse.json({ identifier: "a", retried: [] });
      }),
    );
    const Page = () => {
      const button = useRetryCamera();
      const page = useRetryCamera({ silent: true });
      return (
        <button
          type="button"
          onClick={() => {
            button.mutate("a", { onSettled: () => page.mutate("a") });
          }}
        >
          Go
        </button>
      );
    };
    renderWithContext(<Page />);
    fireEvent.click(screen.getByRole("button", { name: "Go" }));
    await waitFor(() => expect(asked).toEqual([null, "true"]));
  });

  it("hides Retry All and per-card retry buttons for read-only users", async () => {
    renderWithContext(<Cameras />, {
      auth: { enabled: true, onboarding_complete: true },
      user: {
        id: "read-1",
        name: "Viewer",
        username: "viewer",
        role: "read",
        assigned_cameras: ["camera1"],
        preferences: null,
      },
    });

    await waitFor(() => {
      expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
    });
    expect(screen.queryByTestId("retry-all-cameras-button")).toBeNull();
    expect(screen.queryByTestId("camera-retry-button")).toBeNull();
  });
});
