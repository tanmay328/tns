"""Test the onboarding API handler."""

from __future__ import annotations

import asyncio
import json
import os
from typing import TYPE_CHECKING
from unittest.mock import patch

from tns.components.webserver.auth import Role
from tns.components.webserver.request_handler import TNSRequestHandler

from tests.components.webserver.common import CLIENT_ID, TestAppBaseAuth

if TYPE_CHECKING:
    from tornado.httpclient import HTTPResponse


def _onboarding_body(username: str) -> str:
    return json.dumps(
        {
            "client_id": CLIENT_ID,
            "name": username,
            "username": username,
            "password": "Passw0rd1",
        }
    )


class TestOnboardingAPIHandler(TestAppBaseAuth):
    """Test the OnboardingAPIHandler."""

    def test_onboarding(self):
        """Test that the first user is onboarded as admin."""
        response = self.fetch(
            "/api/v1/onboarding", method="POST", body=_onboarding_body("admin")
        )
        assert response.code == 200
        users = list(self.webserver.auth.users.values())
        assert len(users) == 1
        assert users[0].username == "admin"
        assert users[0].role == Role.ADMIN
        assert self.webserver.auth.onboarding_complete() is True

    def test_onboarding_already_completed(self):
        """Test that a second onboarding with another username is rejected."""
        response = self.fetch(
            "/api/v1/onboarding", method="POST", body=_onboarding_body("admin")
        )
        assert response.code == 200

        response = self.fetch(
            "/api/v1/onboarding", method="POST", body=_onboarding_body("attacker")
        )
        assert response.code == 403
        assert len(self.webserver.auth.users) == 1

    def test_onboarding_concurrent(self):
        """Test that concurrent onboarding requests create exactly one admin."""
        usernames = ["admin", "attacker1", "attacker2", "attacker3"]

        async def onboard_concurrently() -> list[HTTPResponse]:
            return await asyncio.gather(
                *(
                    self.http_client.fetch(
                        self.get_url("/api/v1/onboarding"),
                        method="POST",
                        body=_onboarding_body(username),
                        raise_error=False,
                    )
                    for username in usernames
                )
            )

        responses = self.io_loop.run_sync(onboard_concurrently)

        assert sorted(response.code for response in responses) == [200, 403, 403, 403]
        assert len(self.webserver.auth.users) == 1


def _remote_body(
    username: str,
    setup_code: str | None = None,
    password: str = "Passw0rd1",  # noqa: S107
) -> str:
    body = {
        "client_id": CLIENT_ID,
        "name": username,
        "username": username,
        "password": password,
    }
    if setup_code is not None:
        body["setup_code"] = setup_code
    return json.dumps(body)


class TestFirstRunSetup(TestAppBaseAuth):
    """A0: secure first run (local machine or one-time setup code)."""

    def test_local_peer_ignores_forwarded_headers(self):
        """A spoofed X-Real-Ip cannot turn a request into a local one or back."""
        response = self.fetch(
            "/api/v1/onboarding",
            method="POST",
            body=_remote_body("admin"),
            headers={"X-Real-Ip": "10.1.2.3", "X-Forwarded-For": "10.1.2.3"},
        )
        assert response.code == 200

    def test_remote_without_code_is_refused(self):
        """A LAN browser cannot create the first admin without the setup code."""
        self.webserver.auth.ensure_setup_code()
        with patch.object(TNSRequestHandler, "peer_is_local", return_value=False):
            response = self.fetch(
                "/api/v1/onboarding", method="POST", body=_remote_body("intruder")
            )
            wrong = self.fetch(
                "/api/v1/onboarding",
                method="POST",
                body=_remote_body("intruder", setup_code="AAAA-AAAA"),
            )
        assert response.code == 403
        assert wrong.code == 403
        assert not self.webserver.auth.users

    def test_remote_with_code_onboards_and_burns_code(self):
        """The right code (any case, with or without dash) works once."""
        code = self.webserver.auth.ensure_setup_code()
        assert code is not None
        typed = code.replace("-", "").lower()
        with patch.object(TNSRequestHandler, "peer_is_local", return_value=False):
            response = self.fetch(
                "/api/v1/onboarding",
                method="POST",
                body=_remote_body("admin", setup_code=typed),
            )
        assert response.code == 200
        assert not os.path.exists(self.webserver.auth.setup_code_path())
        assert self.webserver.auth.ensure_setup_code() is None

    def test_setup_code_is_stable_until_used(self):
        """Restarting before setup keeps the same code."""
        first = self.webserver.auth.ensure_setup_code()
        assert self.webserver.auth.ensure_setup_code() == first

    def test_weak_password_is_refused(self):
        """The first admin needs at least 8 characters with letters and numbers."""
        for weak in ("short1", "lettersonly", "12345678"):
            response = self.fetch(
                "/api/v1/onboarding",
                method="POST",
                body=_remote_body("admin", password=weak),
            )
            assert response.code == 400
        assert not self.webserver.auth.users

    def test_auth_enabled_reports_setup_code_need(self):
        """The login page knows whether to ask for the setup code."""
        local = json.loads(self.fetch("/api/v1/auth/enabled").body)
        assert local["enabled"] is True
        assert local["setup_code_required"] is False
        with patch.object(TNSRequestHandler, "peer_is_local", return_value=False):
            remote = json.loads(self.fetch("/api/v1/auth/enabled").body)
        assert remote["setup_code_required"] is True
