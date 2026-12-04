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

describe("Cameras Add NVR / DVR button and dialog", () => {
  it("probes online channels and submits bulk POST /api/v1/nvr/bulk", async () => {
    let submittedBulk: Record<string, unknown> | null = null;
    server.use(
      http.get("/api/v1/nvr/presets", () =>
        HttpResponse.json({
          presets: [
            {
              id: "hikvision",
              label: "Hikvision / HiLook / Prama / Ezviz",
              vendor_group: "Hikvision OEM",
              main_path_template: "/Streaming/Channels/{ch}01",
              sub_path_template: "/Streaming/Channels/{ch}02",
              default_port: 554,
              default_stream_format: "rtsp",
              notes: "Hikvision RTSP",
            },
            {
              id: "dahua",
              label: "Dahua / Lorex / Amcrest",
              vendor_group: "Dahua OEM",
              main_path_template: "/cam/realmonitor?channel={ch}&subtype=0",
              sub_path_template: "/cam/realmonitor?channel={ch}&subtype=1",
              default_port: 554,
              default_stream_format: "rtsp",
              notes: "Dahua RTSP",
            },
          ],
        }),
      ),
      http.post("/api/v1/nvr/probe", () =>
        HttpResponse.json({
          channels: [
            {
              channel: 1,
              path: "/Streaming/Channels/101",
              status: "online",
              codec: "h264",
              width: 1920,
              height: 1080,
              error: null,
            },
            {
              channel: 2,
              path: "/Streaming/Channels/201",
              status: "offline",
              codec: null,
              width: null,
              height: null,
              error: "No video stream",
            },
            {
              channel: 3,
              path: "/Streaming/Channels/301",
              status: "online",
              codec: "hevc",
              width: 2560,
              height: 1440,
              error: null,
            },
            {
              channel: 4,
              path: "/Streaming/Channels/401",
              status: "offline",
              codec: null,
              width: null,
              height: null,
              error: "No video stream",
            },
          ],
          online_count: 2,
          total_probed: 4,
          auth_failed: false,
        }),
      ),
      http.post("/api/v1/nvr/bulk", async ({ request }) => {
        submittedBulk = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          {
            nvr_name: submittedBulk.nvr_name,
            added: [
              {
                channel: 1,
                identifier: "office_nvr_ch1",
                name: "Office NVR Ch 1",
                path: "/Streaming/Channels/101",
              },
              {
                channel: 3,
                identifier: "office_nvr_ch3",
                name: "Office NVR Ch 3",
                path: "/Streaming/Channels/301",
              },
            ],
            skipped: [],
            message: "Added 2 channels from 'Office NVR'",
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

    const addNvrBtn = await screen.findByRole("button", {
      name: /add nvr \/ dvr/i,
    });
    fireEvent.click(addNvrBtn);

    expect(await screen.findByRole("dialog")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/nvr \/ dvr name/i), {
      target: { value: "Office NVR" },
    });
    fireEvent.change(screen.getByLabelText(/nvr host \/ ip address/i), {
      target: { value: "192.168.1.100" },
    });
    fireEvent.change(screen.getByLabelText(/^password/i), {
      target: { value: "Pass@123" },
    });

    fireEvent.click(
      screen.getByRole("button", { name: /probe online channels/i }),
    );

    expect(
      await screen.findByText(/found 2 online channels out of 4 probed/i),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add 2 channels/i }));

    await waitFor(() => {
      expect(submittedBulk).toMatchObject({
        nvr_name: "Office NVR",
        identifier_prefix: "office_nvr",
        brand: "hikvision",
        host: "192.168.1.100",
        port: 554,
        path_template: "/Streaming/Channels/{ch}01",
        substream_path_template: "/Streaming/Channels/{ch}02",
        use_substream: true,
        channels: [
          {
            channel: 1,
            name: "Office NVR Ch 1",
            identifier: "office_nvr_ch1",
          },
          {
            channel: 3,
            name: "Office NVR Ch 3",
            identifier: "office_nvr_ch3",
          },
        ],
      });
    });
  });

  it("hides Add NVR / DVR button for non-admin users", async () => {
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
      screen.queryByRole("button", { name: /add nvr \/ dvr/i }),
    ).not.toBeInTheDocument();
  });
});
