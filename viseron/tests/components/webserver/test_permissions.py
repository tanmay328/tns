"""Tests for the three login roles, per-user toggles and route guards (Phase 5.11)."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from http import HTTPStatus
from unittest.mock import MagicMock, PropertyMock, patch

import pytest

import tns.components.webserver.api.v1 as api_v1
from tns.components.webserver.api.handlers import BaseAPIHandler
from tns.components.webserver.auth import Auth, Role, User
from tns.components.webserver.config import AuthConfig
from tns.components.webserver.permissions import (
    ALL_PERMISSIONS,
    LIVE_ALERTS,
    LIVE_PTZ,
    LIVE_SNAPSHOT,
    LIVE_VIEW,
    PLAYBACK_EXPORT,
    PLAYBACK_VIEW,
    InvalidPermissionOverrideError,
    effective_permissions,
    normalize_overrides,
    permissions_for,
)
from tns.components.webserver.static_file_handler import (
    LIVE_ALERT_SNAPSHOT_MAX_AGE_SECONDS,
    required_file_permission,
)
from tns.components.webserver.websocket_api.commands import (
    export_recording,
    export_snapshot,
    export_timespan,
    render_timelapse,
    subscribe_timespans,
)
from tns.exceptions import Unauthorized

from tests.components.webserver.common import TestAppBase

# Routes that must answer without a logged-in user (login itself, first-run
# setup, public share links, ...). Anything else needs an explicit guard.
PUBLIC_METHODS = {
    "auth_enabled",
    "auth_login",
    "auth_token",
    "auth_access_request",
    "onboarding",
    "get_public_image",
}


def _all_routes() -> list[tuple[str, dict]]:
    routes: list[tuple[str, dict]] = []
    for info in pkgutil.walk_packages(api_v1.__path__, api_v1.__name__ + "."):
        module = importlib.import_module(info.name)
        for _name, cls in inspect.getmembers(module, inspect.isclass):
            if (
                issubclass(cls, BaseAPIHandler)
                and cls.__module__ == module.__name__
                and isinstance(getattr(cls, "routes", None), list)
            ):
                routes.extend((f"{cls.__name__}.{r['method']}", r) for r in cls.routes)
    return routes


def test_every_route_has_an_explicit_guard() -> None:
    """A new endpoint can never silently open up to every logged-in user."""
    unguarded = [
        name
        for name, route in _all_routes()
        if not route.get("requires_role")
        and not route.get("requires_permission")
        and not route.get("requires_camera_token")
        and route["method"] not in PUBLIC_METHODS
    ]
    assert not unguarded, f"Routes without requires_role/permission: {unguarded}"


def test_public_routes_are_really_public() -> None:
    """The allowlist only names routes that skip auth on purpose."""
    by_method = {route["method"]: route for _name, route in _all_routes()}
    for method in PUBLIC_METHODS:
        assert by_method[method].get("requires_auth", True) is False, method


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        (Role.ADMIN, ALL_PERMISSIONS),
        (Role.WRITE, ALL_PERMISSIONS),
        (
            Role.READ,
            frozenset({LIVE_VIEW, LIVE_ALERTS, "live.people_count", LIVE_PTZ}),
        ),
    ],
)
def test_role_defaults(role: Role, expected: frozenset[str]) -> None:
    """Super Admin / Live View + Playback / Live View Only defaults."""
    assert permissions_for(role) == expected


def test_toggles_grant_and_revoke() -> None:
    """Per-user switches add or remove only toggleable permissions."""
    live_only = permissions_for(Role.READ, {"grant": [LIVE_SNAPSHOT]})
    assert LIVE_SNAPSHOT in live_only
    no_ptz = permissions_for(Role.READ, {"revoke": [LIVE_PTZ]})
    assert LIVE_PTZ not in no_ptz
    no_export = permissions_for(Role.WRITE, {"revoke": [PLAYBACK_EXPORT]})
    assert PLAYBACK_EXPORT not in no_export
    assert PLAYBACK_VIEW in no_export


def test_export_needs_playback() -> None:
    """Export granted to a Live View Only user stays off (no playback)."""
    assert PLAYBACK_EXPORT not in permissions_for(
        Role.READ, {"grant": [PLAYBACK_EXPORT]}
    )


def test_admin_cannot_be_reduced() -> None:
    """Overrides never take anything away from a Super Admin."""
    assert permissions_for(Role.ADMIN, {"revoke": [LIVE_PTZ]}) == ALL_PERMISSIONS


def test_login_disabled_means_everything() -> None:
    """No user (auth: false) keeps today's behaviour."""
    assert effective_permissions(None) == ALL_PERMISSIONS


@pytest.mark.parametrize(
    "raw",
    [
        {"grant": [PLAYBACK_VIEW]},
        {"grant": ["delete.everything"]},
        {"grant": [LIVE_PTZ], "revoke": [LIVE_PTZ]},
        {"grant": "live.ptz"},
        ["live.ptz"],
    ],
)
def test_invalid_overrides_rejected(raw: object) -> None:
    """Only the toggleable permissions can be changed, and not both ways."""
    with pytest.raises(InvalidPermissionOverrideError):
        normalize_overrides(raw)


def test_empty_overrides_stored_as_none() -> None:
    """Nothing to store keeps legacy users untouched."""
    assert normalize_overrides({"grant": [], "revoke": []}) is None
    assert normalize_overrides(None) is None


def test_user_store_round_trip_and_legacy_load() -> None:
    """Overrides persist; a stored user without them loads with role defaults."""
    auth = Auth(None, AuthConfig())  # type: ignore[arg-type]
    guard = auth.add_user(
        "Guard",
        "guard",
        "GuardPass1",
        Role.READ,
        permission_overrides={"grant": [LIVE_SNAPSHOT]},
        assigned_cameras=[],
    )
    legacy = auth.add_user("Old", "old", "OldPass123", Role.WRITE)
    reloaded = Auth(None, AuthConfig())  # type: ignore[arg-type]
    loaded_guard = reloaded.get_user(guard.id)
    assert loaded_guard is not None
    assert loaded_guard.permission_overrides == {
        "grant": [LIVE_SNAPSHOT],
        "revoke": [],
    }
    assert loaded_guard.assigned_cameras is None
    assert LIVE_SNAPSHOT in loaded_guard.as_dict()["permissions"]
    loaded_legacy = reloaded.get_user(legacy.id)
    assert loaded_legacy is not None
    assert loaded_legacy.permission_overrides is None
    assert set(loaded_legacy.as_dict()["permissions"]) == ALL_PERMISSIONS


def test_access_change_ends_sessions_but_keeps_tokens() -> None:
    """Changing role/toggles/cameras logs the user out; renaming does not."""
    auth = Auth(None, AuthConfig())  # type: ignore[arg-type]
    auth.add_user("Owner", "owner", "OwnerPass1", Role.ADMIN)
    guard = auth.add_user("Guard", "guard", "GuardPass1", Role.WRITE)
    auth.generate_refresh_token(guard.id, "client", "normal")
    assert auth.update_user(guard.id, "Guard Two", "guard", Role.WRITE, None) is None
    assert any(rt.user_id == guard.id for rt in auth.refresh_tokens.values())

    changes = auth.update_user(
        guard.id,
        "Guard Two",
        "guard",
        Role.WRITE,
        None,
        {"revoke": [PLAYBACK_EXPORT]},
    )
    assert changes == ["extra permissions"]
    assert not any(rt.user_id == guard.id for rt in auth.refresh_tokens.values())


@pytest.mark.parametrize(
    ("filename", "age", "expected"),
    [
        ("tw_{ms}_3_in.jpg", 5, LIVE_ALERTS),
        ("tw_{ms}_3_out.jpg", LIVE_ALERT_SNAPSHOT_MAX_AGE_SECONDS + 60, PLAYBACK_VIEW),
        ("1700000000.mp4", 5, PLAYBACK_VIEW),
        ("trespass_12_in.jpg", 5, PLAYBACK_VIEW),
    ],
)
def test_file_permission(filename: str, age: float, expected: str) -> None:
    """Only a fresh tripwire snapshot counts as a live alert."""
    now = 1_800_000_000.0
    name = filename.format(ms=int((now - age) * 1000))
    assert required_file_permission(f"cam/snapshots/{name}", now=now) == expected


def _connection(role: Role, overrides: dict | None = None) -> MagicMock:
    connection = MagicMock()
    connection.webserver.auth = True
    connection.current_user = User("U", "u", "x", role, permission_overrides=overrides)
    return connection


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "command",
    [
        subscribe_timespans,
        export_recording,
        export_snapshot,
        export_timespan,
        render_timelapse,
    ],
)
async def test_websocket_playback_commands_refuse_live_only(command) -> None:
    """Live View Only cannot reach recordings through websocket side doors."""
    with pytest.raises(Unauthorized):
        await command(_connection(Role.READ), {"command_id": 1})


@pytest.mark.asyncio
async def test_websocket_export_refused_when_toggled_off() -> None:
    """A playback user whose Export switch is off cannot export."""
    with pytest.raises(Unauthorized):
        await export_recording(
            _connection(Role.WRITE, {"revoke": [PLAYBACK_EXPORT]}), {"command_id": 1}
        )


def _as(role: Role, overrides: dict | None = None):
    return (
        patch(
            "tns.components.webserver.api.handlers.BaseAPIHandler.validate_auth_header",
            return_value=True,
        ),
        patch(
            "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
            new_callable=PropertyMock,
            return_value=User(
                name="T",
                username="t",
                password="x",
                role=role,
                permission_overrides=overrides,
            ),
        ),
    )


class TestRoleMatrix(TestAppBase):
    """Real routes answer 403 exactly where the role/toggles say so."""

    config = {"webserver": {"auth": None}}

    CASES = [
        # (method, path, body, {role: forbidden?})
        (
            "DELETE",
            "/api/v1/recordings",
            None,
            {Role.READ: True, Role.WRITE: True, Role.ADMIN: False},
        ),
        (
            "POST",
            "/api/v1/recordings/cam/people-counter/reset",
            "{}",
            {Role.READ: True, Role.WRITE: True, Role.ADMIN: False},
        ),
        (
            "DELETE",
            "/api/v1/recordings/cam",
            None,
            {Role.READ: True, Role.WRITE: True, Role.ADMIN: False},
        ),
        (
            "GET",
            "/api/v1/recordings",
            None,
            {Role.READ: True, Role.WRITE: False, Role.ADMIN: False},
        ),
        (
            "GET",
            "/api/v1/recordings/continuous/cam/download?start=1&end=2",
            None,
            {Role.READ: True, Role.WRITE: False},
        ),
        (
            "GET",
            "/api/v1/recordings/cam/people-counter",
            None,
            {Role.READ: False, Role.WRITE: False},
        ),
        (
            "POST",
            "/api/v1/camera/cam/manual_recording",
            "{}",
            {Role.WRITE: True, Role.ADMIN: False},
        ),
        ("POST", "/api/v1/ptz/cam/stop", "{}", {Role.READ: False, Role.WRITE: False}),
        ("GET", "/api/v1/cameras/devices", None, {Role.READ: True, Role.WRITE: True}),
        ("GET", "/api/v1/events/types", None, {Role.READ: False}),
    ]

    def test_matrix(self) -> None:
        """Each case answers 403 only for the roles marked forbidden."""
        for method, path, body, expectations in self.CASES:
            for role, forbidden in expectations.items():
                auth_patch, user_patch = _as(role)
                with auth_patch, user_patch:
                    response = self.fetch(path, method=method, body=body)
                assert (response.code == HTTPStatus.FORBIDDEN) is forbidden, (
                    f"{role.value} {method} {path} -> {response.code}"
                )

    def test_ptz_follows_toggle(self) -> None:
        """Revoking PTZ for a Live View Only user blocks operator PTZ."""
        auth_patch, user_patch = _as(Role.READ, {"revoke": [LIVE_PTZ]})
        with auth_patch, user_patch:
            response = self.fetch("/api/v1/ptz/cam/stop", method="POST", body="{}")
        assert response.code == HTTPStatus.FORBIDDEN

    def test_download_follows_export_toggle(self) -> None:
        """A playback user with Export off cannot download clips."""
        auth_patch, user_patch = _as(Role.WRITE, {"revoke": [PLAYBACK_EXPORT]})
        with auth_patch, user_patch:
            response = self.fetch(
                "/api/v1/recordings/continuous/cam/download?start=1&end=2"
            )
        assert response.code == HTTPStatus.FORBIDDEN
