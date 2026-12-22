import { describe, expect, it } from "vitest";

import {
  type MotionDetectorConfig,
  applyDetectionSource,
  deriveDetectionSource,
} from "lib/api/recording";

const base: MotionDetectorConfig = {
  engine: "mog2",
  fps: 1,
  area: 0.1,
  trigger_event_recording: true,
  recorder_keepalive: true,
  max_recorder_keepalive: 30,
  fallback_to_mog2: true,
};

describe("detection source mapping", () => {
  it("round-trips every source through engine/fallback", () => {
    (["camera_first", "camera_only", "tns"] as const).forEach((source) => {
      expect(deriveDetectionSource(applyDetectionSource(base, source))).toBe(
        source,
      );
    });
  });

  it("treats a missing fallback flag as camera first (backend default)", () => {
    expect(deriveDetectionSource({ engine: "onvif" })).toBe("camera_first");
    expect(deriveDetectionSource({ engine: "none" })).toBeNull();
  });

  it("keeps the chosen TNS algorithm and other motion fields", () => {
    const bs = { ...base, engine: "background_subtractor" as const };
    expect(applyDetectionSource(bs, "tns")).toBe(bs);
    const edge = applyDetectionSource(base, "camera_only");
    expect(edge).toMatchObject({
      engine: "onvif",
      fallback_to_mog2: false,
      fps: 1,
      area: 0.1,
    });
    expect(applyDetectionSource(edge, "tns").engine).toBe("mog2");
  });
});
