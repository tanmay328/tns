"""Auth API Handlers."""

from __future__ import annotations

import logging
from functools import partial
from http import HTTPStatus
from typing import Any, Literal

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler, require_auth
from tns.components.webserver.auth import (
    AuthenticationFailedError,
    InvalidRoleError,
    LastAdminUserError,
    Role,
    UserDoesNotExistError,
    UserExistsError,
    token_response,
)

LOGGER = logging.getLogger(__name__)


class AuthAPIHandler(BaseAPIHandler):
    """Handler for API calls related to authentication."""

    routes = [
        {
            "requires_auth": False,
            "path_pattern": r"/auth/enabled",
            "supported_methods": ["GET"],
            "method": "auth_enabled",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/auth/create",
            "supported_methods": ["POST"],
            "method": "auth_create",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("name"): str,
                    vol.Required("username"): str,
                    vol.Required("password"): str,
                    vol.Required("role"): vol.In([e.value for e in Role]),
                    vol.Optional("assigned_cameras", default=None): vol.Maybe([str]),
                    vol.Optional("permission_overrides", default=None): vol.Maybe(dict),
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE, Role.READ],
            "path_pattern": r"/auth/user/(?P<user_id>[A-Za-z0-9_]+)",
            "supported_methods": ["GET"],
            "method": "auth_user",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/auth/user/(?P<user_id>[A-Za-z0-9_]+)",
            "supported_methods": ["DELETE"],
            "method": "auth_delete",
        },
        {
            "requires_auth": False,
            "path_pattern": r"/auth/login",
            "supported_methods": ["POST"],
            "method": "auth_login",
            "rate_limit": "login",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("username"): str,
                    vol.Required("password"): str,
                    vol.Required("client_id"): str,
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN, Role.READ, Role.WRITE],
            "path_pattern": r"/auth/logout",
            "supported_methods": ["POST"],
            "method": "auth_logout",
        },
        {
            "requires_auth": False,
            "path_pattern": r"/auth/token",
            "supported_methods": ["POST"],
            "method": "auth_token",
            "rate_limit": "token",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("grant_type", msg="Invalid grant_type"): vol.All(
                        vol.In(["refresh_token"]), str
                    ),
                    vol.Required("client_id"): str,
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/auth/users",
            "supported_methods": ["GET"],
            "method": "auth_users",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": (
                r"/auth/user/(?P<user_id>[A-Za-z0-9_]+)/admin_change_password"
            ),
            "supported_methods": ["PUT"],
            "method": "auth_admin_change_password",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("new_password"): str,
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/auth/user/(?P<user_id>[A-Za-z0-9_]+)",
            "supported_methods": ["PUT"],
            "method": "auth_update_user",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("name"): str,
                    vol.Required("username"): str,
                    vol.Required("role"): vol.In([e.value for e in Role]),
                    vol.Required("assigned_cameras"): vol.Maybe(list),
                    vol.Optional("permission_overrides"): vol.Maybe(dict),
                }
            ),
        },
        {
            "requires_auth": False,
            "requires_camera_token": True,
            "path_pattern": (
                "/auth/request/camera_access_token/"
                r"(?P<camera_identifier>[A-Za-z0-9_]+)"
            ),
            "supported_methods": ["GET"],
            "method": "auth_request_camera_token",
            "request_arguments_schema": vol.Schema(
                {
                    vol.Optional("access_token", default=None): vol.Maybe(str),
                },
            ),
        },
        {
            "requires_auth": False,
            "path_pattern": r"/auth/access_request",
            "supported_methods": ["POST"],
            "method": "auth_access_request",
            "rate_limit": "login",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("name"): str,
                    vol.Required("username"): str,
                    vol.Required("password"): str,
                    vol.Required("role"): vol.In(
                        ["read", "write", "liveview", "liveview_playback"]
                    ),
                    vol.Optional("email", default=""): vol.Maybe(str),
                    vol.Optional("phone", default=""): vol.Maybe(str),
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": r"/auth/access_requests",
            "supported_methods": ["GET"],
            "method": "auth_get_access_requests",
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": (
                r"/auth/access_requests/(?P<request_id>[A-Za-z0-9_-]+)/approve"
            ),
            "supported_methods": ["POST"],
            "method": "auth_approve_access_request",
            "json_body_schema": vol.Schema(
                {
                    vol.Optional("role"): vol.Maybe(
                        vol.In(
                            ["admin", "read", "write", "liveview", "liveview_playback"]
                        )
                    ),
                    vol.Optional("assigned_cameras"): vol.Maybe([str]),
                    vol.Optional("permission_overrides"): vol.Maybe(dict),
                }
            ),
        },
        {
            "requires_role": [Role.ADMIN],
            "path_pattern": (
                r"/auth/access_requests/(?P<request_id>[A-Za-z0-9_-]+)/reject"
            ),
            "supported_methods": ["POST"],
            "method": "auth_reject_access_request",
        },
        {
            "requires_role": [Role.ADMIN, Role.WRITE, Role.READ],
            "path_pattern": r"/auth/request",
            "supported_methods": ["GET"],
            "method": "auth_request",
        },
    ]

    async def auth_enabled(self) -> None:
        """Return if auth is enabled."""
        onboarding_complete = (
            await self.run_in_executor(self._webserver.auth.onboarding_complete)
            if self._webserver.auth
            else False
        )
        response = {
            "enabled": bool(self._webserver.auth) if self._webserver.auth else False,
            "onboarding_complete": onboarding_complete,
            "setup_code_required": bool(
                self._webserver.auth
                and not onboarding_complete
                and not self.peer_is_local()
            ),
        }
        await self.response_success(response=response)

    @require_auth
    async def auth_create(self) -> None:
        """Create a new user."""
        try:
            await self.run_in_executor(
                partial(
                    self.auth.add_user,
                    self.json_body["name"].strip(),
                    self.json_body["username"].strip().casefold(),
                    self.json_body["password"],
                    Role(self.json_body["role"]),
                    assigned_cameras=self.json_body["assigned_cameras"],
                    permission_overrides=self.json_body["permission_overrides"],
                )
            )
        except (UserExistsError, ValueError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        await self.response_success()

    @require_auth
    async def auth_user(self, user_id: str) -> None:
        """Get a user.

        Returns 200 OK with user data if user exists.
        """
        # Checked before the lookup so that a 404 does not reveal which user ids exist.
        if (
            self.current_user
            and self.current_user.role != Role.ADMIN
            and self.current_user.id != user_id
        ):
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason="You are not authorized to view this user",
            )
            return

        user = await self.run_in_executor(self.auth.get_user, user_id)
        if user is None:
            self.response_error(HTTPStatus.NOT_FOUND, reason="User not found")
            return
        await self.response_success(response=user.as_dict())

    @require_auth
    async def auth_delete(self, user_id: str) -> None:
        """Delete a user."""
        if self.current_user and self.current_user.id == user_id:
            self.response_error(
                HTTPStatus.FORBIDDEN, reason="You cannot delete your own account"
            )
            return

        try:
            await self.run_in_executor(self.auth.delete_user, user_id)
        except UserDoesNotExistError as error:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(error))
            return
        except LastAdminUserError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        await self.response_success()

    @require_auth
    async def auth_login(self) -> None:
        """Login."""
        try:
            user = await self.run_in_executor(
                self.auth.validate_user,
                self.json_body["username"],
                self.json_body["password"],
            )
        except AuthenticationFailedError:
            # People type passwords there by mistake, so only known names are kept
            typed = self.json_body["username"].strip().casefold()
            known = self.auth.get_user_by_username(typed)
            self.audit_as(
                target=f"user {known.username}" if known else "unknown user name",
                description="Failed to sign in",
            )
            self.response_error(
                HTTPStatus.UNAUTHORIZED, reason="Invalid username or password"
            )
            return

        self.reset_rate_limit("login")
        self.audit_as(user=user)

        refresh_token = await self.run_in_executor(
            self.auth.generate_refresh_token,
            user.id,
            self.json_body["client_id"],
            "normal",
        )
        access_token = await self.run_in_executor(
            self.auth.generate_access_token,
            refresh_token,
            self.request.remote_ip,
        )

        self.set_cookies(refresh_token, access_token, user, new_session=True)

        await self.response_success(
            response=token_response(
                refresh_token,
                access_token,
            ),
        )

    @require_auth
    async def auth_logout(self) -> None:
        """Logout."""
        refresh_token_cookie = self.get_secure_cookie("refresh_token")
        if refresh_token_cookie is not None:
            refresh_token = await self.run_in_executor(
                self.auth.get_refresh_token_from_token,
                refresh_token_cookie.decode(),
            )
            if refresh_token is not None:
                await self.run_in_executor(
                    self.auth.delete_refresh_token, refresh_token
                )

        self.clear_all_cookies()
        await self.response_success()

    def _handle_refresh_token(
        self,
    ) -> (
        tuple[Literal[HTTPStatus.BAD_REQUEST], str, bool]
        | tuple[Literal[HTTPStatus.OK], dict[str, Any], bool]
    ):
        """Handle refresh token."""
        refresh_token_cookie = self.get_secure_cookie("refresh_token")
        if refresh_token_cookie is None:
            return HTTPStatus.BAD_REQUEST, "Invalid refresh token", True

        refresh_token_cookie_value = refresh_token_cookie.decode()

        refresh_token = self.auth.get_refresh_token_from_token(
            refresh_token_cookie_value
        )

        if refresh_token is None:
            clear_cookies = not self.auth.is_recent_refresh_token_reuse(
                refresh_token_cookie_value, self.json_body["client_id"]
            )
            return HTTPStatus.BAD_REQUEST, "Invalid grant", clear_cookies

        if refresh_token.client_id != self.json_body["client_id"]:
            return HTTPStatus.BAD_REQUEST, "Invalid client_id", True

        user = self.auth.get_user(refresh_token.user_id)
        if user is None:
            return HTTPStatus.BAD_REQUEST, "Invalid user", True

        # Rotate the refresh token. The previous one is revoked atomically; a
        # stolen pre-rotation copy can no longer be exchanged for an access
        # token. Absolute session expiry is preserved by the rotation logic.
        refresh_token = self.auth.rotate_refresh_token(refresh_token)
        if refresh_token is None:
            clear_cookies = not self.auth.is_recent_refresh_token_reuse(
                refresh_token_cookie_value, self.json_body["client_id"]
            )
            return HTTPStatus.BAD_REQUEST, "Invalid grant", clear_cookies

        access_token = self.auth.generate_access_token(
            refresh_token, self.request.remote_ip
        )

        # The refresh-token cookie value changed, so all session cookies must
        # be re-issued (treated like a new session for cookie purposes).
        self.set_cookies(refresh_token, access_token, user, new_session=True)

        return (
            HTTPStatus.OK,
            token_response(
                refresh_token,
                access_token,
            ),
            False,
        )

    @require_auth
    async def auth_token(self) -> None:
        """Handle token request."""
        if self.json_body["grant_type"] == "refresh_token":
            status, response, clear_cookies = await self.run_in_executor(
                self._handle_refresh_token
            )
            if status == HTTPStatus.OK:
                await self.response_success(response=response)
                return
            if clear_cookies:
                self.clear_all_cookies()
            # Mypy doesn't understand that status is HTTPStatus.BAD_REQUEST here
            self.response_error(status, response)  # type: ignore[arg-type]
            return

        self.clear_all_cookies()
        self.response_error(
            HTTPStatus.BAD_REQUEST,
            reason="Invalid grant_type",
        )

    @require_auth
    async def auth_users(self) -> None:
        """Get all users."""
        users = await self.run_in_executor(self.auth.get_users)
        await self.response_success(
            response={"users": [user.as_dict() for user in users.values()]}
        )

    @require_auth
    async def auth_admin_change_password(self, user_id: str) -> None:
        """Change the password of a user as an admin."""
        if self.current_user and self.current_user.role != Role.ADMIN:
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason="You are not authorized to change this password",
            )
            return

        try:
            await self.run_in_executor(
                self.auth.change_password,
                user_id,
                self.json_body["new_password"],
            )
        except UserDoesNotExistError as error:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(error))
            return

        await self.response_success()

    @require_auth
    async def auth_update_user(self, user_id: str) -> None:
        """Update user details."""
        try:
            await self.run_in_executor(
                self.auth.update_user,
                user_id,
                self.json_body["name"],
                self.json_body["username"],
                Role(self.json_body["role"]),
                self.json_body["assigned_cameras"],
                self.json_body.get("permission_overrides", ...),
            )
        except UserDoesNotExistError as error:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(error))
            return
        except UserExistsError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except LastAdminUserError as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return
        except (ValueError, InvalidRoleError) as error:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(error))
            return

        await self.response_success()

    async def auth_request(self) -> None:
        """Auth request endpoint for NGINX.

        Broken since an Authorization header is required for this endpoint, which NGINX
        can't send since it is stored in local storage.
        """
        await self.response_success()

    async def auth_request_camera_token(self, camera_identifier: str) -> None:
        """Auth request endpoint for NGINX using camera token."""
        await self.response_success(response={"camera_identifier": camera_identifier})

    @require_auth
    async def auth_access_request(self) -> None:
        """Submit a public access request for admin approval."""
        try:
            result = await self.run_in_executor(
                self.auth.add_access_request,
                self.json_body["name"],
                self.json_body["username"],
                self.json_body["password"],
                self.json_body["role"],
                self.json_body.get("email") or "",
                self.json_body.get("phone") or "",
            )
        except (UserExistsError, InvalidRoleError, ValueError) as err:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
            return

        await self.response_success(
            response={
                "request": result,
                "message": "Access request submitted successfully",
            }
        )

    @require_auth
    async def auth_get_access_requests(self) -> None:
        """Get all pending access requests."""
        requests = await self.run_in_executor(self.auth.get_access_requests)
        clean_requests = [
            {k: v for k, v in req.items() if k != "password_hash"} for req in requests
        ]
        await self.response_success(response={"requests": clean_requests})

    @require_auth
    async def auth_approve_access_request(self, request_id: str) -> None:
        """Approve an access request and create the user."""
        try:
            assigned_cameras = self.json_body.get("assigned_cameras")
            role = self.json_body.get("role")
            user = await self.run_in_executor(
                self.auth.approve_access_request,
                request_id,
                assigned_cameras,
                role,
                self.json_body.get("permission_overrides"),
            )
        except UserDoesNotExistError as err:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(err))
            return
        except (UserExistsError, InvalidRoleError, ValueError) as err:
            self.response_error(HTTPStatus.BAD_REQUEST, reason=str(err))
            return

        await self.response_success(
            response={
                "user": user.as_dict(),
                "message": f"User {user.username} approved successfully",
            }
        )

    @require_auth
    async def auth_reject_access_request(self, request_id: str) -> None:
        """Reject and delete a pending access request."""
        try:
            await self.run_in_executor(self.auth.reject_access_request, request_id)
        except UserDoesNotExistError as err:
            self.response_error(HTTPStatus.NOT_FOUND, reason=str(err))
            return

        await self.response_success(
            response={"message": "Access request rejected successfully"}
        )
