import { describe, expect, it } from "vitest";

import {
  motionInUseLabel,
  motionSourceLabel,
  toMotionConnection,
} from "lib/motionSource";

describe("what detects motion", () => {
  it("names the NVR only for cameras that are connected through one", () => {
    expect(motionSourceLabel("camera_first", "nvr")).toMatch(/^NVR's/);
    expect(motionSourceLabel("camera_first", "camera")).toMatch(/^Camera's/);
    expect(motionSourceLabel("tns", "nvr")).toBe("This PC");
    expect(motionInUseLabel("onvif", "camera")).toMatch(/^Camera's own/);
  });

  it("tells why this PC does it", () => {
    expect(motionInUseLabel("mog2_fallback", "nvr")).toBe(
      "This PC, because the NVR sends no events",
    );
    expect(motionInUseLabel("background_subtractor", "nvr")).toBe("This PC");
    expect(motionInUseLabel("silent", "camera")).toMatch(/^Nothing, because/);
  });

  it("does not guess the connection", () => {
    expect(toMotionConnection(undefined)).toBe("any");
    expect(toMotionConnection("nvr")).toBe("nvr");
  });
});
