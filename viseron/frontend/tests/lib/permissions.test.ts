import { describe, expect, it } from "vitest";

import {
  ALL_PERMISSIONS,
  PERMISSIONS,
  overridesFromChoices,
  permissionsFor,
} from "lib/permissions";

describe("permissions (mirror of the backend rules)", () => {
  it("gives each role its defaults", () => {
    expect(permissionsFor("admin")).toEqual(new Set(ALL_PERMISSIONS));
    expect(permissionsFor("write")).toEqual(new Set(ALL_PERMISSIONS));
    expect(permissionsFor("read")).toEqual(
      new Set([
        PERMISSIONS.liveView,
        PERMISSIONS.liveAlerts,
        PERMISSIONS.livePeopleCount,
        PERMISSIONS.livePtz,
      ]),
    );
  });

  it("applies toggles but never grants export without playback", () => {
    const guard = permissionsFor("read", {
      grant: [PERMISSIONS.liveSnapshot, PERMISSIONS.playbackExport],
      revoke: [PERMISSIONS.livePtz],
    });
    expect(guard.has(PERMISSIONS.liveSnapshot)).toBe(true);
    expect(guard.has(PERMISSIONS.livePtz)).toBe(false);
    expect(guard.has(PERMISSIONS.playbackExport)).toBe(false);
  });

  it("ignores attempts to toggle non-toggleable permissions", () => {
    const guard = permissionsFor("read", {
      grant: [PERMISSIONS.playbackView],
      revoke: [PERMISSIONS.liveView],
    });
    expect(guard.has(PERMISSIONS.playbackView)).toBe(false);
    expect(guard.has(PERMISSIONS.liveView)).toBe(true);
  });

  it("stores only differences from the role defaults", () => {
    expect(
      overridesFromChoices("write", {
        [PERMISSIONS.livePtz]: true,
        [PERMISSIONS.liveSnapshot]: true,
        [PERMISSIONS.playbackExport]: true,
      }),
    ).toBeNull();
    expect(
      overridesFromChoices("write", { [PERMISSIONS.playbackExport]: false }),
    ).toEqual({ grant: [], revoke: [PERMISSIONS.playbackExport] });
    expect(
      overridesFromChoices("read", { [PERMISSIONS.liveSnapshot]: true }),
    ).toEqual({ grant: [PERMISSIONS.liveSnapshot], revoke: [] });
    expect(
      overridesFromChoices("admin", { [PERMISSIONS.livePtz]: false }),
    ).toBeNull();
  });
});
