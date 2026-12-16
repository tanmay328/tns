import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeAll, describe, expect, it } from "vitest";

import queryClient from "lib/api/client";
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
  it("probes online channels and submits bulk POST /api/v1/nvr/bulk in Manual RTSP mode", async () => {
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

    queryClient.clear();
    renderWithContext(<Cameras />, {
      queryClient,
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

    expect(
      screen.queryByLabelText(/enable live view \(go2rtc\)/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByText(/synced with recording & storage defaults/i),
    ).not.toBeInTheDocument();

    const advancedAccordion = screen.getByTestId(
      "advanced-recording-ai-accordion",
    );
    const advancedSummary = within(advancedAccordion).getByRole("button", {
      name: /advanced recording & ai/i,
    });
    expect(advancedSummary).toHaveAttribute("aria-expanded", "false");
    expect(
      screen.queryByLabelText(/enable ai detection \(yolo\)/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText(/24\/7 continuous recording/i),
    ).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^manual rtsp$/i }));
    expect(
      screen.getByLabelText(/nvr \/ dvr company \(brand preset\)/i),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText(/main stream path template/i),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText(/substream path template/i),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/^from$/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^to$/i)).toBeInTheDocument();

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
        enable_go2rtc: true,
        motion_detector: "none",
        enable_yolo: false,
        trigger_motion_recording: false,
        continuous_recording: false,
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

  it("defaults to ONVIF mode, filters Autocomplete, syncs device switch, loads OSD names & search, and probes explicit channel_paths", async () => {
    const profileRequests: Array<Record<string, unknown>> = [];
    let probeRequest: Record<string, unknown> | null = null;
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
        const body = (await request.json()) as Record<string, unknown>;
        profileRequests.push(body);
        if (body.host === "192.168.11.30") {
          return HttpResponse.json(
            {
              host: body.host,
              resolved_port: 8899,
              use_https: false,
              device_info: {
                manufacturer: "Dahua",
                model: "IPC-HDW2431T",
              },
              ptz_supported: true,
              profiles: [],
              channels: [
                {
                  video_source_token: "VideoSource_1",
                  channel_index: 1,
                  channel_name: "Old Gate",
                  rtsp_port: 554,
                  main_profile: "Old_Main",
                  substream_profile: "Old_Sub",
                  main_path: "/old/ch1/main",
                  substream_path: "/old/ch1/sub",
                  profiles: [],
                },
              ],
              recommended_main_path: "/old/ch1/main",
              recommended_substream_path: "/old/ch1/sub",
              recommended_rtsp_port: 554,
            },
            { status: 200 },
          );
        }

        return HttpResponse.json(
          {
            host: body.host,
            resolved_port: 8000,
            use_https: false,
            device_info: {
              manufacturer: "CP Plus",
              model: "CP-VNR-3216",
            },
            ptz_supported: true,
            profiles: [],
            channels: [
              {
                video_source_token: "00100",
                channel_index: 1,
                channel_name: "TRANING ENTRY",
                rtsp_port: 554,
                main_profile: "00100",
                substream_profile: "ch1_sub1",
                main_path: "/unicast/c1/s0/live",
                substream_path: "/unicast/c1/s1/live",
                profiles: [],
              },
              {
                video_source_token: "00800",
                channel_index: 8,
                channel_name: "MAIN ENTRY",
                rtsp_port: 8554,
                main_profile: "ch8_main",
                substream_profile: "ch8_sub1",
                main_path: "/unicast/c8/s0/live",
                substream_path: "/unicast/c8/s1/live",
                profiles: [],
              },
            ],
            recommended_main_path: "/unicast/c1/s0/live",
            recommended_substream_path: "/unicast/c1/s1/live",
            recommended_rtsp_port: 554,
          },
          { status: 200 },
        );
      }),
      http.post("/api/v1/nvr/probe", async ({ request }) => {
        probeRequest = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json({
          channels: [
            {
              channel: 1,
              path: "/unicast/c1/s0/live",
              status: "online",
              codec: "h264",
              width: 1920,
              height: 1080,
              error: null,
            },
            {
              channel: 8,
              path: "/unicast/c8/s0/live",
              status: "online",
              codec: "h265",
              width: 3840,
              height: 2160,
              error: null,
            },
          ],
          online_count: 2,
          total_probed: 2,
          auth_failed: false,
        });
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
                name: "TRANING ENTRY",
                path: "/unicast/c1/s0/live",
              },
              {
                channel: 8,
                identifier: "office_nvr_ch8",
                name: "MAIN ENTRY",
                path: "/unicast/c8/s0/live",
              },
            ],
            skipped: [],
            message: "Added 2 channels from 'Office NVR'",
          },
          { status: 201 },
        );
      }),
    );

    queryClient.clear();
    renderWithContext(<Cameras />, {
      queryClient,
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

    // Defaults to ONVIF mode and hides Manual RTSP fields.
    expect(screen.getByRole("button", { name: /^onvif$/i })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(
      screen.queryByLabelText(/nvr \/ dvr company \(brand preset\)/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText(/main stream path template/i),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByLabelText(/substream path template/i),
    ).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/^format$/i)).not.toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: /add 0 channels/i }),
    ).toBeDisabled();

    const onvifSwitch = screen.getByLabelText(
      /enable onvif \(ptz \/ imaging \/ device\)/i,
    ) as HTMLInputElement;
    expect(onvifSwitch.checked).toBe(true);

    // 1. Scan LAN (ONVIF), filter searchable Autocomplete, and select Device A.
    fireEvent.click(
      screen.getByRole("button", { name: /scan lan \(onvif\)/i }),
    );
    const deviceCombobox = await screen.findByRole("combobox", {
      name: /discovered onvif devices/i,
    });
    fireEvent.focus(deviceCombobox);
    fireEvent.change(deviceCombobox, { target: { value: "Front" } });
    const listboxA = await screen.findByRole("listbox");
    expect(within(listboxA).getByText(/front gate onvif/i)).toBeInTheDocument();
    expect(within(listboxA).queryByText(/office nvr/i)).not.toBeInTheDocument();

    fireEvent.click(
      within(listboxA).getByRole("option", { name: /front gate onvif/i }),
    );

    expect(
      (screen.getByLabelText(/nvr \/ dvr name/i) as HTMLInputElement).value,
    ).toBe("Front Gate ONVIF");
    expect(
      (screen.getByLabelText(/id prefix/i) as HTMLInputElement).value,
    ).toBe("front_gate_onvif");
    expect(
      (screen.getByLabelText(/nvr host \/ ip address/i) as HTMLInputElement)
        .value,
    ).toBe("192.168.11.30");
    expect(
      (screen.getByLabelText(/manual onvif port/i) as HTMLInputElement).value,
    ).toBe("8899");

    // Fetch ONVIF profiles + search on Device A to verify switching clears stale state.
    fireEvent.click(
      screen.getByRole("button", { name: /fetch onvif profiles/i }),
    );
    expect(await screen.findByDisplayValue("Old Gate")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/search channels/i), {
      target: { value: "Old" },
    });

    // 2. Switch to Device B (Office NVR) via Autocomplete and verify full sync & reset.
    fireEvent.mouseDown(
      screen.getByRole("combobox", { name: /discovered onvif devices/i }),
    );
    const listboxB = await screen.findByRole("listbox");
    fireEvent.click(
      within(listboxB).getByRole("option", { name: /office nvr/i }),
    );

    expect(
      (screen.getByLabelText(/nvr \/ dvr name/i) as HTMLInputElement).value,
    ).toBe("Office NVR");
    expect(
      (screen.getByLabelText(/id prefix/i) as HTMLInputElement).value,
    ).toBe("office_nvr");
    expect(
      (screen.getByLabelText(/nvr host \/ ip address/i) as HTMLInputElement)
        .value,
    ).toBe("192.168.11.75");
    expect(
      (screen.getByLabelText(/manual onvif port/i) as HTMLInputElement).value,
    ).toBe("80");
    expect(screen.queryByDisplayValue("Old Gate")).not.toBeInTheDocument();
    expect(screen.queryByText(/resolved onvif port:/i)).not.toBeInTheDocument();
    expect(screen.queryByLabelText(/search channels/i)).not.toBeInTheDocument();

    // 3. Switch ONVIF Port to Auto and Fetch ONVIF Profiles for Office NVR.
    fireEvent.mouseDown(screen.getByRole("combobox", { name: /^onvif port/i }));
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText(
        /auto \(80, 8000, 8080, 8899\)/i,
      ),
    );
    fireEvent.click(
      screen.getByRole("button", { name: /fetch onvif profiles/i }),
    );

    expect(
      await screen.findByText(/resolved onvif port: 8000/i),
    ).toBeInTheDocument();
    expect(profileRequests[1]).toMatchObject({
      host: "192.168.11.75",
      port: "auto",
    });

    // OSD channel_name values populate editable channel inputs.
    expect(screen.getByDisplayValue("TRANING ENTRY")).toBeInTheDocument();
    expect(screen.getByDisplayValue("MAIN ENTRY")).toBeInTheDocument();

    // Search Channels filters by OSD name and stream path, and Clear restores all rows.
    const searchInput = screen.getByLabelText(/search channels/i);
    fireEvent.change(searchInput, { target: { value: "MAIN" } });
    expect(screen.getByDisplayValue("MAIN ENTRY")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("TRANING ENTRY")).not.toBeInTheDocument();

    fireEvent.change(searchInput, { target: { value: "/unicast/c1/s0" } });
    expect(screen.getByDisplayValue("TRANING ENTRY")).toBeInTheDocument();
    expect(screen.queryByDisplayValue("MAIN ENTRY")).not.toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /clear channel search/i }),
    );
    expect(screen.getByDisplayValue("TRANING ENTRY")).toBeInTheDocument();
    expect(screen.getByDisplayValue("MAIN ENTRY")).toBeInTheDocument();

    // 4. Probe Online Channels posts explicit channel_paths without path_template.
    const probeBtn = screen.getByRole("button", {
      name: /probe online channels/i,
    });
    expect(probeBtn).toBeEnabled();
    fireEvent.click(probeBtn);

    expect(
      await screen.findByText(/found 2 online channels out of 2 probed/i),
    ).toBeInTheDocument();
    expect(probeRequest).toMatchObject({
      host: "192.168.11.75",
      channel_paths: {
        "1": "/unicast/c1/s0/live",
        "8": "/unicast/c8/s0/live",
      },
      channels: [1, 8],
    });
    expect(probeRequest).not.toHaveProperty("path_template");

    // 5. Submit sends explicit per-channel path, substream_path, port, and OSD name.
    fireEvent.click(screen.getByRole("button", { name: /add 2 channels/i }));

    await waitFor(() => {
      expect(submittedBulk).toMatchObject({
        nvr_name: "Office NVR",
        identifier_prefix: "office_nvr",
        brand: "onvif",
        host: "192.168.11.75",
        path_template: "",
        substream_path_template: "",
        enable_onvif: true,
        onvif_port: 8000,
        use_substream: true,
        channels: [
          {
            channel: 1,
            name: "TRANING ENTRY",
            identifier: "office_nvr_ch1",
            path: "/unicast/c1/s0/live",
            substream_path: "/unicast/c1/s1/live",
            port: 554,
          },
          {
            channel: 8,
            name: "MAIN ENTRY",
            identifier: "office_nvr_ch8",
            path: "/unicast/c8/s0/live",
            substream_path: "/unicast/c8/s1/live",
            port: 8554,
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

    queryClient.clear();
    renderWithContext(<Cameras />, {
      queryClient,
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

    fireEvent.click(screen.getByRole("button", { name: /^manual rtsp$/i }));
    fireEvent.change(screen.getByLabelText(/nvr \/ dvr name/i), {
      target: { value: "Warehouse NVR" },
    });
    fireEvent.change(screen.getByLabelText(/nvr host \/ ip address/i), {
      target: { value: "192.168.11.88" },
    });

    fireEvent.mouseDown(screen.getByRole("combobox", { name: /^onvif port/i }));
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

    // Reopen, switch to Manual RTSP, and disable Enable ONVIF switch
    fireEvent.click(
      await screen.findByRole("button", { name: /add nvr \/ dvr/i }),
    );
    expect(await screen.findByRole("dialog")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /^manual rtsp$/i }));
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

  it("collapses Advanced Recording & AI by default (Everything Off) and supports explicit overrides when expanded", async () => {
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

    queryClient.clear();
    renderWithContext(<Cameras />, {
      queryClient,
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
    const dialog = await screen.findByRole("dialog");

    expect(
      within(dialog).queryByLabelText(/enable live view \(go2rtc\)/i),
    ).not.toBeInTheDocument();

    const accordion = within(dialog).getByTestId(
      "advanced-recording-ai-accordion",
    );
    const summaryBtn = within(accordion).getByRole("button", {
      name: /advanced recording & ai/i,
    });
    expect(summaryBtn).toHaveAttribute("aria-expanded", "false");
    expect(
      within(accordion).queryByLabelText(/use substream for detection/i),
    ).not.toBeInTheDocument();

    // Expand Advanced Recording & AI and enable Motion + Record on Motion + YOLO + Continuous
    fireEvent.click(summaryBtn);
    expect(summaryBtn).toHaveAttribute("aria-expanded", "true");
    await waitFor(() => {
      expect(
        within(accordion).getByLabelText(/motion detector/i),
      ).toBeVisible();
      expect(
        within(accordion).getByLabelText(/use substream for detection/i),
      ).toBeInTheDocument();
      expect(
        within(accordion).getByLabelText(/enable ai detection \(yolo\)/i),
      ).toBeInTheDocument();
      expect(
        within(accordion).getByLabelText(/24\/7 continuous recording/i),
      ).toBeInTheDocument();
    });

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^manual rtsp$/i }),
    );
    fireEvent.change(within(dialog).getByLabelText(/nvr \/ dvr name/i), {
      target: { value: "AI NVR" },
    });
    fireEvent.change(within(dialog).getByLabelText(/nvr host \/ ip address/i), {
      target: { value: "192.168.11.90" },
    });

    fireEvent.mouseDown(within(accordion).getByLabelText(/motion detector/i));
    const motionListbox = screen.getByRole("listbox");
    expect(
      within(motionListbox).getByText(/onvif camera \/ nvr hardware events/i),
    ).toBeInTheDocument();
    expect(
      within(motionListbox).getByText(/^mog2 \(local hardware/i),
    ).toBeInTheDocument();
    fireEvent.click(within(motionListbox).getByText(/background subtractor/i));
    fireEvent.click(within(accordion).getByLabelText(/record on motion/i));
    fireEvent.click(
      within(accordion).getByLabelText(/enable ai detection \(yolo\)/i),
    );
    fireEvent.click(
      within(accordion).getByLabelText(/24\/7 continuous recording/i),
    );

    fireEvent.click(
      within(dialog).getByRole("button", { name: /add 4 channels/i }),
    );

    await waitFor(() => {
      expect(submittedPayloads.length).toBe(1);
    });
    expect(submittedPayloads[0]).toMatchObject({
      enable_go2rtc: true,
      motion_detector: "background_subtractor",
      trigger_motion_recording: true,
      enable_yolo: true,
      continuous_recording: true,
      use_substream: true,
    });
  });

  it("hides Add NVR / DVR button for non-admin users", async () => {
    queryClient.clear();
    renderWithContext(<Cameras />, {
      queryClient,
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

  it("closes Add NVR dialog and stays closed when cameras transition from empty to populated", async () => {
    let added = false;
    server.use(
      http.get("/api/v1/cameras", () =>
        HttpResponse.json(
          added
            ? {
                ai_nvr_ch1: {
                  identifier: "ai_nvr_ch1",
                  name: "Ch 1",
                  width: 1280,
                  height: 720,
                  access_token: "tok1",
                  mainstream: { width: 1280, height: 720 },
                  still_image: {
                    refresh_interval: 10,
                    available: true,
                    width: 1280,
                    height: 720,
                  },
                  is_on: true,
                  connected: true,
                  live_stream_available: true,
                  source_type: "nvr",
                },
              }
            : {},
        ),
      ),
      http.get("/api/v1/cameras/failed", () => HttpResponse.json({})),
      http.get("/api/v1/nvr/presets", () =>
        HttpResponse.json({
          presets: [
            {
              id: "hikvision",
              label: "Hikvision",
              vendor_group: "Hikvision OEM",
              default_port: 554,
              default_stream_format: "rtsp",
              main_path_template: "/Streaming/Channels/{ch}01",
              sub_path_template: "/Streaming/Channels/{ch}02",
              notes: "",
            },
          ],
        }),
      ),
      http.get("/api/v1/recording/settings", () =>
        HttpResponse.json({
          mode: "off",
          ai_engine: "none",
          motion_detector: { engine: "none" },
          storage: { continuous: { enabled: false } },
        }),
      ),
      http.post("/api/v1/nvr/bulk", async () => {
        added = true;
        return HttpResponse.json(
          {
            nvr_name: "Test NVR",
            added: [{ identifier: "ai_nvr_ch1" }],
            skipped: [],
            message: "Saved NVR",
          },
          { status: 201 },
        );
      }),
    );

    queryClient.clear();
    renderWithContext(<Cameras />, {
      queryClient,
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

    fireEvent.click(
      await screen.findByRole("button", { name: /add nvr \/ dvr/i }),
    );
    const dialog = await screen.findByRole("dialog");

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^manual rtsp$/i }),
    );
    fireEvent.change(within(dialog).getByLabelText(/nvr \/ dvr name/i), {
      target: { value: "Test NVR" },
    });
    fireEvent.change(within(dialog).getByLabelText(/nvr host \/ ip address/i), {
      target: { value: "192.168.11.90" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: /add 4 channels/i }),
    );

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });
    expect(await screen.findByTestId("source-filter-nvr")).toBeInTheDocument();
  });
});
