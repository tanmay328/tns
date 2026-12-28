import { fireEvent, screen, waitFor } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { API_BASE_URL } from "tests/mocks/handlers";
import { server } from "tests/mocks/server";
import { renderWithContext } from "tests/utils/renderWithContext";
import { describe, expect, test } from "vitest";

import AppDrawer from "components/header/Drawer";
import AppHeader from "components/header/Header";
import type { SystemHealthResponse } from "lib/api/health";
import * as types from "lib/types";
import Health from "pages/settings/Health";

const adminUser: types.AuthUserResponse = {
  id: "1",
  name: "Admin User",
  username: "admin",
  role: "admin",
  assigned_cameras: null,
  preferences: null,
};

const readUser: types.AuthUserResponse = {
  id: "2",
  name: "Read User",
  username: "viewer",
  role: "read",
  assigned_cameras: null,
  preferences: null,
};

function buildHealthPayload(
  overrides: Partial<SystemHealthResponse> = {},
): SystemHealthResponse {
  return {
    status: "healthy",
    host: {
      cpu_percent: 42.5,
      cpu_count: 8,
      memory: {
        total_gb: 32.0,
        used_gb: 8.4,
        available_gb: 23.6,
        free_gb: 23.6,
        percent: 26.3,
      },
      uptime_seconds: 90060,
      process_uptime_seconds: 3720,
    },
    storage: {
      path: "C:\\TNS\\data",
      drive: "C:",
      total_gb: 500.0,
      used_gb: 120.0,
      free_gb: 380.0,
      percent: 24.0,
      status: "healthy",
    },
    services: {
      webserver: {
        name: "TNS Web Server",
        host: "127.0.0.1",
        port: 8888,
        status: "online",
        online: true,
        configured: true,
        latency_ms: 1.4,
      },
      go2rtc: {
        name: "go2rtc Streamer",
        host: "127.0.0.1",
        port: 1984,
        status: "online",
        online: true,
        configured: true,
        latency_ms: 2.1,
      },
      postgresql: {
        name: "PostgreSQL",
        host: "127.0.0.1",
        port: 5432,
        status: "online",
        online: true,
        configured: true,
        latency_ms: 0.9,
      },
    },
    cameras: [
      {
        identifier: "cam_live",
        name: "Front Gate",
        status: "online",
        active_producers: 1,
        consumers: 2,
        active_consumers: 2,
        source_type: "rtsp",
        codec: "H264",
        width: 1920,
        height: 1080,
        fps: 25,
      },
      {
        identifier: "cam_down",
        name: "Backyard",
        status: "degraded",
        active_producers: 0,
        consumers: 0,
        active_consumers: 0,
        source_type: "rtsp",
        codec: null,
        width: 1280,
        height: 720,
        fps: null,
        error: "Connection refused",
      },
    ],
    camera_summary: {
      total: 2,
      online: 1,
      offline: 0,
      degraded: 1,
    },
    timestamp: 1733200000,
    ...overrides,
  };
}

describe("Health Monitoring Dashboard, Settings, and Header Offline Counter", () => {
  test("renders CPU, RAM, Storage meters, native Service cards, and Camera health rows", async () => {
    let fetchCount = 0;
    server.use(
      http.get(`${API_BASE_URL}/system/health`, () => {
        fetchCount += 1;
        return HttpResponse.json(buildHealthPayload(), { status: 200 });
      }),
    );

    renderWithContext(<Health />, { user: adminUser });

    expect(
      await screen.findByRole("heading", { name: "System & Camera Health" }),
    ).toBeInTheDocument();
    expect(await screen.findByText("Healthy")).toBeInTheDocument();

    // Hardware vitals
    expect(screen.getByText("CPU Usage")).toBeInTheDocument();
    expect(screen.getByText(/42\.5 \/ 100\.0 %/)).toBeInTheDocument();
    expect(screen.getByText(/8 cores/)).toBeInTheDocument();

    expect(screen.getByText("RAM Usage")).toBeInTheDocument();
    expect(screen.getByText(/8\.4 \/ 32\.0 GB/)).toBeInTheDocument();

    expect(screen.getByText("Disk (C:)")).toBeInTheDocument();
    expect(screen.getByText(/120\.0 \/ 500\.0 GB/)).toBeInTheDocument();
    expect(screen.getByText("C:\\TNS\\data")).toBeInTheDocument();
    expect(screen.getByText("1d 1h 1m")).toBeInTheDocument();
    expect(screen.getByText("1h 2m")).toBeInTheDocument();

    // Native services (no Node Gateway / :9999)
    expect(screen.getByText("TNS Web Server")).toBeInTheDocument();
    expect(screen.getByText(":8888")).toBeInTheDocument();
    expect(screen.getByText("go2rtc Streamer")).toBeInTheDocument();
    expect(screen.getByText(":1984")).toBeInTheDocument();
    expect(screen.getByText("PostgreSQL")).toBeInTheDocument();
    expect(screen.getByText(":5432")).toBeInTheDocument();
    expect(screen.queryByText(/Node\.js Gateway/i)).toBeNull();
    expect(screen.queryByText(/:9999/)).toBeNull();

    // Camera rows
    expect(screen.getByText("Front Gate")).toBeInTheDocument();
    expect(screen.getByText("cam_live")).toBeInTheDocument();
    expect(screen.getByText("H264")).toBeInTheDocument();
    expect(screen.getByText("1920×1080")).toBeInTheDocument();
    expect(screen.getByText("25")).toBeInTheDocument();

    expect(screen.getByText("Backyard")).toBeInTheDocument();
    expect(screen.getByText("Connection refused")).toBeInTheDocument();
    expect(screen.getByText("1 Online")).toBeInTheDocument();
    expect(screen.getByText("1 Degraded")).toBeInTheDocument();

    // Toggle Live Refresh switch and trigger manual Refresh
    const liveSwitch = screen.getByLabelText(
      "Live Refresh",
    ) as HTMLInputElement;
    expect(liveSwitch.checked).toBe(true);
    fireEvent.click(liveSwitch);
    expect(liveSwitch.checked).toBe(false);

    const beforeRefresh = fetchCount;
    fireEvent.click(screen.getByRole("button", { name: "Refresh" }));
    await waitFor(() => {
      expect(fetchCount).toBeGreaterThan(beforeRefresh);
    });
  });

  test("renders Not Configured / Offline service chips and error retry state", async () => {
    let failFirst = true;
    server.use(
      http.get(`${API_BASE_URL}/system/health`, () => {
        if (failFirst) {
          failFirst = false;
          return HttpResponse.json(
            { error: "Temporary failure" },
            { status: 500 },
          );
        }
        return HttpResponse.json(
          buildHealthPayload({
            status: "degraded",
            services: {
              webserver: {
                name: "TNS Web Server",
                port: 8888,
                status: "online",
                online: true,
                configured: true,
                latency_ms: 1.0,
              },
              go2rtc: {
                name: "go2rtc Streamer",
                port: 1984,
                status: "not_configured",
                online: false,
                configured: false,
                latency_ms: null,
              },
              postgresql: {
                name: "PostgreSQL",
                host: "db.internal",
                port: 5439,
                status: "offline",
                online: false,
                configured: true,
                external: true,
                latency_ms: null,
              },
            },
            cameras: [],
            camera_summary: { total: 0, online: 0, offline: 0 },
          }),
          { status: 200 },
        );
      }),
    );

    renderWithContext(<Health />, { user: adminUser });

    expect(
      await screen.findByText("Failed to load health data"),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Not Configured")).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();
    expect(screen.getByText("db.internal:5439")).toBeInTheDocument();
    expect(screen.getByText("No cameras configured")).toBeInTheDocument();
  });

  test("Drawer lists System & Camera Health alongside Components", () => {
    renderWithContext(<AppDrawer drawerOpen setDrawerOpen={() => {}} />, {
      user: adminUser,
    });

    expect(
      screen.getByRole("link", { name: "System & Camera Health" }),
    ).toHaveAttribute("href", "/settings/health");
    expect(screen.getByRole("link", { name: "Components" })).toHaveAttribute(
      "href",
      "/components",
    );
  });

  test("Header renders numeric offline camera badge when cameras are offline and routes by role", async () => {
    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json(
          {
            cam1: {
              identifier: "cam1",
              name: "Cam 1",
              width: 1920,
              height: 1080,
              access_token: "t1",
              mainstream: { width: 1920, height: 1080 },
              still_image: {
                refresh_interval: 0,
                available: false,
                width: 1920,
                height: 1080,
              },
              failed: false,
              is_on: true,
              connected: true,
              live_stream_available: false,
              is_recording: false,
              is_manual_recording: false,
              timelapse: false,
              notifications_configured: false,
              notifications_paused: false,
              notifications_paused_until: null,
            },
            cam2: {
              identifier: "cam2",
              name: "Cam 2",
              width: 1920,
              height: 1080,
              access_token: "t2",
              mainstream: { width: 1920, height: 1080 },
              still_image: {
                refresh_interval: 0,
                available: false,
                width: 1920,
                height: 1080,
              },
              failed: false,
              is_on: true,
              connected: false,
              live_stream_available: false,
              is_recording: false,
              is_manual_recording: false,
              timelapse: false,
              notifications_configured: false,
              notifications_paused: false,
              notifications_paused_until: null,
            },
          } satisfies types.Cameras,
          { status: 200 },
        ),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json(
          {
            cam3: {
              identifier: "cam3",
              name: "Cam 3",
              width: 1920,
              height: 1080,
              mainstream: { width: 1920, height: 1080 },
              live_stream_available: false,
              error: "Stream timeout",
              retrying: true,
              failed: true,
            },
          } satisfies types.FailedCameras,
          { status: 200 },
        ),
      ),
    );

    const { unmount } = renderWithContext(<AppHeader />, { user: adminUser });
    const adminBadge = await screen.findByRole("link", {
      name: "1 of 3 cameras online",
    });
    expect(adminBadge).toHaveTextContent("1 / 3 Online");
    expect(adminBadge).toHaveAttribute("href", "/settings/health");
    expect(screen.getByText("LIVE")).toBeInTheDocument();
    expect(
      screen.getAllByLabelText("TNS Surveillance Logo").length,
    ).toBeGreaterThan(0);
    unmount();

    renderWithContext(<AppHeader />, { user: readUser });
    const readBadge = await screen.findByRole("link", {
      name: "1 of 3 cameras online",
    });
    expect(readBadge).toHaveAttribute("href", "/");
  });

  test("Header shows green status badge when cameras are online and yellow when none are online", async () => {
    const { unmount } = renderWithContext(<AppHeader />, { user: adminUser });
    expect(await screen.findByText("LIVE")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.queryByText(/Offline/i)).toBeNull();
    });
    unmount();

    server.use(
      http.get(`${API_BASE_URL}/cameras`, () =>
        HttpResponse.json({}, { status: 200 }),
      ),
      http.get(`${API_BASE_URL}/cameras/failed`, () =>
        HttpResponse.json(
          {
            cam1: {
              identifier: "cam1",
              name: "Cam 1",
              width: 1920,
              height: 1080,
              mainstream: { width: 1920, height: 1080 },
              live_stream_available: false,
              error: "Stream timeout",
              retrying: true,
              failed: true,
            },
          } satisfies types.FailedCameras,
          { status: 200 },
        ),
      ),
    );

    renderWithContext(<AppHeader />, { user: adminUser });
    const yellowBadge = await screen.findByRole("link", {
      name: "0 of 1 cameras online",
    });
    expect(yellowBadge).toHaveTextContent("0 / 1 Online");
  });

  test("renders Video Decode, AI Runtime, Active Frame Decoders chips and camera decode/motion badges", async () => {
    server.use(
      http.get(`${API_BASE_URL}/system/health`, () =>
        HttpResponse.json(
          buildHealthPayload({
            hardware: {
              hwaccel_backend: "d3d11va",
              ai_accelerator: "cuda",
              cuda_available: true,
              openvino_available: false,
              active_frame_readers: 1,
            },
            cameras: [
              {
                identifier: "cam_live",
                name: "Front Gate",
                status: "online",
                active_producers: 1,
                consumers: 2,
                active_consumers: 2,
                source_type: "rtsp",
                decode_mode: "hw:d3d11va",
                motion_backend: "onvif",
                records_camera_times: true,
                codec: "H264",
                width: 1920,
                height: 1080,
                fps: 25,
              },
              {
                identifier: "cam_down",
                name: "Backyard",
                status: "online",
                active_producers: 0,
                consumers: 0,
                active_consumers: 0,
                source_type: "rtsp",
                decode_mode: "idle",
                motion_backend: "mog2_fallback",
                codec: "H264",
                width: 1280,
                height: 720,
                fps: 15,
              },
            ],
            camera_summary: {
              total: 2,
              online: 2,
              offline: 0,
              degraded: 0,
            },
          }),
          { status: 200 },
        ),
      ),
    );

    renderWithContext(<Health />, { user: adminUser });

    const hwChips = await screen.findByTestId("hardware-telemetry-chips");
    expect(hwChips).toHaveTextContent("Video Decode: HW: D3D11VA");
    expect(hwChips).toHaveTextContent("AI Runtime: CUDA GPU");
    expect(hwChips).toHaveTextContent("Active Frame Decoders: 1 / 2");

    expect(screen.getByText("HW: D3D11VA")).toBeInTheDocument();
    expect(
      screen.getByText(/^Motion: .*motion detection/i),
    ).toBeInTheDocument();
    expect(screen.getAllByText("Times: camera")).toHaveLength(1);
    expect(screen.getByText("Idle")).toBeInTheDocument();
    expect(
      screen.getByText(/^Motion: This PC, because the .* sends no events$/),
    ).toBeInTheDocument();
  });

  test("renders Video Decode CPU Fallback, Bounded CPU AI Runtime, and Recording Only badges, and names the camera that falls back", async () => {
    server.use(
      http.get(`${API_BASE_URL}/system/health`, () =>
        HttpResponse.json(
          buildHealthPayload({
            hardware: {
              hwaccel_backend: "cpu",
              ai_accelerator: "cpu",
              cuda_available: false,
              openvino_available: false,
              active_frame_readers: 1,
            },
            cameras: [
              {
                identifier: "cam_fb",
                name: "Side Door",
                status: "online",
                active_producers: 1,
                consumers: 1,
                active_consumers: 1,
                source_type: "rtsp",
                decode_mode: "cpu_fallback",
                decode_fault: "The decoder did not start",
                motion_backend: "mog2",
                codec: "H264",
                width: 1920,
                height: 1080,
                fps: 25,
              },
              {
                identifier: "cam_rec",
                name: "Warehouse",
                status: "online",
                active_producers: 1,
                consumers: 0,
                active_consumers: 0,
                source_type: "rtsp",
                decode_mode: "recording_only",
                motion_backend: "onvif",
                codec: "H264",
                width: 1920,
                height: 1080,
                fps: 25,
              },
            ],
            camera_summary: {
              total: 2,
              online: 2,
              offline: 0,
              degraded: 0,
            },
          }),
          { status: 200 },
        ),
      ),
    );

    renderWithContext(<Health />, { user: adminUser });

    const hwChips = await screen.findByTestId("hardware-telemetry-chips");
    expect(hwChips).toHaveTextContent("Video Decode: CPU");
    expect(
      screen.getByText(
        /1 camera \(Side Door\): decoded by the processor\. The decoder did not start\./,
      ),
    ).toBeInTheDocument();
    expect(hwChips).toHaveTextContent("AI Runtime: CPU (Bounded)");
    expect(hwChips).toHaveTextContent("Active Frame Decoders: 1 / 2");

    expect(screen.getByText("CPU Fallback")).toBeInTheDocument();
    expect(screen.getByText("Motion: This PC")).toBeInTheDocument();
    expect(screen.getByText("Recording Only")).toBeInTheDocument();
    expect(
      screen.getByText(/^Motion: .*motion detection/i),
    ).toBeInTheDocument();
  });

  test("shows saved frames, received data and the reason for lost video", async () => {
    const payload = buildHealthPayload();
    const [camera] = payload.cameras;
    server.use(
      http.get(`${API_BASE_URL}/system/health`, () =>
        HttpResponse.json({
          ...payload,
          cameras: [
            {
              ...camera,
              recording_quality: "poor",
              saved_fps: 7.5,
              expected_fps: 25,
              receive_mbps: 0.6,
            },
            {
              ...camera,
              identifier: "switched",
              recording_quality: "ok",
              saved_fps: 10,
              expected_fps: 10,
              records_sub_stream: true,
            },
          ],
          recording_quality: {
            judged: 1,
            poor: [camera.identifier],
            cause: "camera_or_network",
            hosts: ["192.0.2.10"],
          },
        }),
      ),
    );
    renderWithContext(<Health />, { user: adminUser });
    expect(await screen.findByText("7.5 of 25 fps")).toBeInTheDocument();
    expect(screen.getByText("0.6 Mbps")).toBeInTheDocument();
    expect(screen.getByText("10 of 10 fps (sub stream)")).toBeInTheDocument();
    expect(screen.getByTestId("video-loss-alert")).toHaveTextContent(
      "192.0.2.10",
    );
    expect(
      screen.getByRole("link", { name: "Slow network setting" }),
    ).toHaveAttribute("href", "/settings/recording");
  });
});
