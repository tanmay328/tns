import {
  Box,
  FormControlLabel,
  FormGroup,
  Switch,
  Typography,
} from "@mui/material";

import {
  PERMISSION_LABELS,
  type Permission,
  TOGGLEABLE_PERMISSIONS,
  permissionRequirement,
  permissionsFor,
  roleDefaultPermissions,
} from "lib/permissions";

export type PermissionChoices = Partial<Record<Permission, boolean>>;

// Switch state for a user: their effective toggleable permissions.
export function choicesFromUser(
  role: string,
  overrides?: Parameters<typeof permissionsFor>[1],
): PermissionChoices {
  const effective = permissionsFor(role, overrides);
  return Object.fromEntries(
    TOGGLEABLE_PERMISSIONS.map((p) => [p, effective.has(p)]),
  ) as PermissionChoices;
}

interface ExtraPermissionsProps {
  userRole: string;
  choices: PermissionChoices;
  onChange: (choices: PermissionChoices) => void;
}

export function ExtraPermissions({
  userRole: role,
  choices,
  onChange,
}: ExtraPermissionsProps) {
  if (role === "admin") {
    return (
      <Typography variant="body2" color="text.secondary" sx={{ mt: 1 }}>
        Super Admin always has every permission.
      </Typography>
    );
  }
  const defaults = new Set(roleDefaultPermissions(role));
  return (
    <Box sx={{ mt: 1.5 }} data-testid="extra-permissions">
      <Typography variant="subtitle2">Extra permissions</Typography>
      <Typography variant="caption" color="text.secondary">
        Adjust what this user can do beyond the role&apos;s defaults.
      </Typography>
      <FormGroup>
        {TOGGLEABLE_PERMISSIONS.map((permission) => {
          const needed = permissionRequirement(permission);
          const unavailable = needed !== undefined && !defaults.has(needed);
          const checked = unavailable ? false : Boolean(choices[permission]);
          const changed = !unavailable && checked !== defaults.has(permission);
          return (
            <FormControlLabel
              key={permission}
              control={
                <Switch
                  checked={checked}
                  disabled={unavailable}
                  onChange={(e) =>
                    onChange({ ...choices, [permission]: e.target.checked })
                  }
                  slotProps={{
                    input: { "aria-label": PERMISSION_LABELS[permission] },
                  }}
                />
              }
              label={
                <span>
                  {PERMISSION_LABELS[permission]}
                  <Typography
                    component="span"
                    variant="caption"
                    color="text.secondary"
                    sx={{ ml: 1 }}
                  >
                    {unavailable
                      ? "needs Playback"
                      : changed
                        ? "changed from role default"
                        : "role default"}
                  </Typography>
                </span>
              }
            />
          );
        })}
      </FormGroup>
    </Box>
  );
}
