"""Operator permissions for the three TNS login roles.

Single source of truth, mirrored by ``frontend/src/lib/permissions.ts``. Roles
are the base (Super Admin / Live View + Playback / Live View Only); a Super Admin
may grant or revoke only the permissions in ``TOGGLEABLE_PERMISSIONS`` per user.
Everything that is not listed here (settings, cameras, users, delete, …) stays
behind ``requires_role: [Role.ADMIN]``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

    from tns.components.webserver.auth import Role, User

# Keyed by Role.value so auth.py can import this module without a cycle.
ROLE_ADMIN = "admin"
ROLE_LIVE_PLAYBACK = "write"
ROLE_LIVE_ONLY = "read"

LIVE_VIEW = "live.view"
LIVE_ALERTS = "live.alerts"
LIVE_PEOPLE_COUNT = "live.people_count"
LIVE_PTZ = "live.ptz"
LIVE_SNAPSHOT = "live.snapshot"
PLAYBACK_VIEW = "playback.view"
PLAYBACK_EXPORT = "playback.export"
PLAYBACK_LOCK = "playback.lock"

ALL_PERMISSIONS: frozenset[str] = frozenset(
    {
        LIVE_VIEW,
        LIVE_ALERTS,
        LIVE_PEOPLE_COUNT,
        LIVE_PTZ,
        LIVE_SNAPSHOT,
        PLAYBACK_VIEW,
        PLAYBACK_EXPORT,
        PLAYBACK_LOCK,
    }
)

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    ROLE_ADMIN: ALL_PERMISSIONS,
    ROLE_LIVE_PLAYBACK: ALL_PERMISSIONS,
    ROLE_LIVE_ONLY: frozenset({LIVE_VIEW, LIVE_ALERTS, LIVE_PEOPLE_COUNT, LIVE_PTZ}),
}

TOGGLEABLE_PERMISSIONS: frozenset[str] = frozenset(
    {LIVE_PTZ, LIVE_SNAPSHOT, PLAYBACK_EXPORT, PLAYBACK_LOCK}
)

# A toggle only means something when the role already has its prerequisite.
PERMISSION_REQUIRES: dict[str, str] = {
    PLAYBACK_EXPORT: PLAYBACK_VIEW,
    PLAYBACK_LOCK: PLAYBACK_VIEW,
}

OVERRIDE_GRANT = "grant"
OVERRIDE_REVOKE = "revoke"


class InvalidPermissionOverrideError(ValueError):
    """A permission override names something that cannot be toggled."""


def normalize_overrides(raw: Any) -> dict[str, list[str]] | None:
    """Validate and normalise ``{"grant": [...], "revoke": [...]}``.

    Returns None when there is nothing to store, so legacy users stay untouched.
    """
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise InvalidPermissionOverrideError("Permission overrides must be an object")
    grant = _clean_list(raw.get(OVERRIDE_GRANT))
    revoke = _clean_list(raw.get(OVERRIDE_REVOKE))
    if set(grant) & set(revoke):
        raise InvalidPermissionOverrideError(
            "A permission cannot be granted and revoked at the same time"
        )
    if not grant and not revoke:
        return None
    return {OVERRIDE_GRANT: grant, OVERRIDE_REVOKE: revoke}


def _clean_list(values: Any) -> list[str]:
    if values is None:
        return []
    if not isinstance(values, list | tuple):
        raise InvalidPermissionOverrideError("Permission lists must be arrays")
    cleaned: list[str] = []
    for value in values:
        if value not in TOGGLEABLE_PERMISSIONS:
            raise InvalidPermissionOverrideError(
                f"'{value}' cannot be changed per user. Toggleable: "
                + ", ".join(sorted(TOGGLEABLE_PERMISSIONS))
            )
        if value not in cleaned:
            cleaned.append(value)
    return sorted(cleaned)


def permissions_for(
    role: Role | str, overrides: dict[str, Iterable[str]] | None = None
) -> frozenset[str]:
    """Return the effective permissions of a role plus per-user overrides."""
    role_value = getattr(role, "value", role)
    if role_value == ROLE_ADMIN:
        return ALL_PERMISSIONS
    effective = set(ROLE_PERMISSIONS.get(str(role_value), frozenset()))
    if overrides:
        effective |= set(overrides.get(OVERRIDE_GRANT, ())) & TOGGLEABLE_PERMISSIONS
        effective -= set(overrides.get(OVERRIDE_REVOKE, ())) & TOGGLEABLE_PERMISSIONS
    for permission, prerequisite in PERMISSION_REQUIRES.items():
        if prerequisite not in effective:
            effective.discard(permission)
    return frozenset(effective)


def effective_permissions(user: User | None) -> frozenset[str]:
    """Return what ``user`` may do; no user (login disabled) means everything."""
    if user is None:
        return ALL_PERMISSIONS
    return permissions_for(user.role, user.permission_overrides)


def has_permission(user: User | None, permission: str) -> bool:
    """Return True if ``user`` holds ``permission``."""
    return permission in effective_permissions(user)


def has_all_permissions(user: User | None, permissions: Iterable[str]) -> bool:
    """Return True if ``user`` holds every permission in ``permissions``."""
    effective = effective_permissions(user)
    return all(permission in effective for permission in permissions)
