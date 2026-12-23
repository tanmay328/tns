import { useMemo } from "react";

import { useAuthContext } from "context/AuthContext";
import {
  ALL_PERMISSIONS,
  type Permission,
  permissionsFor,
} from "lib/permissions";

export function usePermissions() {
  const { auth, user } = useAuthContext();

  return useMemo(() => {
    const loginDisabled = !auth.enabled;
    let granted: Set<Permission>;
    if (loginDisabled) {
      granted = new Set(ALL_PERMISSIONS);
    } else if (!user) {
      granted = new Set();
    } else if (Array.isArray(user.permissions)) {
      granted = new Set(user.permissions);
    } else {
      granted = permissionsFor(user.role, user.permission_overrides);
    }
    const isAdmin = loginDisabled || user?.role === "admin";
    return {
      isAdmin,
      can: (permission: Permission) => granted.has(permission),
      permissions: granted,
    };
  }, [auth.enabled, user]);
}
