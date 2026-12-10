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

describe("Cameras Add Camera button and dialog", () => {
  it("opens AddCameraDialog in Manual RTSP mode and submits POST /api/v1/cameras", async () => {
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

    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(
      within(dialog).queryByLabelText(/enable live view \(go2rtc\)/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByText(/synced with recording & storage defaults/i),
    ).not.toBeInTheDocument();
    const advancedBtn = within(
      within(dialog).getByTestId("advanced-recording-ai-accordion"),
    ).getByRole("button", { name: /advanced recording & ai/i });
    expect(advancedBtn).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^manual rtsp$/i }),
    );
    expect(within(dialog).getByLabelText(/^format$/i)).toBeInTheDocument();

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
        motion_detector: "none",
        enable_yolo: false,
        trigger_motion_recording: false,
        continuous_recording: false,
        enable_onvif: true,
        onvif_port: "auto",
      });
    });
  });

  it("triggers POST /api/v1/onvif/enable-all from Cameras toolbar and renders feedback", async () => {
    let enableAllBody: Record<string, unknown> | null = null;
    server.use(
      http.post("/api/v1/onvif/enable-all", async ({ request }) => {
        enableAllBody = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          {
            added: ["camera1", "camera3"],
            skipped: ["camera2"],
            failed: [],
            total_configured: 3,
            reloaded: true,
          },
          { status: 200 },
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

    const enableOnvifBtn = await screen.findByTestId("enable-onvif-all-button");
    fireEvent.click(enableOnvifBtn);

    await waitFor(() => {
      expect(enableAllBody).toEqual({ probe_ports: true });
    });
    expect(
      await screen.findByTestId("enable-onvif-feedback"),
    ).toHaveTextContent("Enabled ONVIF on 2 cameras (1 already configured)");
  });

  it("defaults to ONVIF mode, syncs Autocomplete devices & profiles, updates preview immediately, and submits ONVIF camera", async () => {
    const profilePayloads: Array<Record<string, unknown>> = [];
    const submittedPayloads: Array<Record<string, unknown>> = [];

    server.use(
      http.post("/api/v1/onvif/profiles", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        profilePayloads.push(body);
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
              profiles: [
                {
                  token: "Profile_Old",
                  name: "OldMain",
                  video_source_token: "VideoSource_1",
                  encoding: "H264",
                  width: 1920,
                  height: 1080,
                  fps: 25,
                  bitrate: 4096,
                  has_ptz: true,
                  rtsp_url: "rtsp://192.168.11.30:554/old/live",
                  rtsp_path: "/old/live",
                  rtsp_port: 554,
                },
              ],
              channels: [],
              recommended_main_profile: "Profile_Old",
              recommended_substream_profile: null,
              recommended_main_path: "/old/live",
              recommended_substream_path: "",
              recommended_rtsp_port: 554,
            },
            { status: 200 },
          );
        }

        return HttpResponse.json(
          {
            host: body.host,
            resolved_port: typeof body.port === "number" ? body.port : 8899,
            use_https: false,
            device_info: {
              manufacturer: "CP Plus",
              model: "CP-VNR-3216",
            },
            ptz_supported: true,
            profiles: [
              {
                token: "Profile_Main",
                name: "MainStream",
                video_source_token: "VideoSource_1",
                encoding: "H264",
                width: 1920,
                height: 1080,
                fps: 25,
                bitrate: 4096,
                has_ptz: true,
                rtsp_url:
                  "rtsp://192.168.11.75:554/cam/realmonitor?channel=1&subtype=0",
                rtsp_path: "/cam/realmonitor?channel=1&subtype=0",
                rtsp_port: 554,
              },
              {
                token: "Profile_Alt",
                name: "MainStream Ch2",
                video_source_token: "VideoSource_2",
                encoding: "H265",
                width: 2560,
                height: 1440,
                fps: 25,
                bitrate: 6144,
                has_ptz: true,
                rtsp_url:
                  "rtsp://192.168.11.75:8554/cam/realmonitor?channel=2&subtype=0",
                rtsp_path: "/cam/realmonitor?channel=2&subtype=0",
                rtsp_port: 8554,
              },
              {
                token: "Profile_Sub",
                name: "SubStream",
                video_source_token: "VideoSource_1",
                encoding: "H264",
                width: 640,
                height: 480,
                fps: 15,
                bitrate: 512,
                has_ptz: true,
                rtsp_url:
                  "rtsp://192.168.11.75:554/cam/realmonitor?channel=1&subtype=1",
                rtsp_path: "/cam/realmonitor?channel=1&subtype=1",
                rtsp_port: 554,
              },
            ],
            channels: [],
            recommended_main_profile: "Profile_Main",
            recommended_substream_profile: "Profile_Sub",
            recommended_main_path: "/cam/realmonitor?channel=1&subtype=0",
            recommended_substream_path: "/cam/realmonitor?channel=1&subtype=1",
            recommended_rtsp_port: 554,
          },
          { status: 200 },
        );
      }),
      http.post("/api/v1/cameras", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        submittedPayloads.push(body);
        return HttpResponse.json(
          {
            identifier: body.identifier,
            name: body.name,
            message: `Camera '${body.name}' added successfully`,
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

    fireEvent.click(await screen.findByRole("button", { name: /add camera/i }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(
      within(dialog).queryByLabelText(/enable live view \(go2rtc\)/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByText(/synced with recording & storage defaults/i),
    ).not.toBeInTheDocument();
    const advancedBtn = within(
      within(dialog).getByTestId("advanced-recording-ai-accordion"),
    ).getByRole("button", { name: /advanced recording & ai/i });
    expect(advancedBtn).toHaveAttribute("aria-expanded", "false");

    // Defaults to ONVIF mode and hides Manual RTSP fields; submit disabled until profiles fetched.
    expect(
      within(dialog).getByRole("button", { name: /^onvif$/i }),
    ).toHaveAttribute("aria-pressed", "true");
    expect(
      within(dialog).queryByLabelText(/^format$/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByLabelText(/^stream path/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByLabelText(/substream path/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: /^add camera$/i }),
    ).toBeDisabled();

    const onvifSwitch = screen.getByLabelText(
      /enable onvif \(ptz \/ imaging \/ device\)/i,
    ) as HTMLInputElement;
    expect(onvifSwitch.checked).toBe(true);

    // 1. Scan LAN (ONVIF), select Device A via searchable Autocomplete, and fetch profiles.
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
      (screen.getByLabelText(/camera name/i) as HTMLInputElement).value,
    ).toBe("Front Gate ONVIF");
    expect(
      (screen.getByLabelText(/camera id/i) as HTMLInputElement).value,
    ).toBe("front_gate_onvif");
    expect(
      (screen.getByLabelText(/host \/ ip address/i) as HTMLInputElement).value,
    ).toBe("192.168.11.30");
    expect(
      (screen.getByLabelText(/manual onvif port/i) as HTMLInputElement).value,
    ).toBe("8899");

    fireEvent.click(
      screen.getByRole("button", { name: /fetch onvif profiles/i }),
    );
    expect(
      await screen.findByText(/resolved onvif port: 8899/i),
    ).toBeInTheDocument();
    expect(
      screen.getByText(/stream url: rtsp:\/\/192\.168\.11\.30:554\/old\/live/i),
    ).toBeInTheDocument();

    // 2. Switch to Device B (Office NVR) and verify name, ID, host, port sync + stale profiles clear.
    fireEvent.mouseDown(
      screen.getByRole("combobox", { name: /discovered onvif devices/i }),
    );
    const listboxB = await screen.findByRole("listbox");
    fireEvent.click(
      within(listboxB).getByRole("option", { name: /office nvr/i }),
    );

    expect(
      (screen.getByLabelText(/camera name/i) as HTMLInputElement).value,
    ).toBe("Office NVR");
    expect(
      (screen.getByLabelText(/camera id/i) as HTMLInputElement).value,
    ).toBe("office_nvr");
    expect(
      (screen.getByLabelText(/host \/ ip address/i) as HTMLInputElement).value,
    ).toBe("192.168.11.75");
    expect(
      (screen.getByLabelText(/manual onvif port/i) as HTMLInputElement).value,
    ).toBe("80");
    expect(
      screen.queryByRole("combobox", { name: /onvif main profile/i }),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).getByRole("button", { name: /^add camera$/i }),
    ).toBeDisabled();

    // 3. Switch ONVIF Port to Auto and Fetch ONVIF Profiles.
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
      await screen.findByText(/resolved onvif port: 8899/i),
    ).toBeInTheDocument();
    expect(profilePayloads[1]).toMatchObject({
      host: "192.168.11.75",
      port: "auto",
    });

    // Searchable ONVIF Main & Substream Profile Autocomplete selectors + immediate preview.
    const mainProfileInput = screen.getByRole("combobox", {
      name: /onvif main profile/i,
    });
    expect(
      screen.getByRole("combobox", { name: /onvif substream profile/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /stream url: rtsp:\/\/192\.168\.11\.75:554\/cam\/realmonitor\?channel=1&subtype=0/i,
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        /substream url: rtsp:\/\/192\.168\.11\.75:554\/cam\/realmonitor\?channel=1&subtype=1/i,
      ),
    ).toBeInTheDocument();

    // Filter ONVIF Main Profile by resolution and switch to Profile_Alt (port 8554).
    fireEvent.focus(mainProfileInput);
    fireEvent.change(mainProfileInput, { target: { value: "2560" } });
    const profListbox = await screen.findByRole("listbox");
    expect(
      within(profListbox).getByText(/mainstream ch2/i),
    ).toBeInTheDocument();
    expect(
      within(profListbox).queryByText(/substream/i),
    ).not.toBeInTheDocument();
    fireEvent.click(
      within(profListbox).getByRole("option", { name: /mainstream ch2/i }),
    );

    expect(
      screen.getByText(
        /stream url: rtsp:\/\/192\.168\.11\.75:8554\/cam\/realmonitor\?channel=2&subtype=0/i,
      ),
    ).toBeInTheDocument();

    // Override manual ONVIF port to 8080 and submit.
    fireEvent.change(screen.getByLabelText(/manual onvif port/i), {
      target: { value: "8080" },
    });

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^add camera$/i }),
    );

    await waitFor(() => {
      expect(submittedPayloads.length).toBe(1);
    });
    expect(submittedPayloads[0]).toMatchObject({
      identifier: "office_nvr",
      name: "Office NVR",
      host: "192.168.11.75",
      port: 8554,
      path: "/cam/realmonitor?channel=2&subtype=0",
      substream_path: "/cam/realmonitor?channel=1&subtype=1",
      enable_onvif: true,
      onvif_port: 8080,
    });
  });

  it("allows disabling Enable ONVIF switch before submitting AddCameraDialog in Manual RTSP mode", async () => {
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

    fireEvent.click(await screen.findByRole("button", { name: /add camera/i }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();
    expect(
      within(dialog).queryByLabelText(/enable live view \(go2rtc\)/i),
    ).not.toBeInTheDocument();
    expect(
      within(dialog).queryByText(/synced with recording & storage defaults/i),
    ).not.toBeInTheDocument();
    const advancedBtn = within(
      within(dialog).getByTestId("advanced-recording-ai-accordion"),
    ).getByRole("button", { name: /advanced recording & ai/i });
    expect(advancedBtn).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^manual rtsp$/i }),
    );

    fireEvent.change(screen.getByLabelText(/camera name/i), {
      target: { value: "Side Gate" },
    });
    fireEvent.change(screen.getByLabelText(/host \/ ip address/i), {
      target: { value: "192.168.11.45" },
    });
    fireEvent.click(
      screen.getByLabelText(/enable onvif \(ptz \/ imaging \/ device\)/i),
    );

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^add camera$/i }),
    );

    await waitFor(() => {
      expect(submittedBody).toMatchObject({
        identifier: "side_gate",
        host: "192.168.11.45",
        enable_onvif: false,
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
    expect(
      screen.queryByRole("button", { name: /add nvr \/ dvr/i }),
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId("enable-onvif-all-button"),
    ).not.toBeInTheDocument();
  });

  it("defaults Everything Off when /api/v1/recording/settings returns 404 and submits user overrides when Advanced Recording & AI is expanded", async () => {
    const submittedPayloads: Array<Record<string, unknown>> = [];
    server.use(
      http.get("/api/v1/recording/settings", () =>
        HttpResponse.json({ error: "Not found" }, { status: 404 }),
      ),
      http.post("/api/v1/cameras", async ({ request }) => {
        const body = (await request.json()) as Record<string, unknown>;
        submittedPayloads.push(body);
        return HttpResponse.json(
          {
            identifier: body.identifier,
            name: body.name,
            message: `Camera '${body.name}' added successfully`,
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

    // 1. Even with 404 from /recording/settings, Everything starts Off by default.
    fireEvent.click(await screen.findByRole("button", { name: /add camera/i }));
    let dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).queryByLabelText(/enable live view \(go2rtc\)/i),
    ).not.toBeInTheDocument();
    const firstAccordion = within(dialog).getByTestId(
      "advanced-recording-ai-accordion",
    );
    expect(
      within(firstAccordion).getByRole("button", {
        name: /advanced recording & ai/i,
      }),
    ).toHaveAttribute("aria-expanded", "false");

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^manual rtsp$/i }),
    );
    fireEvent.change(within(dialog).getByLabelText(/camera name/i), {
      target: { value: "Cold Gate" },
    });
    fireEvent.change(within(dialog).getByLabelText(/host \/ ip address/i), {
      target: { value: "192.168.11.40" },
    });
    fireEvent.click(
      within(dialog).getByRole("button", { name: /^add camera$/i }),
    );

    await waitFor(() => {
      expect(submittedPayloads.length).toBe(1);
    });
    expect(submittedPayloads[0]).toMatchObject({
      identifier: "cold_gate",
      enable_go2rtc: true,
      motion_detector: "none",
      enable_yolo: false,
      trigger_motion_recording: false,
      continuous_recording: false,
    });
    await waitFor(() => {
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    });

    // 2. Reopen, expand Advanced Recording & AI, and enable explicit user overrides.
    fireEvent.click(await screen.findByRole("button", { name: /add camera/i }));
    dialog = await screen.findByRole("dialog");
    fireEvent.click(
      within(dialog).getByRole("button", { name: /^manual rtsp$/i }),
    );
    fireEvent.change(within(dialog).getByLabelText(/camera name/i), {
      target: { value: "Active Gate" },
    });
    fireEvent.change(within(dialog).getByLabelText(/host \/ ip address/i), {
      target: { value: "192.168.11.41" },
    });

    const accordion = within(dialog).getByTestId(
      "advanced-recording-ai-accordion",
    );
    const summaryBtn = within(accordion).getByRole("button", {
      name: /advanced recording & ai/i,
    });
    expect(summaryBtn).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(summaryBtn);
    expect(summaryBtn).toHaveAttribute("aria-expanded", "true");

    await waitFor(() => {
      expect(
        within(accordion).getByLabelText(/motion detector/i),
      ).toBeVisible();
    });
    fireEvent.mouseDown(within(accordion).getByLabelText(/motion detector/i));
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText(/background subtractor/i),
    );
    fireEvent.click(within(accordion).getByLabelText(/record on motion/i));
    fireEvent.click(
      within(accordion).getByLabelText(/enable ai detection \(yolo\)/i),
    );
    fireEvent.click(
      within(accordion).getByLabelText(/24\/7 continuous recording/i),
    );

    fireEvent.click(
      within(dialog).getByRole("button", { name: /^add camera$/i }),
    );

    await waitFor(() => {
      expect(submittedPayloads.length).toBe(2);
    });
    expect(submittedPayloads[1]).toMatchObject({
      identifier: "active_gate",
      enable_go2rtc: true,
      motion_detector: "background_subtractor",
      trigger_motion_recording: true,
      enable_yolo: true,
      continuous_recording: true,
    });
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
