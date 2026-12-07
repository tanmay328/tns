import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeAll, describe, expect, it } from "vitest";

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

describe("Cameras Add Camera button and dialog", () => {
  it("opens AddCameraDialog from top-right button and submits POST /api/v1/cameras", async () => {
    let submittedBody: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/v1/cameras", async ({ request }) => {
        submittedBody = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          {
            identifier: submittedBody.identifier,
            name: submittedBody.name,
            message: `Camera '${submittedBody.name}' added successfully`,
          },
          { status: 201 },
        );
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

    const addButton = await screen.findByRole("button", {
      name: /add camera/i,
    });
    fireEvent.click(addButton);

    expect(await screen.findByRole("dialog")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/camera name/i), {
      target: { value: "Lobby Cam" },
    });
    fireEvent.change(screen.getByLabelText(/host \/ ip address/i), {
      target: { value: "192.168.11.24" },
    });
    fireEvent.change(screen.getByLabelText(/^stream path/i), {
      target: { value: "/video/live?channel=2&subtype=0" },
    });
    fireEvent.change(screen.getByLabelText(/^username/i), {
      target: { value: "admin" },
    });
    fireEvent.change(screen.getByLabelText(/^password/i), {
      target: { value: "Tnspl@2026" },
    });

    const submitButtons = screen.getAllByRole("button", {
      name: /add camera/i,
    });
    fireEvent.click(submitButtons[submitButtons.length - 1]);

    await waitFor(() => {
      expect(submittedBody).toMatchObject({
        identifier: "lobby_cam",
        name: "Lobby Cam",
        host: "192.168.11.24",
        port: 554,
        path: "/video/live?channel=2&subtype=0",
        stream_format: "rtsp",
        username: "admin",
        password: "Tnspl@2026",
        enable_go2rtc: true,
        motion_detector: "background_subtractor",
        enable_yolo: false,
      });
    });
  });

  it("hides Add Camera button for Live View Only (read) users", async () => {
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
    expect(
      screen.queryByRole("button", { name: /add camera/i }),
    ).not.toBeInTheDocument();
  });

  it("renders updated empty-state copy without blocking overlay or legacy buttons", async () => {
    server.use(
      http.get("/api/v1/cameras", () => HttpResponse.json({}, { status: 200 })),
      http.get("/api/v1/cameras/failed", () =>
        HttpResponse.json({}, { status: 200 }),
      ),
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
      viseronOverrides: {
        connected: true,
        setupStatus: {
          components: [{ name: "webserver", status: "loaded", domains: [] }],
        } as never,
      },
    });

    expect(
      await screen.findByText("Start with adding cameras or nvr/dvr"),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /open configuration editor/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByRole("link", { name: /view documentation/i }),
    ).not.toBeInTheDocument();
    expect(screen.queryByText(/stuck\? ask for help/i)).not.toBeInTheDocument();

    const emptyState = screen.getByTestId("no-cameras-configured");
    expect(getComputedStyle(emptyState).position).not.toBe("absolute");

    const addNvrBtn = screen.getByRole("button", { name: /add nvr \/ dvr/i });
    fireEvent.click(addNvrBtn);
    expect(await screen.findByRole("dialog")).toBeInTheDocument();
  });
});
