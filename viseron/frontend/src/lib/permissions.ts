// Mirrors tns/components/webserver/permissions.py. The backend sends each
// user's effective list; permissionsFor() is only a fallback for an older
// cached user object and for showing role defaults in the Users page.
export const PERMISSIONS = {
  liveView: "live.view",
  liveAlerts: "live.alerts",
  livePeopleCount: "live.people_count",
  livePtz: "live.ptz",
  liveSnapshot: "live.snapshot",
  playbackView: "playback.view",
  playbackExport: "playback.export",
  playbackLock: "playback.lock",
} as const;

export type Permission = (typeof PERMISSIONS)[keyof typeof PERMISSIONS];
export type UserRole = "admin" | "write" | "read";

export type PermissionOverrides = {
  grant: Permission[];
  revoke: Permission[];
};

export const ALL_PERMISSIONS: readonly Permission[] = Object.values(PERMISSIONS);

const ROLE_PERMISSIONS: Record<UserRole, readonly Permission[]> = {
  admin: ALL_PERMISSIONS,
  write: ALL_PERMISSIONS,
  read: [
    PERMISSIONS.liveView,
    PERMISSIONS.liveAlerts,
    PERMISSIONS.livePeopleCount,
    PERMISSIONS.livePtz,
  ],
};

export const TOGGLEABLE_PERMISSIONS: readonly Permission[] = [
  PERMISSIONS.livePtz,
  PERMISSIONS.liveSnapshot,
  PERMISSIONS.playbackExport,
  PERMISSIONS.playbackLock,
];

export const PERMISSION_LABELS: Record<Permission, string> = {
  "live.view": "Live view",
  "live.alerts": "Live alerts",
  "live.people_count": "People count",
  "live.ptz": "PTZ control",
  "live.snapshot": "Live snapshot",
  "playback.view": "Playback",
  "playback.export": "Export / download",
  "playback.lock": "Lock recordings",
};

const PERMISSION_REQUIRES: Partial<Record<Permission, Permission>> = {
  "playback.export": PERMISSIONS.playbackView,
  "playback.lock": PERMISSIONS.playbackView,
};

export function roleDefaultPermissions(role: string): readonly Permission[] {
  return ROLE_PERMISSIONS[role as UserRole] ?? [];
}

export function permissionRequirement(
  permission: Permission,
): Permission | undefined {
  return PERMISSION_REQUIRES[permission];
}

export function permissionsFor(
  role: string,
  overrides?: PermissionOverrides | null,
): Set<Permission> {
  if (role === "admin") {
    return new Set(ALL_PERMISSIONS);
  }
  const effective = new Set<Permission>(roleDefaultPermissions(role));
  overrides?.grant?.forEach((p) => {
    if (TOGGLEABLE_PERMISSIONS.includes(p)) effective.add(p);
  });
  overrides?.revoke?.forEach((p) => {
    if (TOGGLEABLE_PERMISSIONS.includes(p)) effective.delete(p);
  });
  (Object.keys(PERMISSION_REQUIRES) as Permission[]).forEach((p) => {
    const needed = PERMISSION_REQUIRES[p];
    if (needed && !effective.has(needed)) effective.delete(p);
  });
  return effective;
}

// Build the overrides to store from the switches the admin set, relative to
// the role's defaults; returns null when nothing differs.
export function overridesFromChoices(
  role: string,
  choices: Partial<Record<Permission, boolean>>,
): PermissionOverrides | null {
  if (role === "admin") return null;
  const defaults = new Set(roleDefaultPermissions(role));
  const grant: Permission[] = [];
  const revoke: Permission[] = [];
  TOGGLEABLE_PERMISSIONS.forEach((p) => {
    const chosen = choices[p];
    if (chosen === undefined) return;
    if (chosen && !defaults.has(p)) grant.push(p);
    if (!chosen && defaults.has(p)) revoke.push(p);
  });
  return grant.length || revoke.length ? { grant, revoke } : null;
}
