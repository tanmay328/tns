import { fireEvent, screen, waitFor, within } from "@testing-library/react";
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
        enable_onvif: true,
        onvif_port: "auto",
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

  it("discovers NVR via Scan LAN (ONVIF), fetches multi-channel ONVIF profiles, and submits per-channel paths", async () => {
    let profileRequest: Record<string, unknown> | null = null;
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
          ],
        }),
      ),
      http.post("/api/v1/onvif/profiles", async ({ request }) => {
        profileRequest = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          {
            host: profileRequest.host,
            resolved_port: 8000,
            use_https: false,
            device_info: {
              manufacturer: "Hikvision",
              model: "DS-7616NI",
            },
            ptz_supported: true,
            profiles: [],
            channels: [
              {
                video_source_token: "VideoSource_1",
                channel_index: 1,
                main_profile: "Main_1",
                substream_profile: "Sub_1",
                main_path: "/onvif/ch1/main",
                substream_path: "/onvif/ch1/sub",
                profiles: [],
              },
              {
                video_source_token: "VideoSource_2",
                channel_index: 2,
                main_profile: "Main_2",
                substream_profile: "Sub_2",
                main_path: "/onvif/ch2/main",
                substream_path: "/onvif/ch2/sub",
                profiles: [],
              },
            ],
            recommended_main_path: "/onvif/ch1/main",
            recommended_substream_path: "/onvif/ch1/sub",
          },
          { status: 200 },
        );
      }),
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
                path: "/onvif/ch1/main",
              },
              {
                channel: 2,
                identifier: "office_nvr_ch2",
                name: "Office NVR Ch 2",
                path: "/onvif/ch2/main",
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

    fireEvent.click(
      await screen.findByRole("button", { name: /add nvr \/ dvr/i }),
    );
    expect(await screen.findByRole("dialog")).toBeInTheDocument();

    const onvifSwitch = screen.getByLabelText(
      /enable onvif \(ptz \/ imaging \/ device\)/i,
    ) as HTMLInputElement;
    expect(onvifSwitch.checked).toBe(true);

    // 1. Scan LAN (ONVIF) and pick Office NVR chip
    fireEvent.click(
      screen.getByRole("button", { name: /scan lan \(onvif\)/i }),
    );
    const nvrChip = await screen.findByRole("button", {
      name: /office nvr \(192\.168\.11\.75:80\)/i,
    });
    fireEvent.click(nvrChip);

    expect(
      (screen.getByLabelText(/nvr host \/ ip address/i) as HTMLInputElement)
        .value,
    ).toBe("192.168.11.75");
    expect(
      (screen.getByLabelText(/nvr \/ dvr name/i) as HTMLInputElement).value,
    ).toBe("Office NVR");
    expect(
      (screen.getByLabelText(/manual onvif port/i) as HTMLInputElement).value,
    ).toBe("80");

    // 2. Switch ONVIF Port to Auto and Fetch ONVIF Profiles
    fireEvent.mouseDown(
      screen.getByRole("combobox", { name: /^onvif port/i }),
    );
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText(/auto \(80, 8000, 8080, 8899\)/i),
    );
    fireEvent.click(
      screen.getByRole("button", { name: /fetch onvif profiles/i }),
    );

    expect(
      await screen.findByText(/resolved onvif port: 8000/i),
    ).toBeInTheDocument();
    expect(profileRequest).toMatchObject({
      host: "192.168.11.75",
      port: "auto",
    });
    expect(
      screen.getByText(/\/onvif\/ch1\/main · Sub: \/onvif\/ch1\/sub/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/\/onvif\/ch2\/main · Sub: \/onvif\/ch2\/sub/i),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /add 2 channels/i }));

    await waitFor(() => {
      expect(submittedBulk).toMatchObject({
        nvr_name: "Office NVR",
        identifier_prefix: "office_nvr",
        host: "192.168.11.75",
        enable_onvif: true,
        onvif_port: 8000,
        use_substream: true,
        channels: [
          {
            channel: 1,
            name: "Office NVR Ch 1",
            identifier: "office_nvr_ch1",
            path: "/onvif/ch1/main",
            substream_path: "/onvif/ch1/sub",
          },
          {
            channel: 2,
            name: "Office NVR Ch 2",
            identifier: "office_nvr_ch2",
            path: "/onvif/ch2/main",
            substream_path: "/onvif/ch2/sub",
          },
        ],
      });
    });
  });

  it("supports Manual ONVIF port override and disabling Enable ONVIF in AddNvrDialog", async () => {
    const submittedPayloads: Array<Record<string, unknown>> = [];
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
          ],
        }),
      ),
      http.post("/api/v1/nvr/bulk", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        submittedPayloads.push(body);
        return HttpResponse.json(
          {
            nvr_name: body.nvr_name,
            added: [],
            skipped: [],
            message: "Saved NVR",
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

    fireEvent.click(
      await screen.findByRole("button", { name: /add nvr \/ dvr/i }),
    );
    expect(await screen.findByRole("dialog")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/nvr \/ dvr name/i), {
      target: { value: "Warehouse NVR" },
    });
    fireEvent.change(screen.getByLabelText(/nvr host \/ ip address/i), {
      target: { value: "192.168.11.88" },
    });

    fireEvent.mouseDown(
      screen.getByRole("combobox", { name: /^onvif port/i }),
    );
    fireEvent.click(within(screen.getByRole("listbox")).getByText(/^manual$/i));
    fireEvent.change(screen.getByLabelText(/manual onvif port/i), {
      target: { value: "8899" },
    });

    fireEvent.click(screen.getByRole("button", { name: /add 4 channels/i }));

    await waitFor(() => {
      expect(submittedPayloads.length).toBe(1);
    });
    expect(submittedPayloads[0]).toMatchObject({
      host: "192.168.11.88",
      enable_onvif: true,
      onvif_port: 8899,
    });

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    // Reopen and disable Enable ONVIF switch
    fireEvent.click(
      await screen.findByRole("button", { name: /add nvr \/ dvr/i }),
    );
    expect(await screen.findByRole("dialog")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText(/nvr \/ dvr name/i), {
      target: { value: "Legacy DVR" },
    });
    fireEvent.change(screen.getByLabelText(/nvr host \/ ip address/i), {
      target: { value: "192.168.11.99" },
    });
    fireEvent.click(
      screen.getByLabelText(/enable onvif \(ptz \/ imaging \/ device\)/i),
    );

    fireEvent.click(screen.getByRole("button", { name: /add 4 channels/i }));

    await waitFor(() => {
      expect(submittedPayloads.length).toBe(2);
    });
    expect(submittedPayloads[1]).toMatchObject({
      host: "192.168.11.99",
      enable_onvif: false,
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
