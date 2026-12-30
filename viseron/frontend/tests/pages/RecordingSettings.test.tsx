import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL, createHandlers } from "tests/mocks/handlers";
import { nodeSnapshotLoader } from "tests/mocks/nodeSnapshotLoader";
import { nodeVideoLoader } from "tests/mocks/nodeVideoLoader";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";

import queryClient, { viseronAPI } from "lib/api/client";
import * as types from "lib/types";
import type { Connection } from "lib/websockets";
import RecordingSettings from "pages/settings/RecordingSettings";

const adminUser: types.AuthUserResponse = {
  id: "admin-1",
  name: "Super Admin",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

describe("RecordingSettings page", () => {
  beforeEach(() => {
    queryClient.clear();
    server.use(...createHandlers(nodeSnapshotLoader, nodeVideoLoader));
  });

  afterEach(() => {
    queryClient.clear();
    vi.restoreAllMocks();
  });

  test("switches Recording Mode preset cards (24/7 Continuous + AI and Motion Only) and saves via PUT /api/v1/recording/settings", async () => {
    const putSpy = vi.spyOn(viseronAPI, "put");

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("view-first-idle-tip")).toHaveTextContent(
      /View-First Idle/i,
    );

    const continuousSwitch = screen.getByLabelText(
      "24/7 Continuous Recording",
    ) as HTMLInputElement;
    const motionTriggerSwitch = screen.getByLabelText(
      "Trigger Event Recording on Motion",
    ) as HTMLInputElement;
    const yoloSwitch = screen.getByLabelText(
      /^AI (On|Off)$/,
    ) as HTMLInputElement;

    // Initial state from MSW mock is "Motion Only"
    expect(continuousSwitch.checked).toBe(false);
    expect(motionTriggerSwitch.checked).toBe(true);
    expect(yoloSwitch.checked).toBe(false);

    // Switch to "24/7 Continuous + AI" preset card
    fireEvent.click(
      screen.getByRole("button", { name: /24\/7 Continuous \+ AI/i }),
    );

    expect(continuousSwitch.checked).toBe(true);
    expect(motionTriggerSwitch.checked).toBe(false);
    expect(yoloSwitch.checked).toBe(true);
    expect(
      screen.getByText("Active Mode: 24/7 Continuous + AI"),
    ).toBeInTheDocument();

    // Switch back to "Motion Only" preset card
    fireEvent.click(screen.getByRole("button", { name: /Motion Only/i }));

    expect(continuousSwitch.checked).toBe(false);
    expect(motionTriggerSwitch.checked).toBe(true);
    expect(yoloSwitch.checked).toBe(false);

    // Select "24/7 Continuous + AI" again, opt into applying to all cameras, and save
    fireEvent.click(
      screen.getByRole("button", { name: /24\/7 Continuous \+ AI/i }),
    );
    const applyAllCheckbox = screen.getByLabelText(
      /Apply mode & triggers to all existing cameras/i,
    ) as HTMLInputElement;
    expect(applyAllCheckbox.checked).toBe(false);
    fireEvent.click(applyAllCheckbox);
    expect(applyAllCheckbox.checked).toBe(true);
    fireEvent.click(
      screen.getByRole("button", { name: "Save Recording Settings" }),
    );

    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith(
        "/recording/settings",
        expect.objectContaining({
          mode: "continuous_ai",
          apply_to_all_cameras: true,
          recorder: expect.objectContaining({ continuous_recording: true }),
          motion_detector: expect.objectContaining({
            engine: "none",
            trigger_event_recording: false,
          }),
          yolo: expect.objectContaining({
            enabled: true,
            scan_on_motion_only: false,
          }),
        }),
      );
    });

    // Enabling 24/7 continuous automatically enables the continuous storage tier -> restart required
    expect(await screen.findByText("Restart Required")).toBeInTheDocument();
  });

  test("deactivates motion_detector.engine and yolo.scan_on_motion_only when switching to non-motion presets and reactivates on Motion Only", async () => {
    const putSpy = vi.spyOn(viseronAPI, "put");

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();

    // 1. Switch from Motion Only -> Off (Live View Only)
    fireEvent.click(
      screen.getByRole("button", { name: /Off \(Live View Only\)/i }),
    );
    expect(
      screen.getByText("Active Mode: Off (Live View Only)"),
    ).toBeInTheDocument();
    const scanMotionSwitch = screen.getByLabelText(
      /Scan on Motion Only/i,
    ) as HTMLInputElement;
    expect(scanMotionSwitch.checked).toBe(false);

    // 2. Switch to 24/7 Continuous Only
    fireEvent.click(
      screen.getByRole("button", { name: /24\/7 Continuous Only/i }),
    );
    expect(scanMotionSwitch.checked).toBe(false);

    // 3. Switch to AI Object Detection and save -> verify engine="none" and scan_on_motion_only=false
    fireEvent.click(
      screen.getByRole("button", { name: /^AI Object Detection/i }),
    );
    expect(scanMotionSwitch.checked).toBe(false);

    fireEvent.click(
      screen.getByRole("button", { name: "Save Recording Settings" }),
    );
    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith(
        "/recording/settings",
        expect.objectContaining({
          mode: "ai_yolo",
          motion_detector: expect.objectContaining({
            engine: "none",
            trigger_event_recording: false,
          }),
          yolo: expect.objectContaining({
            enabled: true,
            scan_on_motion_only: false,
          }),
        }),
      );
    });

    // 4. Switching back to Motion Only reactivates onvif by default
    fireEvent.click(screen.getByRole("button", { name: /Motion Only/i }));
    expect(screen.getByText("Active Mode: Motion Only")).toBeInTheDocument();
    expect(screen.getByLabelText("Motion detected by")).toHaveTextContent(
      /Motion detection of the camera or NVR/,
    );

    // 5. Switching to Motion + AI Hybrid defaults scan_on_motion_only=true
    fireEvent.click(
      screen.getByRole("button", { name: /Motion \+ AI Hybrid/i }),
    );
    expect(
      screen.getByText("Active Mode: Motion + AI Hybrid"),
    ).toBeInTheDocument();
    expect(scanMotionSwitch.checked).toBe(true);
  });

  test("browses D:\\ in DirectoryPickerDialog, creates a folder, saves storage settings, and shows Restart Required + Restart TNS Now", async () => {
    const postSpy = vi.spyOn(viseronAPI, "post");
    const putSpy = vi.spyOn(viseronAPI, "put");
    const sendMessagePromise = vi.fn().mockResolvedValue(undefined);
    const mockConnection = { sendMessagePromise } as unknown as Connection;

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
      connection: mockConnection,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("view-first-idle-tip")).toHaveTextContent(
      /View-First Idle/i,
    );

    // Switch to Storage Directory & Retention tab
    fireEvent.click(
      screen.getByRole("tab", { name: /Storage Directory & Retention/i }),
    );

    expect(
      await screen.findByDisplayValue("D:\\TNS-Recordings"),
    ).toBeInTheDocument();

    // Open DirectoryPickerDialog
    fireEvent.click(
      screen.getByRole("button", { name: /Browse Server Folders/i }),
    );

    const dialog = await screen.findByRole("dialog");
    expect(
      within(dialog).getByText("Select Storage Folder"),
    ).toBeInTheDocument();

    // Navigate to root drives and click D:\
    fireEvent.click(
      within(dialog).getAllByRole("button", { name: "This PC / Drives" })[0],
    );
    const driveDButton = await within(dialog).findByRole("button", {
      name: /750\.0 GB free of 1000\.0 GB/i,
    });
    expect(driveDButton).toHaveTextContent("D:\\");
    fireEvent.click(driveDButton);

    expect(
      await within(dialog).findByText("TNS-Recordings"),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("Archives")).toBeInTheDocument();

    // Create a new subfolder inside D:\
    fireEvent.change(within(dialog).getByLabelText("New Folder"), {
      target: { value: "CCTV-2026" },
    });
    fireEvent.click(within(dialog).getByRole("button", { name: "Create" }));

    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith("/recording/directories/create", {
        parent_path: "D:\\",
        folder_name: "CCTV-2026",
      });
    });

    expect(
      await within(dialog).findByText("Selected: D:\\CCTV-2026"),
    ).toBeInTheDocument();

    const selectFolderButton = within(dialog).getByRole("button", {
      name: "Select This Folder",
    });
    await waitFor(() => {
      expect(selectFolderButton).toBeEnabled();
    });

    // Select the newly created folder
    fireEvent.click(selectFolderButton);

    await waitFor(() => {
      expect(screen.queryByRole("dialog")).toBeNull();
    });

    expect(screen.getByLabelText("Active Recording Directory")).toHaveValue(
      "D:\\CCTV-2026",
    );
    // Removed snapshots toggle, snapshots input, and storage subfolders preview
    expect(
      screen.queryByText(
        /Also store AI\/motion snapshots & thumbnails in this folder/i,
      ),
    ).toBeNull();
    expect(screen.queryByText("Storage Subfolders Preview")).toBeNull();
    expect(screen.queryByText("D:\\CCTV-2026\\recorder\\segments")).toBeNull();

    // There is nothing to choose, the page says where smaller files come from
    expect(screen.queryByLabelText("Recording Format")).toBeNull();
    expect(
      screen.getByText(/TNS saves the video as the camera sends it/),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("link", { name: "Stream Encoder" }),
    ).toHaveAttribute("href", "/settings/stream-encoder");

    // Adjust Event Recordings Retention (second Max Age (Days) input)
    const maxAgeDaysInputs = screen.getAllByLabelText("Max Age (Days)");
    fireEvent.change(maxAgeDaysInputs[1], { target: { value: "14" } });

    // Save Storage & Retention
    fireEvent.click(
      screen.getByRole("button", { name: "Save Storage & Retention" }),
    );

    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith(
        "/recording/settings",
        expect.objectContaining({
          storage: expect.objectContaining({
            recorder_path: "D:\\CCTV-2026",
            snapshots_path: "D:\\CCTV-2026",
            sync_snapshots_path: true,
            snapshots_same_as_recorder: true,
            events: expect.objectContaining({ max_age_days: 14 }),
          }),
        }),
      );
    });

    // Verify Restart Required banner and Restart TNS Now action
    expect(await screen.findByText("Restart Required")).toBeInTheDocument();
    const restartButton = screen.getByRole("button", {
      name: "Restart TNS Now",
    });
    expect(restartButton).toBeEnabled();

    fireEvent.click(restartButton);

    await waitFor(() => {
      expect(sendMessagePromise).toHaveBeenCalledWith({
        type: "restart_tns",
      });
    });
  });

  test("supports native OS Browse button on RecordingSettings and inside DirectoryPickerDialog, including headless unsupported alert", async () => {
    server.use(
      http.post(`${API_BASE_URL}/recording/directories/browse-native`, () =>
        HttpResponse.json(
          {
            supported: true,
            cancelled: false,
            path: "D:\\Archives",
            writable: true,
            disk: { total_gb: 1000, used_gb: 200, free_gb: 800, percent: 20 },
          },
          { status: 200 },
        ),
      ),
    );

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("view-first-idle-tip")).toHaveTextContent(
      /View-First Idle/i,
    );

    // Switch to Storage Directory & Retention tab
    fireEvent.click(
      screen.getByRole("tab", { name: /Storage Directory & Retention/i }),
    );

    expect(
      await screen.findByDisplayValue("D:\\TNS-Recordings"),
    ).toBeInTheDocument();

    // Click direct native OS Browse button
    fireEvent.click(screen.getByTestId("recording-browse-native-button"));

    await waitFor(() => {
      expect(screen.getByLabelText("Active Recording Directory")).toHaveValue(
        "D:\\Archives",
      );
    });

    // Simulate headless server returning supported: false inside DirectoryPickerDialog
    server.use(
      http.post(`${API_BASE_URL}/recording/directories/browse-native`, () =>
        HttpResponse.json(
          {
            supported: false,
            cancelled: false,
            path: null,
            error: "No graphical display available on this headless host",
          },
          { status: 200 },
        ),
      ),
    );

    fireEvent.click(
      screen.getByRole("button", { name: /Browse Server Folders/i }),
    );
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByTestId("dialog-browse-native-button"));

    expect(
      await within(dialog).findByTestId("dialog-native-browse-error"),
    ).toHaveTextContent(
      /No graphical display available on this headless host/i,
    );
  });

  test("saves and resets a Per-Camera Override via PUT /api/v1/recording/cameras/camera1", async () => {
    const putSpy = vi.spyOn(viseronAPI, "put");

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("view-first-idle-tip")).toHaveTextContent(
      /View-First Idle/i,
    );

    // Switch to Per-Camera Overrides tab
    fireEvent.click(screen.getByRole("tab", { name: /Per-Camera Overrides/i }));

    expect(await screen.findByText("(camera1)")).toBeInTheDocument();
    expect(screen.getByText("Zero-restart hot reload")).toBeInTheDocument();

    // Pick "AI Object Detection" from the camera's mode preset select
    fireEvent.mouseDown(screen.getByLabelText("Recording Mode Preset"));
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText("AI Object Detection"),
    );
    fireEvent.click(
      screen.getByRole("button", { name: "Save Camera Override" }),
    );

    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith(
        "/recording/cameras/camera1",
        expect.objectContaining({
          mode: "ai_yolo",
          continuous_recording: false,
          motion_detector: expect.objectContaining({
            trigger_event_recording: false,
          }),
          yolo: expect.objectContaining({ enabled: true }),
        }),
      );
    });

    await waitFor(() => {
      expect(screen.getByLabelText("Select Camera")).toHaveTextContent(
        "Camera 1 (AI Object Detection)",
      );
    });

    // Reset camera back to global defaults
    fireEvent.click(
      screen.getByRole("button", { name: "Reset to Global Defaults" }),
    );

    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith("/recording/cameras/camera1", {
        reset_to_defaults: true,
      });
    });

    await waitFor(() => {
      expect(screen.getByLabelText("Select Camera")).toHaveTextContent(
        "Camera 1 (Motion Only)",
      );
    });
  });

  test("saves Playback Window settings via PUT /api/v1/recording/playback", async () => {
    const putSpy = vi.spyOn(viseronAPI, "put");

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();
    expect(screen.getByTestId("view-first-idle-tip")).toHaveTextContent(
      /View-First Idle/i,
    );

    // Switch to Playback Window Settings tab
    fireEvent.click(
      screen.getByRole("tab", { name: /Playback Window Settings/i }),
    );

    // Select Default Events Window Tab -> timeline
    fireEvent.mouseDown(screen.getByLabelText("Default Events Window Tab"));
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText("24h Timeline"),
    );

    // Select Default Playback Speed -> 2x
    fireEvent.mouseDown(screen.getByLabelText("Default Playback Speed"));
    fireEvent.click(within(screen.getByRole("listbox")).getByText("2x"));

    fireEvent.click(screen.getByLabelText("Adjust for Lookback by Default"));
    fireEvent.click(screen.getByLabelText("Group Nearby Cameras by Default"));

    fireEvent.click(
      screen.getByRole("button", { name: "Save Playback Settings" }),
    );

    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith("/recording/playback", {
        default_tab: "timeline",
        default_playback_speed: 2,
        lookback_adjust: false,
        group_cameras: true,
        show_mode_banner: true,
      });
    });
  });

  test("shows CPU-only >4-camera nonstop-AI capacity guardrail and resolves on Motion + AI Hybrid", async () => {
    const baseResponse = await (
      await fetch(`${API_BASE_URL}/recording/settings`)
    ).json();
    const fiveCameras: Record<string, unknown> = {};
    for (let i = 1; i <= 5; i += 1) {
      fiveCameras[`cam_${i}`] = {
        ...baseResponse.cameras.camera1,
        identifier: `cam_${i}`,
        name: `Camera ${i}`,
      };
    }

    server.use(
      http.get(`${API_BASE_URL}/recording/settings`, () =>
        HttpResponse.json(
          {
            ...baseResponse,
            cameras: fiveCameras,
          },
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/system/health`, () =>
        HttpResponse.json(
          {
            status: "healthy",
            host: {
              cpu_percent: 25,
              cpu_count: 8,
              memory: {
                total_gb: 16,
                used_gb: 6,
                free_gb: 10,
                percent: 37.5,
              },
              uptime_seconds: 1200,
            },
            storage: {
              path: "D:\\TNS-Recordings",
              drive: "D:",
              total_gb: 1000,
              used_gb: 250,
              free_gb: 750,
              percent: 25,
              status: "healthy",
            },
            services: {},
            hardware: {
              hwaccel_backend: "d3d11va",
              global_hwaccel_fallback: false,
              ai_accelerator: "cpu",
              cuda_available: false,
              openvino_available: false,
              active_frame_readers: 0,
            },
            cameras: [],
            camera_summary: { total: 5, online: 5, offline: 0 },
            timestamp: 1733200000,
          },
          { status: 200 },
        ),
      ),
    );

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();

    // Selecting nonstop AI on >4 cameras without CUDA shows the warning
    fireEvent.click(
      screen.getByRole("button", { name: /^AI Object Detection/i }),
    );
    const guardrail = await screen.findByTestId("cpu-yolo-capacity-guardrail");
    expect(guardrail).toHaveTextContent(/5 Cameras/i);
    expect(guardrail).toHaveTextContent(/Motion \+ AI Hybrid/i);

    // Switching to Motion + AI Hybrid clears the warning and keeps scan_on_motion_only=true
    fireEvent.click(
      within(guardrail).getByRole("button", {
        name: /Use Motion \+ AI Hybrid/i,
      }),
    );
    await waitFor(() => {
      expect(screen.queryByTestId("cpu-yolo-capacity-guardrail")).toBeNull();
    });
    expect(
      (screen.getByLabelText(/Scan on Motion Only/i) as HTMLInputElement)
        .checked,
    ).toBe(true);

    // Selecting the cameras' own events and saving Motion + AI Hybrid submits engine="onvif" & scan_on_motion_only=true
    const putSpy = vi.spyOn(viseronAPI, "put");
    fireEvent.mouseDown(screen.getByLabelText("Motion detected by"));
    fireEvent.click(
      within(screen.getByRole("listbox")).getByText(
        "Only the camera or NVR, never this PC",
      ),
    );
    expect(screen.queryByLabelText(/Method on this PC/)).toBeNull();
    fireEvent.click(
      screen.getByRole("button", { name: "Save Recording Settings" }),
    );
    await waitFor(() => {
      expect(putSpy).toHaveBeenCalledWith(
        "/recording/settings",
        expect.objectContaining({
          mode: "motion_ai_hybrid",
          motion_detector: expect.objectContaining({
            engine: "onvif",
            fallback_to_mog2: false,
          }),
          yolo: expect.objectContaining({
            enabled: true,
            scan_on_motion_only: true,
          }),
        }),
      );
    });
  });

  test("does not show CPU capacity guardrail when cuda_available is true even with >4 cameras", async () => {
    const baseResponse = await (
      await fetch(`${API_BASE_URL}/recording/settings`)
    ).json();
    const fiveCameras: Record<string, unknown> = {};
    for (let i = 1; i <= 5; i += 1) {
      fiveCameras[`cam_${i}`] = {
        ...baseResponse.cameras.camera1,
        identifier: `cam_${i}`,
        name: `Camera ${i}`,
      };
    }

    server.use(
      http.get(`${API_BASE_URL}/recording/settings`, () =>
        HttpResponse.json(
          {
            ...baseResponse,
            cameras: fiveCameras,
          },
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/system/health`, () =>
        HttpResponse.json(
          {
            status: "healthy",
            host: {
              cpu_percent: 18,
              cpu_count: 16,
              memory: {
                total_gb: 32,
                used_gb: 10,
                free_gb: 22,
                percent: 31.2,
              },
              uptime_seconds: 1200,
            },
            storage: {
              path: "D:\\TNS-Recordings",
              drive: "D:",
              total_gb: 1000,
              used_gb: 250,
              free_gb: 750,
              percent: 25,
              status: "healthy",
            },
            services: {},
            hardware: {
              hwaccel_backend: "cuda",
              global_hwaccel_fallback: false,
              ai_accelerator: "cuda",
              cuda_available: true,
              openvino_available: false,
              active_frame_readers: 0,
            },
            cameras: [],
            camera_summary: { total: 5, online: 5, offline: 0 },
            timestamp: 1733200000,
          },
          { status: 200 },
        ),
      ),
    );

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();

    fireEvent.click(
      screen.getByRole("button", { name: /^AI Object Detection/i }),
    );
    expect(
      screen.getByText("Active Mode: AI Object Detection"),
    ).toBeInTheDocument();
    expect(screen.queryByTestId("cpu-yolo-capacity-guardrail")).toBeNull();
  });

  test("loads the AI model at once and says so when the AI is switched on", async () => {
    const postSpy = vi.spyOn(viseronAPI, "post");

    renderWithContext(<RecordingSettings />, {
      user: adminUser,
      queryClient,
    });

    expect(
      await screen.findByRole("heading", { name: /Recording & Storage/i }),
    ).toBeInTheDocument();

    const yoloSwitch = screen.getByLabelText(
      /^AI (On|Off)$/,
    ) as HTMLInputElement;
    expect(yoloSwitch.checked).toBe(false);

    fireEvent.click(yoloSwitch);

    expect(yoloSwitch.checked).toBe(true);
    await waitFor(() => {
      expect(postSpy).toHaveBeenCalledWith(
        "/recording/yolo/warmup",
        expect.objectContaining({
          model_path: "dfine_nano",
        }),
      );
    });

    expect(screen.queryByTestId("yolo-warmup-status-chip")).toBeNull();
    expect(
      await screen.findByText(/Loading the AI model/i),
    ).toBeInTheDocument();
  });

  test("leads from a camera to the AI model, which can be changed while the general AI is off", async () => {
    const scrolled = vi.fn();
    Element.prototype.scrollIntoView = scrolled;
    const putSpy = vi.spyOn(viseronAPI, "put");
    let inUse = "dfine_nano";
    const model = (id: string, title: string) => ({
      id,
      title,
      summary: "",
      accuracy: "Good",
      speed: "Fast",
      installed: true,
      locked: false,
      suggested: false,
      ms: 20,
      cameras_counting: 4,
      cameras_smooth: 2,
    });
    server.use(
      http.get(`${API_BASE_URL}/recording/ai/models`, () =>
        HttpResponse.json({
          models: [
            model("dfine_nano", "D-FINE nano"),
            model("dfine_small", "D-FINE small"),
          ],
          chip: "Test chip",
          chip_untested: false,
          measured: true,
          measuring: false,
          in_use: inUse,
        }),
      ),
    );
    renderWithContext(<RecordingSettings />, { user: adminUser, queryClient });

    fireEvent.click(
      await screen.findByRole("tab", { name: /Per-Camera Overrides/i }),
    );
    expect(await screen.findByText("D-FINE nano")).toBeInTheDocument();
    expect(
      screen.queryByRole("combobox", { name: "AI Model" }),
    ).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Change AI model" }));

    const list = await screen.findByRole("combobox", { name: "AI Model" });
    await waitFor(() => expect(list).toHaveFocus());
    expect(scrolled).toHaveBeenCalled();
    expect(screen.getByLabelText("AI Off")).not.toBeChecked();

    fireEvent.mouseDown(list);
    fireEvent.click(await screen.findByRole("option", { name: /small/ }));
    inUse = "dfine_small";
    fireEvent.click(
      screen.getByRole("button", { name: "Save Recording Settings" }),
    );
    await waitFor(() =>
      expect(putSpy).toHaveBeenCalledWith(
        "/recording/settings",
        expect.objectContaining({
          apply_to_all_cameras: false,
          yolo: expect.objectContaining({
            enabled: false,
            model_path: "dfine_small",
          }),
        }),
      ),
    );

    fireEvent.click(screen.getByRole("tab", { name: /Per-Camera Overrides/i }));
    expect(await screen.findByText("D-FINE small")).toBeInTheDocument();
  });
});
