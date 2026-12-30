import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, describe, expect, test, vi } from "vitest";

import { RecordingDownloadButton } from "components/recording/RecordingDownloadButton";

describe("RecordingDownloadButton", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  test("exports one recording as TNS Video with a password", async () => {
    const bodies: Array<Record<string, unknown>> = [];
    server.use(
      http.get(`${API_BASE_URL}/proof`, () =>
        HttpResponse.json({ key: "AB CD", player_available: true }),
      ),
      http.post(
        `${API_BASE_URL}/recordings/camera1/42/export`,
        async ({ request }) => {
          bodies.push((await request.json()) as Record<string, unknown>);
          return new HttpResponse(new Uint8Array([84, 78, 83]), {
            status: 200,
            headers: {
              "Content-Type": "application/zip",
              "Content-Disposition": 'attachment; filename="camera1.zip"',
            },
          });
        },
      ),
    );
    vi.spyOn(window.URL, "createObjectURL").mockReturnValue("blob:x");
    vi.spyOn(window.URL, "revokeObjectURL").mockImplementation(() => {});
    const click = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => {});

    renderWithContext(
      <RecordingDownloadButton
        cameraIdentifier="camera1"
        cameraName="Gate"
        recordingId={42}
        ariaLabel="Download Recording"
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: "Download Recording" }));
    expect(await screen.findByText("Download")).toBeInTheDocument();
    expect(screen.getByText("Download with proof")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("download-tns-video"));

    const start = await screen.findByTestId("tns-video-start");
    fireEvent.change(screen.getByTestId("tns-video-password"), {
      target: { value: "short" },
    });
    expect(start).toBeDisabled();
    fireEvent.change(screen.getByTestId("tns-video-password"), {
      target: { value: "evidence-2026" },
    });
    fireEvent.change(screen.getByTestId("tns-video-confirm"), {
      target: { value: "evidence-2026" },
    });
    await waitFor(() =>
      expect(screen.getByTestId("tns-video-include-player")).toHaveProperty(
        "checked",
        true,
      ),
    );
    expect(start).toBeEnabled();
    fireEvent.click(start);

    await waitFor(() => expect(click).toHaveBeenCalledTimes(1));
    expect(bodies).toEqual([
      expect.objectContaining({
        password: "evidence-2026",
        include_player: true,
      }),
    ]);
    expect(bodies[0]).not.toHaveProperty("start_timestamp");
  });

  test("is disabled without a recording", () => {
    renderWithContext(
      <RecordingDownloadButton
        cameraIdentifier="camera1"
        recordingId={undefined}
        ariaLabel="Download Recording"
      />,
    );
    expect(
      screen.getByRole("button", { name: "Download Recording" }),
    ).toBeDisabled();
  });
});
