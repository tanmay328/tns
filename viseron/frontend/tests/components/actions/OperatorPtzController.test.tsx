import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";

import { OperatorPtzController } from "components/actions/ptz/OperatorPtzController";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";

const CAMERA = "synthetic_ptz_cam";

function recordCalls() {
  const calls: { path: string; body: unknown }[] = [];
  server.use(
    http.get(`${API_BASE_URL}/ptz/${CAMERA}/presets`, () =>
      HttpResponse.json({ presets: [{ token: "p1", name: "Gate" }] }),
    ),
    http.post(`${API_BASE_URL}/ptz/${CAMERA}/:action`, async ({ params, request }) => {
      calls.push({ path: String(params.action), body: await request.json() });
      return HttpResponse.json({ success: true });
    }),
  );
  return calls;
}

describe("OperatorPtzController", () => {
  it("moves while a direction is held and stops on release", async () => {
    const calls = recordCalls();
    renderWithContext(<OperatorPtzController cameraIdentifier={CAMERA} />);
    fireEvent.click(screen.getByTestId("operator-ptz-button"));
    const up = await screen.findByRole("button", { name: "Up" });

    fireEvent.pointerDown(up);
    await waitFor(() => expect(calls).toHaveLength(1));
    expect(calls[0].path).toBe("move");
    expect(calls[0].body).toMatchObject({ tilt: 0.5 });

    fireEvent.pointerUp(up);
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1].path).toBe("stop");

    fireEvent.pointerLeave(up);
    await new Promise((r) => {
      setTimeout(r, 20);
    });
    expect(calls).toHaveLength(2);
  });

  it("lists presets and shows camera errors", async () => {
    recordCalls();
    server.use(
      http.post(`${API_BASE_URL}/ptz/${CAMERA}/home`, () =>
        HttpResponse.json(
          { error: "The camera rejected the PTZ command" },
          { status: 502 },
        ),
      ),
    );
    renderWithContext(<OperatorPtzController cameraIdentifier={CAMERA} />);
    fireEvent.click(screen.getByTestId("operator-ptz-button"));
    expect(await screen.findByLabelText("Go to preset")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Home" }));
    expect(
      await screen.findByText(/rejected the PTZ command/),
    ).toBeInTheDocument();
  });

  it("offers only zoom for a camera without a motor to turn", async () => {
    recordCalls();
    renderWithContext(
      <OperatorPtzController cameraIdentifier={CAMERA} zoomOnly />,
    );
    fireEvent.click(screen.getByTestId("operator-ptz-button"));
    for (const name of ["Up", "Down", "Left", "Right"]) {
      expect(screen.getByRole("button", { name })).toBeDisabled();
    }
    expect(screen.getByRole("button", { name: "Zoom in" })).toBeEnabled();
    expect(screen.getByText(/can only zoom/)).toBeInTheDocument();
  });
});
