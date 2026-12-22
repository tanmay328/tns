import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse, http } from "msw";
import { useSourceFilterStore } from "stores/SourceFilterStore";
import { beforeAll, beforeEach, describe, expect, it } from "vitest";

import {
  buildDeviceCredentialsPayload,
  describeDeviceHealth,
  groupChannelsByDevice,
} from "components/camera/NvrDeviceTree";
import type { CameraDevice } from "lib/api/cameras";
import Cameras from "pages/Cameras";

import { server } from "../mocks/server";
import { renderWithContext } from "../utils/renderWithContext";

const NVR_HOST = "192.0.2.10";

function camera(identifier: string, name: string, source: string) {
  return {
    identifier,
    name,
    width: 1920,
    height: 1080,
    access_token: `tok_${identifier}`,
    mainstream: { width: 1920, height: 1080 },
    still_image: {
      refresh_interval: 10,
      available: true,
      width: 1920,
      height: 1080,
    },
    is_on: true,
    connected: true,
    live_stream_available: true,
    source_type: source,
  };
}

function nvrDevice(channelIds: string[], online: number): CameraDevice {
  return {
    id: `nvr:${NVR_HOST}`,
    role: "nvr",
    host: NVR_HOST,
    name: "Lobby NVR",
    status: online === channelIds.length ? "online" : "degraded",
    channels: channelIds.map((identifier, idx) => ({
      identifier,
      name: identifier,
      status: idx < online ? "online" : "offline",
    })),
    counts: {
      total: channelIds.length,
      online,
      idle: 0,
      offline: channelIds.length - online,
      failed: 0,
    },
  };
}

const ADMIN = {
  id: "admin-1",
  name: "Super Admin",
  username: "admin",
  role: "admin" as const,
  assigned_cameras: null,
  preferences: null,
};

describe("device tree helpers", () => {
  it("groups visible channels under their device and keeps strays", () => {
    const groups = groupChannelsByDevice(
      [nvrDevice(["a_ch1", "a_ch2", "hidden"], 2)],
      ["a_ch1", "a_ch2", "stray"],
    );
    expect(groups).toHaveLength(2);
    expect(groups[0].channelIds).toEqual(["a_ch1", "a_ch2"]);
    expect(groups[1]).toEqual({ device: null, channelIds: ["stray"] });
  });

  it("handles zero devices and zero channels", () => {
    expect(groupChannelsByDevice(undefined, [])).toEqual([]);
    expect(groupChannelsByDevice([], ["x"])).toEqual([
      { device: null, channelIds: ["x"] },
    ]);
  });

  it("summarizes health and only sends changed fields", () => {
    expect(describeDeviceHealth(nvrDevice(["a", "b", "c"], 2))).toBe(
      "2/3 online",
    );
    expect(
      buildDeviceCredentialsPayload(NVR_HOST, {
        newHost: ` ${NVR_HOST} `,
        username: "",
        password: "",
      }),
    ).toEqual({ host: NVR_HOST });
    expect(
      buildDeviceCredentialsPayload(NVR_HOST, {
        newHost: "192.0.2.99",
        username: " svc ",
        password: "p@ss",
      }),
    ).toEqual({
      host: NVR_HOST,
      new_host: "192.0.2.99",
      username: "svc",
      password: "p@ss",
    });
  });
});

describe("NVR / DVR section renders a device tree", () => {
  beforeAll(() => {
    function IntersectionObserverMock() {
      return { observe: () => {}, unobserve: () => {}, disconnect: () => {} };
    }
    Object.defineProperty(globalThis, "IntersectionObserver", {
      writable: true,
      value: IntersectionObserverMock,
    });
  });

  beforeEach(() => {
    useSourceFilterStore.setState({ sourceFilter: "nvr" });
    server.use(
      http.get("/api/v1/cameras", () =>
        HttpResponse.json({
          cam_1: camera("cam_1", "Front Cam", "camera"),
          nvr_ch1: camera("nvr_ch1", "NVR Ch 1", "nvr"),
          nvr_ch2: camera("nvr_ch2", "NVR Ch 2", "nvr"),
        }),
      ),
      http.get("/api/v1/cameras/failed", () => HttpResponse.json({})),
      http.get("/api/v1/cameras/devices", () =>
        HttpResponse.json({
          devices: [
            nvrDevice(["nvr_ch1", "nvr_ch2"], 1),
            {
              id: "camera:cam_1",
              role: "standalone",
              host: "198.51.100.7",
              name: "Front Cam",
              status: "online",
              channels: [
                { identifier: "cam_1", name: "Front Cam", status: "online" },
              ],
              counts: { total: 1, online: 1, idle: 0, offline: 0, failed: 0 },
            },
          ],
        }),
      ),
    );
  });

  it("shows NVR health and applies credentials to all channels", async () => {
    let putBody: unknown = null;
    server.use(
      http.put("/api/v1/cameras/devices/credentials", async ({ request }) => {
        putBody = await request.json();
        return HttpResponse.json({
          host: NVR_HOST,
          updated: ["nvr_ch1", "nvr_ch2"],
          missing: [],
          message: "Updated 2 channel(s)",
        });
      }),
    );

    renderWithContext(<Cameras />, {
      auth: { enabled: true, onboarding_complete: true },
      user: ADMIN,
    });

    const group = await screen.findByTestId(`device-group-nvr:${NVR_HOST}`);
    expect(within(group).getByText("Lobby NVR")).toBeInTheDocument();
    expect(within(group).getByText("1/2 online")).toBeInTheDocument();
    expect(screen.queryByTestId("device-group-camera:cam_1")).toBeNull();

    fireEvent.click(within(group).getByText("Credentials / IP"));
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "n3w" },
    });
    fireEvent.click(screen.getByTestId("confirm-device-credentials"));

    await waitFor(() => {
      expect(putBody).toEqual({ host: NVR_HOST, password: "n3w" });
    });
  });

  it("removes only that device's channels", async () => {
    const removed: string[][] = [];
    server.use(
      http.delete("/api/v1/cameras/remove", ({ request }) => {
        const ids = (
          new URL(request.url).searchParams.get("identifiers") || ""
        ).split(",");
        removed.push(ids);
        return HttpResponse.json({ removed: ids, requested: ids });
      }),
    );

    renderWithContext(<Cameras />, {
      auth: { enabled: true, onboarding_complete: true },
      user: ADMIN,
    });

    const group = await screen.findByTestId(`device-group-nvr:${NVR_HOST}`);
    fireEvent.click(within(group).getByText("Remove"));
    fireEvent.click(await screen.findByTestId("confirm-remove-device"));

    await waitFor(() => {
      expect(removed).toEqual([["nvr_ch1", "nvr_ch2"]]);
    });
  });

  it("still lists channels when the device endpoint fails", async () => {
    server.use(
      http.get("/api/v1/cameras/devices", () =>
        HttpResponse.json({ error: "boom" }, { status: 500 }),
      ),
    );

    renderWithContext(<Cameras />, {
      auth: { enabled: true, onboarding_complete: true },
      user: ADMIN,
    });

    const group = await screen.findByTestId("device-group-ungrouped");
    expect(within(group).getByText("Other channels")).toBeInTheDocument();
  });
});
