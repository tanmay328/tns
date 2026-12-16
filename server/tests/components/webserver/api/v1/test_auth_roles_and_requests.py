"""Tests for 3-tier RBAC enforcement and access-request APIs."""

from __future__ import annotations

import json
import os
import tempfile
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
from tornado.web import create_signed_value

from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.auth import (
    Auth,
    InvalidRoleError,
    Role,
    User,
    UserDoesNotExistError,
    UserExistsError,
    parse_role,
)
from tns.components.webserver.config import AuthConfig
from tns.components.webserver.download_token import DownloadToken

from tests.common import MockCamera, patch_storage_path
from tests.components.webserver.common import CLIENT_ID, TestAppBaseAuth

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tornado.httpclient import HTTPResponse

    from tests.conftest import MockTNS


@pytest.fixture(autouse=True)
def mock_storage_for_webserver() -> Iterator[None]:
    """Avoid PostgreSQL and tier path dependencies during webserver RBAC tests."""

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
    ):
        yield


class TestParseRoleAndAccessRequestsUnit:
    """Unit tests for friendly role aliases and access-request persistence."""

    def setup_method(self, vis: MockTNS) -> None:
        """Initialize isolated Auth storage for each unit test."""
        self._storage_stack = patch_storage_path()
        self._storage_stack.__enter__()
        self.vis = vis
        self.auth = Auth(vis, AuthConfig())

    def teardown_method(self) -> None:
        """Clean up temporary storage directory."""
        self._storage_stack.__exit__(None, None, None)

    def test_parse_role_canonical_and_aliases(self) -> None:
        """Canonical role strings and friendly aliases map to the 3 Role values."""
        assert parse_role("admin") == Role.ADMIN
        assert parse_role("write") == Role.WRITE
        assert parse_role("liveview_playback") == Role.WRITE
        assert parse_role("read") == Role.READ
        assert parse_role("liveview") == Role.READ
        assert parse_role(Role.WRITE) == Role.WRITE

        with pytest.raises(InvalidRoleError):
            parse_role("superadmin")

    def test_add_access_request_never_allows_admin(self) -> None:
        """Public access requests cannot specify or receive Role.ADMIN."""
        with pytest.raises(InvalidRoleError):
            self.auth.add_access_request(
                name="Evil Admin",
                username="evil_admin",
                password="secret",
                role="admin",
            )
        assert self.auth.get_access_requests() == []

    def test_access_request_persists_with_bcrypt_and_approves_to_user(self) -> None:
        """Pending requests persist across reload and approve into working users."""
        created = self.auth.add_access_request(
            name="Alice Viewer",
            username="Alice ",
            password="alice-password",
            role="liveview_playback",
            email="alice@example.com",
            phone="555-0100",
        )
        assert created["username"] == "alice"
        assert created["role"] == "write"
        assert created["status"] == "pending"
        assert "password_hash" not in created

        reloaded_auth = Auth(self.vis, AuthConfig())
        pending = reloaded_auth.get_access_requests()
        assert len(pending) == 1
        assert pending[0]["id"] == created["id"]
        assert "password_hash" not in pending[0]

        approved_user = reloaded_auth.approve_access_request(
            created["id"],
            assigned_cameras=["cam1"],
            role="liveview",
        )
        assert approved_user.role == Role.READ
        assert approved_user.assigned_cameras == ["cam1"]
        assert reloaded_auth.get_access_requests() == []
        validated = reloaded_auth.validate_user("alice", "alice-password")
        assert validated.id == approved_user.id

    def test_reject_access_request_removes_pending_entry(self) -> None:
        """Rejecting a pending request deletes it without creating a user."""
        created = self.auth.add_access_request(
            name="Bob Viewer",
            username="bob",
            password="bob-password",
            role="liveview",
        )
        self.auth.reject_access_request(created["id"])
        assert self.auth.get_access_requests() == []
        assert self.auth.get_user_by_username("bob") is None

        with pytest.raises(UserDoesNotExistError):
            self.auth.reject_access_request(created["id"])

    def test_duplicate_access_request_rejected(self) -> None:
        """Duplicate usernames against existing users or pending requests fail."""
        self.auth.add_user("Existing", "existing", "pw", Role.READ)
        with pytest.raises(UserExistsError):
            self.auth.add_access_request("Dup", "existing", "pw", "read")

        self.auth.add_access_request("Pending", "pending_user", "pw", "read")
        with pytest.raises(UserExistsError):
            self.auth.add_access_request("Pending 2", "pending_user", "pw", "write")


class TestThreeTierRBACAndAccessRequestsAPI(TestAppBaseAuth):
    """Integration tests for 3-tier RBAC routes and access-request API endpoints."""

    def setUp(self) -> None:
        """Create one user per role with real JWT/cookie credentials."""
        super().setUp()
        self.admin_user, self.admin_headers = self._create_user_with_headers(
            name="Super Admin",
            username="superadmin_user",
            role=Role.ADMIN,
        )
        self.write_user, self.write_headers = self._create_user_with_headers(
            name="Operator",
            username="playback_user",
            role=Role.WRITE,
            assigned_cameras=["cam1"],
        )
        self.read_user, self.read_headers = self._create_user_with_headers(
            name="Guard",
            username="liveonly_user",
            role=Role.READ,
            assigned_cameras=["cam1"],
        )

    def _create_user_with_headers(
        self,
        *,
        name: str,
        username: str,
        role: Role,
        assigned_cameras: list[str] | None = None,
    ) -> tuple[User, dict[str, str]]:
        """Create a real user and return Authorization + signed cookie headers."""
        user = self.webserver.auth.add_user(name, username, "secret123", role)
        if assigned_cameras is not None:
            self.webserver.auth.update_user(
                user.id, user.name, user.username, role, assigned_cameras
            )
        return user, self._headers_for_user(user)

    def _headers_for_user(self, user: User) -> dict[str, str]:
        """Issue real refresh + JWT access token headers for a user."""
        refresh_token = self.webserver.auth.generate_refresh_token(
            user.id, CLIENT_ID, "normal"
        )
        access_token = self.webserver.auth.generate_access_token(
            refresh_token, "dummy.lan"
        )
        refresh_cookie = create_signed_value(
            self._app.settings["cookie_secret"],
            "refresh_token",
            refresh_token.token,
        ).decode()
        static_cookie = create_signed_value(
            self._app.settings["cookie_secret"],
            "static_asset_key",
            refresh_token.static_asset_key,
        ).decode()
        return {
            "Authorization": f"Bearer {access_token}",
            "Cookie": (
                f"refresh_token={refresh_cookie};"
                f"user={user.id};"
                f"static_asset_key={static_cookie};"
            ),
        }

    def _fetch_as(
        self, path: str, headers: dict[str, str], **kwargs: Any
    ) -> HTTPResponse:
        """Fetch an API endpoint with explicit per-role auth headers."""
        req_headers = dict(headers)
        if extra := kwargs.pop("headers", None):
            req_headers.update(extra)
        return self.fetch(path, raise_error=False, headers=req_headers, **kwargs)

    def test_read_role_blocked_from_playback_but_can_view_live_cameras(self) -> None:
        """Role.READ gets 403 on playback/VOD/download APIs and 200 on cameras."""
        cam1 = MockCamera(vis=self.vis, identifier="cam1")
        cam1.as_dict.return_value = {"identifier": "cam1"}
        cam1.still_image_configured = False
        cam2 = MockCamera(vis=self.vis, identifier="cam2")
        cam2.as_dict.return_value = {"identifier": "cam2"}

        cameras_resp = self._fetch_as("/api/v1/cameras", self.read_headers)
        assert cameras_resp.code == 200
        cameras_body = json.loads(cameras_resp.body)
        assert list(cameras_body.keys()) == ["cam1"]

        camera_detail_resp = self._fetch_as("/api/v1/camera/cam1", self.read_headers)
        assert camera_detail_resp.code == 200

        cam1.current_frame = MagicMock()
        cam1.get_snapshot.return_value = (True, b"jpeg-bytes")
        snapshot_resp = self._fetch_as(
            "/api/v1/camera/cam1/snapshot", self.read_headers
        )
        assert snapshot_resp.code == 200
        assert snapshot_resp.body == b"jpeg-bytes"

        cam1_token_resp = self._fetch_as(
            "/api/v1/auth/request/camera_access_token/cam1", self.read_headers
        )
        assert cam1_token_resp.code == 200

        cam2_token_resp = self._fetch_as(
            "/api/v1/auth/request/camera_access_token/cam2", self.read_headers
        )
        assert cam2_token_resp.code == 404

        forbidden_gets = [
            "/api/v1/recordings",
            "/api/v1/recordings/cam1",
            "/api/v1/recordings/cam1/2026-01-01",
            "/api/v1/events/cam1?time_from=0&time_to=100",
            "/api/v1/events/cam1/amount",
            "/api/v1/timelapse",
            "/api/v1/timelapse/cam1?start=100&end=200",
            "/api/v1/timelapse/cam1/dates_of_interest",
            "/api/v1/timelapse/cam1/segment?keys=1&start_frame=0&width=2&height=2",
            "/api/v1/hls/cam1/1/index.m3u8",
            "/api/v1/hls/cam1/index.m3u8?start_timestamp=100",
            "/api/v1/hls/cam1/available_timespans?time_from=0&time_to=100",
            "/api/v1/download?token=any",
        ]
        for path in forbidden_gets:
            resp = self._fetch_as(path, self.read_headers)
            assert resp.code == 403, f"Expected 403 for Role.READ on {path}"

        delete_resp = self._fetch_as(
            "/api/v1/recordings/cam1/1", self.read_headers, method="DELETE"
        )
        assert delete_resp.code == 403

        for path, body in (
            ("/api/v1/events/amount", {"camera_identifiers": ["cam1"]}),
            ("/api/v1/events/dates_of_interest", {"camera_identifiers": ["cam1"]}),
        ):
            resp = self._fetch_as(
                path,
                self.read_headers,
                method="POST",
                body=json.dumps(body),
            )
            assert resp.code == 403, f"Expected 403 for Role.READ on POST {path}"

    def test_write_role_allows_playback_and_blocks_admin_endpoints(self) -> None:
        """Role.WRITE allows playback/VOD/download APIs and gets 403 on admin."""
        cam1 = MockCamera(
            vis=self.vis, identifier="cam1", timelapse_folder="/tmp/timelapse/cam1"
        )
        cam1.as_dict.return_value = {"identifier": "cam1"}
        cam1.recorder = MagicMock()
        cam1.recorder.get_recordings.return_value = {"2026-01-01": {}}

        rec_resp = self._fetch_as("/api/v1/recordings", self.write_headers)
        assert rec_resp.code == 200
        assert json.loads(rec_resp.body) == {"cam1": {"2026-01-01": {}}}

        with (
            patch(
                "tns.components.webserver.api.v1.events.EventsAPIHandler._motion_events",
                return_value=[],
            ),
            patch(
                "tns.components.webserver.api.v1.events.EventsAPIHandler._recording_events",
                return_value=[],
            ),
            patch(
                "tns.components.webserver.api.v1.events.EventsAPIHandler._object_event",
                return_value=[],
            ),
            patch(
                "tns.components.webserver.api.v1.events.EventsAPIHandler._post_processor_events",
                return_value=[],
            ),
        ):
            events_resp = self._fetch_as(
                "/api/v1/events/cam1?time_from=0&time_to=100", self.write_headers
            )
        assert events_resp.code == 200
        assert json.loads(events_resp.body) == {"events": []}

        with patch(
            "tns.components.webserver.api.v1.timelapse.get_timelapse_summary",
            return_value={},
        ):
            tl_resp = self._fetch_as("/api/v1/timelapse", self.write_headers)
        assert tl_resp.code == 200
        assert json.loads(tl_resp.body) == {"cameras": {}}

        with patch(
            "tns.components.webserver.api.v1.hls.get_available_timespans",
            return_value=[],
        ):
            hls_resp = self._fetch_as(
                "/api/v1/hls/cam1/available_timespans?time_from=0&time_to=100",
                self.write_headers,
            )
        assert hls_resp.code == 200
        assert json.loads(hls_resp.body) == {"timespans": []}

        with tempfile.TemporaryDirectory() as tmp_dir:
            file_path = os.path.join(tmp_dir, "clip.mp4")
            with open(file_path, "wb") as handle:
                handle.write(b"video-bytes")
            self.webserver.download_tokens["tok1"] = DownloadToken(
                filename=file_path,
                token="tok1",
                delete_after_download=False,
            )
            dl_resp = self._fetch_as("/api/v1/download?token=tok1", self.write_headers)
        assert dl_resp.code == 200
        assert dl_resp.body == b"video-bytes"

        assert self._fetch_as("/api/v1/auth/users", self.write_headers).code == 403
        assert self._fetch_as("/api/v1/components", self.write_headers).code == 403

        assert self._fetch_as("/api/v1/auth/users", self.admin_headers).code == 200
        assert self._fetch_as("/api/v1/components", self.admin_headers).code == 200

    def test_access_request_lifecycle_and_login(self) -> None:
        """Public access request, admin RBAC, approve/login, and reject flows work."""
        bad_admin_req = self.fetch(
            "/api/v1/auth/access_request",
            method="POST",
            body=json.dumps(
                {
                    "name": "Fake Admin",
                    "username": "fakeadmin",
                    "password": "pw",
                    "role": "admin",
                }
            ),
            raise_error=False,
        )
        assert bad_admin_req.code == 400

        req_resp = self.fetch(
            "/api/v1/auth/access_request",
            method="POST",
            body=json.dumps(
                {
                    "name": "Charlie Playback",
                    "username": "Charlie ",
                    "password": "charlie-secret",
                    "role": "liveview_playback",
                    "email": "charlie@example.com",
                    "phone": "+1-555-0101",
                }
            ),
            raise_error=False,
        )
        assert req_resp.code == 200
        req_body = json.loads(req_resp.body)
        req_id = req_body["request"]["id"]
        assert req_body["request"]["username"] == "charlie"
        assert req_body["request"]["role"] == "write"
        assert "password_hash" not in req_body["request"]

        # Non-admins cannot list, approve, or reject pending requests.
        assert self.fetch("/api/v1/auth/access_requests", raise_error=False).code == 401
        assert (
            self._fetch_as("/api/v1/auth/access_requests", self.read_headers).code
            == 403
        )
        assert (
            self._fetch_as("/api/v1/auth/access_requests", self.write_headers).code
            == 403
        )
        assert (
            self._fetch_as(
                f"/api/v1/auth/access_requests/{req_id}/approve",
                self.write_headers,
                method="POST",
                body=json.dumps({}),
            ).code
            == 403
        )
        assert (
            self._fetch_as(
                f"/api/v1/auth/access_requests/{req_id}/reject",
                self.read_headers,
                method="POST",
                body="",
                allow_nonstandard_methods=True,
            ).code
            == 403
        )

        # Admin lists pending requests.
        list_resp = self._fetch_as("/api/v1/auth/access_requests", self.admin_headers)
        assert list_resp.code == 200
        listed = json.loads(list_resp.body)["requests"]
        assert len(listed) == 1
        assert listed[0]["id"] == req_id
        assert "password_hash" not in listed[0]

        # Admin approves request with assigned camera.
        approve_resp = self._fetch_as(
            f"/api/v1/auth/access_requests/{req_id}/approve",
            self.admin_headers,
            method="POST",
            body=json.dumps({"role": "write", "assigned_cameras": ["cam1"]}),
        )
        assert approve_resp.code == 200
        approve_body = json.loads(approve_resp.body)
        assert approve_body["user"]["username"] == "charlie"
        assert approve_body["user"]["role"] == "write"
        assert approve_body["user"]["assigned_cameras"] == ["cam1"]
        assert "password" not in approve_body["user"]

        # Approved user can log in with the requested password and query recordings.
        login_resp = self.fetch(
            "/api/v1/auth/login",
            method="POST",
            body=json.dumps(
                {
                    "username": "charlie",
                    "password": "charlie-secret",
                    "client_id": CLIENT_ID,
                }
            ),
            raise_error=False,
        )
        assert login_resp.code == 200
        login_data = json.loads(login_resp.body)
        assert "header" in login_data
        assert "payload" in login_data

        charlie = self.webserver.auth.get_user_by_username("charlie")
        assert charlie is not None
        charlie_headers = self._headers_for_user(charlie)
        cam1 = MockCamera(vis=self.vis, identifier="cam1")
        cam1.as_dict.return_value = {"identifier": "cam1"}
        cam1.recorder = MagicMock()
        cam1.recorder.get_recordings.return_value = {}
        assert self._fetch_as("/api/v1/recordings", charlie_headers).code == 200
        assert self._fetch_as("/api/v1/auth/users", charlie_headers).code == 403

        # Reject flow removes pending request and does not allow login.
        req2_resp = self.fetch(
            "/api/v1/auth/access_request",
            method="POST",
            body=json.dumps(
                {
                    "name": "Dana Rejected",
                    "username": "dana",
                    "password": "dana-secret",
                    "role": "liveview",
                }
            ),
            raise_error=False,
        )
        assert req2_resp.code == 200
        req2_id = json.loads(req2_resp.body)["request"]["id"]

        reject_resp = self._fetch_as(
            f"/api/v1/auth/access_requests/{req2_id}/reject",
            self.admin_headers,
            method="POST",
            body="",
            allow_nonstandard_methods=True,
        )
        assert reject_resp.code == 200
        assert (
            json.loads(
                self._fetch_as("/api/v1/auth/access_requests", self.admin_headers).body
            )["requests"]
            == []
        )

        dana_login = self.fetch(
            "/api/v1/auth/login",
            method="POST",
            body=json.dumps(
                {
                    "username": "dana",
                    "password": "dana-secret",
                    "client_id": CLIENT_ID,
                }
            ),
            raise_error=False,
        )
        assert dana_login.code == 401

        # Unknown request IDs return 404.
        assert (
            self._fetch_as(
                "/api/v1/auth/access_requests/missing_id/approve",
                self.admin_headers,
                method="POST",
                body=json.dumps({}),
            ).code
            == 404
        )
        assert (
            self._fetch_as(
                "/api/v1/auth/access_requests/missing_id/reject",
                self.admin_headers,
                method="POST",
                body="",
                allow_nonstandard_methods=True,
            ).code
            == 404
        )

    def test_access_request_rate_limited(self) -> None:
        """Public POST /api/v1/auth/access_request enforces the login rate limit."""
        for index in range(10):
            resp = self.fetch(
                "/api/v1/auth/access_request",
                method="POST",
                body=json.dumps(
                    {
                        "name": f"Spammer {index}",
                        "username": f"spam{index}",
                        "password": "pw",
                        "role": "read",
                    }
                ),
                raise_error=False,
            )
            assert resp.code == 200

        throttled = self.fetch(
            "/api/v1/auth/access_request",
            method="POST",
            body=json.dumps(
                {
                    "name": "Spammer 10",
                    "username": "spam10",
                    "password": "pw",
                    "role": "read",
                }
            ),
            raise_error=False,
        )
        assert throttled.code == 429
        assert "Retry-After" in throttled.headers
