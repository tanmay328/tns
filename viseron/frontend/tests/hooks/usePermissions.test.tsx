import { describe, expect, it } from "vitest";

import { usePermissions } from "hooks/usePermissions";
import { PERMISSIONS } from "lib/permissions";
import type * as types from "lib/types";
import { renderHookWithContext } from "tests/utils/renderWithContext";

const user = (
  role: string,
  extra: Partial<types.AuthUserResponse> = {},
): types.AuthUserResponse =>
  ({
    id: `${role}-1`,
    name: role,
    username: role,
    role,
    assigned_cameras: null,
    preferences: null,
    ...extra,
  }) as types.AuthUserResponse;

const enabled = { enabled: true, onboarding_complete: true };

describe("usePermissions", () => {
  it("allows everything when login is disabled", () => {
    const { result } = renderHookWithContext(() => usePermissions(), {
      auth: { enabled: false, onboarding_complete: false },
      user: null,
    });
    expect(result.current.isAdmin).toBe(true);
    expect(result.current.can(PERMISSIONS.playbackExport)).toBe(true);
  });

  it("allows nothing for a missing user while login is on", () => {
    const { result } = renderHookWithContext(() => usePermissions(), {
      auth: enabled,
      user: null,
    });
    expect(result.current.isAdmin).toBe(false);
    expect(result.current.can(PERMISSIONS.liveView)).toBe(false);
  });

  it("trusts the server's effective list over the role", () => {
    const { result } = renderHookWithContext(() => usePermissions(), {
      auth: enabled,
      user: user("write", { permissions: [PERMISSIONS.liveView] }),
    });
    expect(result.current.isAdmin).toBe(false);
    expect(result.current.can(PERMISSIONS.liveView)).toBe(true);
    expect(result.current.can(PERMISSIONS.playbackView)).toBe(false);
  });

  it("falls back to role defaults plus overrides for an older user object", () => {
    const { result } = renderHookWithContext(() => usePermissions(), {
      auth: enabled,
      user: user("read", {
        permission_overrides: { grant: [], revoke: [PERMISSIONS.livePtz] },
      }),
    });
    expect(result.current.can(PERMISSIONS.liveAlerts)).toBe(true);
    expect(result.current.can(PERMISSIONS.livePtz)).toBe(false);
    expect(result.current.can(PERMISSIONS.playbackView)).toBe(false);
  });

  it("marks only Super Admin as admin", () => {
    const { result } = renderHookWithContext(() => usePermissions(), {
      auth: enabled,
      user: user("admin"),
    });
    expect(result.current.isAdmin).toBe(true);
  });
});
