"""Onboarding API Handlers."""

from __future__ import annotations

import logging
from http import HTTPStatus

import voluptuous as vol

from tns.components.webserver.api.handlers import BaseAPIHandler, require_auth
from tns.components.webserver.auth import (
    OnboardingCompleteError,
    password_problem,
    token_response,
)

LOGGER = logging.getLogger(__name__)


class OnboardingAPIHandler(BaseAPIHandler):
    """Handler for API calls related to one-time onboarding."""

    routes = [
        {
            "requires_auth": False,
            "path_pattern": r"/onboarding",
            "supported_methods": ["POST"],
            "method": "onboarding",
            "rate_limit": "onboarding",
            "json_body_schema": vol.Schema(
                {
                    vol.Required("client_id"): str,
                    vol.Required("name"): str,
                    vol.Required("username"): str,
                    vol.Required("password"): str,
                    vol.Optional("setup_code", default=None): vol.Maybe(str),
                }
            ),
        },
    ]

    @require_auth
    async def onboarding(self) -> None:
        """Onboard the first user."""
        if not self.peer_is_local() and not await self.run_in_executor(
            self.auth.setup_code_matches, self.json_body["setup_code"]
        ):
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason=(
                    "Finish setup on the TNS computer, or enter the setup code shown"
                    " in the TNS console and log."
                ),
            )
            return
        if problem := password_problem(self.json_body["password"]):
            self.response_error(HTTPStatus.BAD_REQUEST, reason=problem)
            return
        try:
            user = await self.run_in_executor(
                self.auth.onboard_user,
                self.json_body["name"],
                self.json_body["username"],
                self.json_body["password"],
            )
        except OnboardingCompleteError:
            self.response_error(
                HTTPStatus.FORBIDDEN,
                reason="Onboarding has already been completed",
            )
            return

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
