import { HttpResponse, http } from "msw";
import { describe, expect, it } from "vitest";

import { uniqueCameraId } from "lib/cameraIds";
import { createLimiter } from "lib/concurrency";
import {
  ConnectTarget,
  connectCamera,
  parseTypedTargets,
} from "lib/directCameras";

import { server } from "../mocks/server";

const TARGET: ConnectTarget = {
  key: "a",
  host: "198.51.100.1",
  onvifPort: null,
  brandHint: "",
  username: "admin",
  password: "pw",
};

function onvifFails(status: number, error: string) {
  return http.post("/api/v1/onvif/profiles", () =>
    HttpResponse.json({ status, error, message: error }, { status }),
  );
}

function rtspAnswers(body: Record<string, unknown>, calls: unknown[] = []) {
  return http.post("/api/v1/direct/detect-rtsp", async ({ request }) => {
    calls.push(await request.json());
    return HttpResponse.json(body);
  });
}

describe("connectCamera", () => {
  it("does not try RTSP after a rejected login", async () => {
    const calls: unknown[] = [];
    server.use(
      onvifFails(401, "onvif_auth_failed"),
      rtspAnswers({ status: "online" }, calls),
    );
    expect((await connectCamera(TARGET)).status).toBe("auth_failed");
    expect(calls).toHaveLength(0);
  });

  it("falls back to RTSP when ONVIF is off", async () => {
    server.use(
      onvifFails(502, "onvif_connection_failed"),
      rtspAnswers({
        status: "online",
        label: "Brand X",
        main_path: "/main",
        substream_path: "/sub",
        main: { codec: "h264", width: 1920, height: 1080 },
        sub: null,
      }),
    );
    const outcome = await connectCamera(TARGET);
    expect(outcome.status).toBe("ready");
    expect(outcome.stream).toMatchObject({
      connection: "rtsp",
      mainPath: "/main",
      subPath: "/sub",
      mainInfo: "1920×1080 H264",
      presetLabel: "Brand X",
    });
  });

  it.each([
    ["unreachable", "unreachable"],
    ["offline", "no_stream"],
    ["auth_error", "auth_failed"],
  ])("reports RTSP %s as %s", async (status, expected) => {
    server.use(
      onvifFails(502, "onvif_connection_failed"),
      rtspAnswers({ status, error: "x" }),
    );
    expect((await connectCamera(TARGET)).status).toBe(expected);
  });

  it("turns a server failure into a row status instead of throwing", async () => {
    server.use(
      onvifFails(502, "onvif_connection_failed"),
      http.post("/api/v1/direct/detect-rtsp", () =>
        HttpResponse.json({ error: "Boom" }, { status: 500 }),
      ),
    );
    expect(await connectCamera(TARGET)).toEqual({
      status: "error",
      message: "Boom",
    });
  });
});

describe("helpers", () => {
  it("splits typed targets into scans and single hosts", () => {
    expect(
      parseTypedTargets("10.0.0.5, 10.0.0.20-40\n10.0.1.0/24 cam.local"),
    ).toEqual({
      subnets: ["10.0.0.5", "10.0.0.20-40", "10.0.1.0/24"],
      hosts: ["10.0.0.5", "cam.local"],
    });
    expect(parseTypedTargets("  ")).toEqual({ subnets: [], hosts: [] });
  });

  it("makes camera IDs unique", () => {
    expect(uniqueCameraId("Front Gate", new Set())).toBe("front_gate");
    expect(
      uniqueCameraId("Front Gate", new Set(["front_gate", "front_gate_2"])),
    ).toBe("front_gate_3");
    expect(uniqueCameraId("गेट", new Set())).toBe("camera");
  });

  it("never runs more tasks than the limit, and survives failures", async () => {
    const limiter = createLimiter(3);
    let active = 0;
    let peak = 0;
    const results = await Promise.allSettled(
      Array.from({ length: 12 }, (_unused, index) =>
        limiter(async () => {
          active += 1;
          peak = Math.max(peak, active);
          await new Promise((resolve) => {
            setTimeout(resolve, 2);
          });
          active -= 1;
          if (index % 4 === 0) {
            throw new Error("one bad camera");
          }
          return index;
        }),
      ),
    );
    expect(peak).toBe(3);
    expect(results.filter((item) => item.status === "fulfilled")).toHaveLength(
      9,
    );
  });
});
