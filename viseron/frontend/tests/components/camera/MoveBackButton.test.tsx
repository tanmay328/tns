import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it } from "vitest";

import { MoveBackButton } from "components/camera/MoveBackButton";
import queryClient from "lib/api/client";

import { API_BASE_URL } from "../../mocks/handlers";
import { server } from "../../mocks/server";
import { renderWithContext } from "../../utils/renderWithContext";

function mockDevices(canMoveBack: boolean) {
  server.use(
    http.get(`${API_BASE_URL}/cameras/devices`, () =>
      HttpResponse.json({
        devices: [
          {
            id: "camera:gate",
            role: "standalone",
            host: "198.51.100.1",
            name: "Gate",
            status: "online",
            channels: [{ identifier: "gate", name: "Gate", status: "online" }],
            counts: { total: 1, online: 1, idle: 0, offline: 0, failed: 0 },
            migrated_from: { nvr_name: "Office NVR" },
            can_move_back: canMoveBack,
          },
        ],
      }),
    ),
  );
}

function mockUndo(result: object) {
  const posted: unknown[] = [];
  server.use(
    http.post(`${API_BASE_URL}/direct/migrate/undo`, async ({ request }) => {
      posted.push(await request.json());
      return HttpResponse.json(result);
    }),
  );
  return posted;
}

function renderButton(role: "admin" | "read" = "admin") {
  renderWithContext(
    <MoveBackButton
      cameraIdentifier="gate"
      cameraName="Gate"
      sourceType="camera"
    />,
    {
      queryClient,
      user: {
        id: "1",
        name: "User",
        username: "user",
        role,
        assigned_cameras: null,
        preferences: null,
      },
    },
  );
}

const button = { name: "Move Gate back to the recorder" };

beforeEach(() => queryClient.clear());

describe("MoveBackButton", () => {
  it.each([
    [{ restored: ["gate"], failed: [] }, "Gate is back on Office NVR"],
    [
      { restored: [], failed: [{ identifier: "gate", reason: "No login" }] },
      "Gate was not moved: No login",
    ],
  ])("moves the camera and says how it went", async (result, message) => {
    mockDevices(true);
    const posted = mockUndo(result);
    renderButton();
    fireEvent.click(await screen.findByRole("button", button));
    expect(posted).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Move back" }));
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(posted).toEqual([{ identifiers: ["gate"] }]);
  });

  it("is hidden when there is nothing to go back to", async () => {
    mockDevices(false);
    renderButton();
    await waitFor(() =>
      expect(queryClient.getQueryData(["cameras", "devices"])).toBeDefined(),
    );
    expect(screen.queryByRole("button", button)).not.toBeInTheDocument();
  });

  it("is hidden for everybody but administrators", () => {
    mockDevices(true);
    renderButton("read");
    expect(screen.queryByRole("button", button)).not.toBeInTheDocument();
    expect(queryClient.isFetching()).toBe(0);
  });
});
