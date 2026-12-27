import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import { AddDirectCamerasDialog } from "components/camera/AddDirectCamerasDialog";
import queryClient from "lib/api/client";
import Cameras from "pages/Cameras";

import { server } from "../mocks/server";
import { openAddDialog } from "../utils/openAddDialog";
import { renderWithContext } from "../utils/renderWithContext";

const ADMIN = {
  id: "admin-1",
  name: "Super Admin",
  username: "admin",
  role: "admin" as const,
  assigned_cameras: null,
  preferences: null,
};

function discovered(host: string, name: string, extra = {}) {
  return {
    host,
    port: 80,
    use_https: false,
    hostname: null,
    name,
    hardware: null,
    xaddrs: [],
    scopes: [],
    types: [],
    onvif_uuid: `uuid-${host}`,
    ...extra,
  };
}

function profile(token: string, path: string, width: number, height: number) {
  return {
    token,
    name: token,
    video_source_token: "vs",
    encoding: "H264",
    width,
    height,
    fps: 25,
    bitrate: 2048,
    has_ptz: false,
    rtsp_url: "",
    rtsp_path: path,
    rtsp_port: 554,
  };
}

function profilesResponse(host: string, channelCount = 1) {
  return {
    host,
    resolved_port: 80,
    use_https: false,
    device_info: { manufacturer: "Maker", model: "M1", serial_number: host },
    mac: "aa:bb:cc:00:11:22",
    channel_count: channelCount,
    is_recorder: channelCount > 1,
    ptz_supported: false,
    profiles: [
      profile("main", "/main", 1920, 1080),
      profile("sub", "/sub", 640, 360),
    ],
    channels: [],
    recommended_main_path: "/main",
    recommended_substream_path: "/sub",
    recommended_rtsp_port: 554,
  };
}

beforeAll(() => {
  Object.defineProperty(globalThis, "IntersectionObserver", {
    writable: true,
    value: function IntersectionObserverMock() {
      return {
        observe: () => {},
        unobserve: () => {},
        disconnect: () => {},
      };
    },
  });
});

beforeEach(() => {
  queryClient.clear();
  server.use(
    http.get("/api/v1/cameras", () => HttpResponse.json({})),
    http.get("/api/v1/cameras/failed", () => HttpResponse.json({})),
    http.get("/api/v1/cameras/devices", () =>
      HttpResponse.json({
        devices: [
          {
            id: "camera:198.51.100.9",
            role: "standalone",
            host: "198.51.100.9",
            name: "Old camera",
            status: "online",
            channels: [],
            counts: { total: 1, online: 1, idle: 0, offline: 0, failed: 0 },
          },
        ],
      }),
    ),
    http.post("/api/v1/direct/preview", () =>
      HttpResponse.json({ image: null }),
    ),
  );
});

async function openDirect() {
  renderWithContext(<Cameras />, {
    queryClient,
    auth: { enabled: true, onboarding_complete: true },
    user: ADMIN,
    viseronOverrides: {
      setupStatus: {
        components: [{ name: "webserver", status: "loaded", domains: [] }],
      } as never,
    },
  });
  return within(await openAddDialog("direct"));
}

describe("Add Devices chooser", () => {
  it("offers the NVR route first and opens it by default", async () => {
    renderWithContext(<Cameras />, {
      queryClient,
      auth: { enabled: true, onboarding_complete: true },
      user: ADMIN,
      viseronOverrides: {
        setupStatus: {
          components: [{ name: "webserver", status: "loaded", domains: [] }],
        } as never,
      },
    });
    fireEvent.click(await screen.findByRole("button", { name: "Add Devices" }));
    expect(
      screen.getByRole("radio", { name: /through an nvr/i }),
    ).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: "Continue" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent(
      /multi-channel/i,
    );
  });
});

describe("Direct cameras wizard", () => {
  it("scans, signs in per camera, and adds only the working ones", async () => {
    let bulk: Record<string, unknown> | null = null;
    const logins: Array<Record<string, unknown>> = [];
    server.use(
      http.post("/api/v1/onvif/discover", async ({ request }) => {
        expect(await request.json()).toEqual({ include_rtsp_hosts: true });
        return HttpResponse.json({
          count: 4,
          devices: [
            discovered("198.51.100.1", "IPC"),
            discovered("198.51.100.2", "IPC"),
            discovered("198.51.100.3", "Recorder"),
            discovered("198.51.100.9", "Known"),
          ],
        });
      }),
      http.post("/api/v1/onvif/profiles", async ({ request }) => {
        const body = (await request.json()) as Record<string, string>;
        logins.push(body);
        if (body.host === "198.51.100.2" && body.password !== "other") {
          return HttpResponse.json(
            { status: 401, error: "onvif_auth_failed", message: "no" },
            { status: 401 },
          );
        }
        return HttpResponse.json(
          profilesResponse(body.host, body.host === "198.51.100.3" ? 8 : 1),
        );
      }),
      http.post("/api/v1/direct/bulk", async ({ request }) => {
        bulk = (await request.json()) as Record<string, unknown>;
        return HttpResponse.json(
          {
            added: [
              { identifier: "ipc_1", name: "IPC 1", host: "198.51.100.1" },
            ],
            skipped: [
              {
                identifier: "gate",
                name: "Gate",
                host: "198.51.100.2",
                reason: "Taken",
              },
            ],
          },
          { status: 201 },
        );
      }),
    );

    const dialog = await openDirect();
    fireEvent.click(dialog.getByRole("button", { name: "Find cameras" }));
    expect(
      await dialog.findByText("Already added: Old camera"),
    ).toBeInTheDocument();
    fireEvent.click(dialog.getByRole("checkbox", { name: "Select all (3)" }));
    fireEvent.click(dialog.getByRole("button", { name: "Continue with 3" }));

    fireEvent.change(dialog.getByLabelText("Shared password"), {
      target: { value: "pw" },
    });
    fireEvent.click(dialog.getByRole("button", { name: "Connect" }));
    expect(
      await dialog.findByText("3 selected · 1 ready · 2 need attention"),
    ).toBeInTheDocument();
    const recorder = within(dialog.getByTestId("connect-row-198.51.100.3"));
    expect(recorder.getByText(/reports 8 channels/i)).toBeInTheDocument();

    const locked = within(dialog.getByTestId("connect-row-198.51.100.2"));
    fireEvent.change(locked.getByLabelText("Password"), {
      target: { value: "other" },
    });
    fireEvent.click(locked.getByRole("button", { name: "Retry" }));
    fireEvent.click(await dialog.findByRole("button", { name: "Review 2" }));
    expect(logins.filter((l) => l.host === "198.51.100.1")).toHaveLength(1);

    const names = dialog.getAllByLabelText("Camera name");
    expect(names.map((input) => (input as HTMLInputElement).value)).toEqual([
      "IPC 1",
      "IPC 2",
    ]);
    fireEvent.change(names[1], { target: { value: "Gate" } });
    fireEvent.click(dialog.getByRole("button", { name: "Add 2 cameras" }));

    expect(await dialog.findByText(/not added: taken/i)).toBeInTheDocument();
    expect(bulk).toMatchObject({
      motion_detector: "none",
      enable_yolo: false,
      cameras: [
        {
          identifier: "ipc_1",
          name: "IPC 1",
          host: "198.51.100.1",
          port: 554,
          path: "/main",
          substream_path: "/sub",
          username: "admin",
          password: "pw",
          enable_onvif: true,
          onvif_port: 80,
          connection: "onvif",
          device: {
            serial: "198.51.100.1",
            mac: "aa:bb:cc:00:11:22",
            onvif_uuid: "uuid-198.51.100.1",
          },
        },
        { identifier: "gate", name: "Gate", password: "other" },
      ],
    });
  });

  it("keeps a typed IP that did not answer, so it can still be tried", async () => {
    server.use(
      http.post("/api/v1/onvif/discover", async ({ request }) => {
        expect(await request.json()).toEqual({
          include_rtsp_hosts: true,
          subnets: ["198.51.100.50"],
        });
        return HttpResponse.json({ count: 0, devices: [] });
      }),
    );
    const dialog = await openDirect();
    fireEvent.click(dialog.getByRole("button", { name: "Enter IP addresses" }));
    fireEvent.change(dialog.getByLabelText("IP addresses or ranges"), {
      target: { value: "198.51.100.50" },
    });
    fireEvent.click(dialog.getByRole("button", { name: "Find cameras" }));
    expect(await dialog.findByText("No answer yet")).toBeInTheDocument();
  });

  it("explains an empty scan", async () => {
    server.use(
      http.post("/api/v1/onvif/discover", () =>
        HttpResponse.json({ count: 0, devices: [] }),
      ),
    );
    const dialog = await openDirect();
    fireEvent.click(dialog.getByRole("button", { name: "Find cameras" }));
    expect(await dialog.findByText(/no cameras answered/i)).toBeInTheDocument();
    await waitFor(() =>
      expect(
        dialog.getByRole("button", { name: "Continue with 0" }),
      ).toBeDisabled(),
    );
  });
});

describe("AddDirectCamerasDialog after setting up new cameras", () => {
  it("starts at signing in with the new password filled in", async () => {
    renderWithContext(
      <AddDirectCamerasDialog
        activated={{ hosts: ["192.0.2.64"], password: "newpass456" }}
        existingCameraIds={[]}
        onClose={() => undefined}
        onUseNvr={() => undefined}
      />,
      { user: ADMIN },
    );
    expect(await screen.findByLabelText("Shared password")).toHaveValue(
      "newpass456",
    );
    expect(screen.getAllByText("192.0.2.64").length).toBeGreaterThan(0);
  });

  it("warns about cameras the recorder already shows", async () => {
    server.use(
      http.get("/api/v1/cameras/devices", () =>
        HttpResponse.json({
          devices: [
            {
              id: "nvr:198.51.100.75",
              role: "nvr",
              host: "198.51.100.75",
              name: "Site NVR",
              status: "online",
              channels: [],
              counts: { total: 1, online: 1, idle: 0, offline: 0, failed: 0 },
            },
          ],
        }),
      ),
      http.post("/api/v1/direct/channel-sources", () =>
        HttpResponse.json({
          host: "198.51.100.75",
          supported: true,
          adapter: null,
          channels: [{ name: "Lobby", source_ip: "198.51.100.26" }],
        }),
      ),
      http.post("/api/v1/onvif/discover", () =>
        HttpResponse.json({
          devices: [
            discovered("198.51.100.26", "Cam A"),
            discovered("198.51.100.27", "Cam B"),
          ],
        }),
      ),
    );
    renderWithContext(
      <AddDirectCamerasDialog
        onClose={() => {}}
        onUseNvr={() => {}}
        existingCameraIds={[]}
      />,
      { user: ADMIN, queryClient },
    );
    fireEvent.click(screen.getByRole("button", { name: "Find cameras" }));
    expect(await screen.findByText("On the NVR as Lobby")).toBeInTheDocument();
    expect(screen.getByText(/show and record them twice/i)).toBeInTheDocument();
    // Select all leaves the doubled camera out.
    fireEvent.click(screen.getByRole("checkbox", { name: "Select all (1)" }));
    expect(
      screen.getByRole("checkbox", { name: "Select 198.51.100.26" }),
    ).not.toBeChecked();
    expect(
      screen.getByRole("checkbox", { name: "Select 198.51.100.27" }),
    ).toBeChecked();
  });
});
