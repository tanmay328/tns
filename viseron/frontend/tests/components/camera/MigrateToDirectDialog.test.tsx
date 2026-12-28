import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { MigrateToDirectDialog } from "components/camera/MigrateToDirectDialog";
import type { CameraDevice } from "lib/api/cameras";
import queryClient from "lib/api/client";

import { server } from "../../mocks/server";
import { renderWithContext } from "../../utils/renderWithContext";

const DEVICE: CameraDevice = {
  id: "nvr:192.0.2.10",
  role: "nvr",
  host: "192.0.2.10",
  name: "Lobby NVR",
  status: "online",
  channels: [],
  counts: { total: 2, online: 2, idle: 0, offline: 0, failed: 0 },
};

function channel(
  number: number,
  ip: string | null,
  reachable: boolean,
  onLocalSubnet = reachable,
) {
  return {
    identifier: `site_ch${number}`,
    name: `Cam ${number}`,
    channel: number,
    source_ip: ip,
    model: null,
    serial: null,
    reachable,
    on_local_subnet: onLocalSubnet,
  };
}

function useSources(supported: boolean, channels: unknown[]) {
  server.use(
    http.post("/api/v1/direct/channel-sources", () =>
      HttpResponse.json({
        host: DEVICE.host,
        supported,
        adapter: null,
        channels,
      }),
    ),
  );
}

beforeEach(() => {
  queryClient.clear();
  server.use(
    http.post("/api/v1/direct/preview", () =>
      HttpResponse.json({ image: null }),
    ),
    http.post("/api/v1/onvif/profiles", () =>
      HttpResponse.json(
        { status: 502, error: "onvif_connection_failed", message: "off" },
        { status: 502 },
      ),
    ),
    http.post("/api/v1/direct/detect-rtsp", () =>
      HttpResponse.json({
        status: "online",
        error: null,
        label: "Brand X",
        main_path: "/main",
        substream_path: "",
        main: null,
        sub: null,
      }),
    ),
  );
});

function open() {
  renderWithContext(
    <MigrateToDirectDialog device={DEVICE} onClose={vi.fn()} />,
    {
      queryClient,
    },
  );
  return within(screen.getByRole("dialog"));
}

describe("MigrateToDirectDialog", () => {
  it("moves reachable cameras, keeps their ID, and can undo", async () => {
    let moved: { cameras: Array<Record<string, unknown>> } | null = null;
    let undone: unknown = null;
    useSources(true, [
      channel(1, "198.51.100.21", true),
      channel(2, "10.9.9.2", false),
    ]);
    server.use(
      http.post("/api/v1/direct/migrate", async ({ request }) => {
        moved = (await request.json()) as typeof moved;
        return HttpResponse.json({
          migrated: [
            {
              identifier: "site_ch1",
              name: "Cam 1",
              host: "198.51.100.21",
              motion_on_this_pc: true,
            },
          ],
          failed: [],
        });
      }),
      http.post("/api/v1/direct/migrate/undo", async ({ request }) => {
        undone = await request.json();
        return HttpResponse.json({ restored: ["site_ch1"], failed: [] });
      }),
    );

    const dialog = open();
    expect(
      await dialog.findByText(/recorder's own network ports/i),
    ).toBeInTheDocument();
    // Only the camera in this network is preselected.
    expect(
      dialog.getByText("The recorder reports 10.9.9.2"),
    ).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("button", { name: "Continue with 1" }));
    fireEvent.click(dialog.getByRole("button", { name: "Connect" }));
    fireEvent.click(await dialog.findByRole("button", { name: "Review 1" }));
    fireEvent.click(dialog.getByRole("button", { name: "Move 1 camera" }));

    expect(
      await dialog.findByText("1 moved to direct connection."),
    ).toBeInTheDocument();
    expect(
      dialog.getByText(/this PC now detects motion for 1 camera/i),
    ).toBeInTheDocument();
    expect(moved!.cameras).toHaveLength(1);
    expect(moved!.cameras[0]).toMatchObject({
      identifier: "site_ch1",
      host: "198.51.100.21",
      path: "/main",
      enable_onvif: false,
      connection: "rtsp",
    });

    fireEvent.click(dialog.getByRole("button", { name: "Undo" }));
    expect(
      await dialog.findByText("1 back on the recorder."),
    ).toBeInTheDocument();
    expect(undone).toEqual({ identifiers: ["site_ch1"] });
  });

  it("fills in cameras that were slow to answer and moves only ticked ones", async () => {
    useSources(true, [
      channel(1, "198.51.100.21", true),
      channel(2, "198.51.100.22", false, true),
      channel(3, "198.51.100.23", false, true),
    ]);
    server.use(
      http.post("/api/v1/onvif/discover", () =>
        HttpResponse.json({
          devices: [{ host: "198.51.100.22", port: 80, name: "Found" }],
        }),
      ),
    );
    const dialog = open();
    expect(
      await dialog.findByText(
        /2 cameras \(Cam 2 and Cam 3\) have not answered yet/i,
      ),
    ).toBeInTheDocument();
    expect(dialog.getByLabelText("Camera IP for Cam 2")).toHaveValue(
      "198.51.100.22",
    );
    expect(dialog.getAllByText("No answer yet")).toHaveLength(2);
    expect(
      dialog.getByRole("button", { name: "Continue with 3" }),
    ).toBeEnabled();

    fireEvent.click(
      dialog.getByRole("button", { name: "Scan network for cameras" }),
    );
    expect(
      await dialog.findByText(/1 camera \(Cam 3\) has not answered yet/i),
    ).toBeInTheDocument();
    expect(dialog.getAllByText("Reachable")).toHaveLength(2);

    fireEvent.click(dialog.getByRole("checkbox", { name: "3 of 3 selected" }));
    expect(
      dialog.getByRole("button", { name: "Continue with 0" }),
    ).toBeDisabled();
    fireEvent.click(dialog.getByRole("checkbox", { name: "Move Cam 1" }));
    expect(
      dialog.getByRole("button", { name: "Continue with 1" }),
    ).toBeEnabled();
    expect(dialog.getAllByText("Stays on NVR")).toHaveLength(2);
  });

  it("lets the operator pair channels by hand and blocks duplicates", async () => {
    useSources(false, [channel(1, null, false), channel(2, null, false)]);
    const dialog = open();
    expect(
      await dialog.findByText(/does not report its camera addresses/i),
    ).toBeInTheDocument();
    expect(
      dialog.getByRole("button", { name: "Continue with 0" }),
    ).toBeDisabled();

    fireEvent.change(dialog.getByLabelText("Camera IP for Cam 1"), {
      target: { value: "198.51.100.5" },
    });
    expect(
      dialog.getByRole("button", { name: "Continue with 1" }),
    ).toBeEnabled();
    fireEvent.change(dialog.getByLabelText("Camera IP for Cam 2"), {
      target: { value: "198.51.100.5" },
    });
    expect(dialog.getAllByText("Used for another channel")).toHaveLength(2);
    expect(
      dialog.getByRole("button", { name: "Continue with 2" }),
    ).toBeDisabled();
  });
});
