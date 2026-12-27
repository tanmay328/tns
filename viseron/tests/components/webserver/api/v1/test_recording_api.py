"""Tornado API tests for /api/v1/recording/* endpoints and camera/NVR sync."""

from __future__ import annotations

import json
import os
import tempfile
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, patch

from urllib.parse import urlencode

import pytest
from ruamel.yaml import YAML

from tests.components.webserver.common import TestAppBaseAuth

from tns import TNS
from tns.components import ComponentError, ComponentErrorSource
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.auth import Role, User
from tns.const import TEMP_DIR
from tns.exceptions import DomainNotRegisteredError
from tns.reload import ReloadResult

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tornado.httpclient import HTTPResponse

RECORDING_CONFIG_PATH_TARGET = "tns.components.webserver.api.v1.recording.CONFIG_PATH"
RECORDING_RELOAD_TARGET = "tns.components.webserver.api.v1.recording.reload_config"
CAMERAS_CONFIG_PATH_TARGET = "tns.components.webserver.api.v1.cameras.CONFIG_PATH"
CAMERAS_RELOAD_TARGET = "tns.components.webserver.api.v1.cameras.reload_config"
NVR_CONFIG_PATH_TARGET = "tns.components.webserver.api.v1.nvr.CONFIG_PATH"
NVR_RELOAD_TARGET = "tns.components.webserver.api.v1.nvr.reload_config"


@pytest.fixture(autouse=True)
def mock_storage_for_recording_api() -> Iterator[None]:
    """Avoid PostgreSQL and storage tier setup during recording API tests."""

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
        patch(
            "tns.components.webserver.api.v1.cameras.resolve_onvif_port",
            return_value=80,
        ),
        patch(
            "tns.components.webserver.api.v1.nvr.resolve_onvif_port",
            return_value=80,
        ),
    ):
        yield


class TestRecordingAPI(TestAppBaseAuth):
    """Test suite for RecordingAPIHandler and camera/NVR recording defaults sync."""

    def setUp(self) -> None:
        """Create temporary config.yaml and storage directories per test."""
        super().setUp()
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp_dir.cleanup)

        self.storage_root = os.path.join(self.tmp_dir.name, "recordings_store")
        os.makedirs(self.storage_root, exist_ok=True)
        self.alt_storage_root = os.path.join(self.tmp_dir.name, "alt_recordings")
        os.makedirs(self.alt_storage_root, exist_ok=True)

        self.config_path = os.path.join(self.tmp_dir.name, "config.yaml")
        self.initial_yaml = (
            "# TNS recording test config\n"
            "storage:\n"
            "  recorder:\n"
            "    tiers:\n"
            f"      - path: {self.storage_root}\n"
            "        events:\n"
            "          max_age:\n"
            "            days: 7\n"
            "ffmpeg:\n"
            "  camera:\n"
            "    cam_1:\n"
            "      name: Front Gate\n"
            "      host: 192.168.1.10\n"
            "      port: 554\n"
            "      path: /stream1\n"
            "      password: !secret cam_1_pass\n"
            "    cam_2:\n"
            "      name: Backyard\n"
            "      host: 192.168.1.11\n"
            "      port: 554\n"
            "      path: /stream1\n"
            "nvr:\n"
            "  cam_1:\n"
            "  cam_2:\n"
            "background_subtractor:\n"
            "  motion_detector:\n"
            "    cameras:\n"
            "      cam_1:\n"
            "        fps: 1\n"
            "        trigger_event_recording: true\n"
            "      cam_2:\n"
            "        fps: 1\n"
            "        trigger_event_recording: true\n"
        )
        with open(self.config_path, "w", encoding="utf-8") as cfg_file:
            cfg_file.write(self.initial_yaml)

        self.secrets_path = os.path.join(self.tmp_dir.name, "secrets.yaml")
        with open(self.secrets_path, "w", encoding="utf-8") as secrets_file:
            secrets_file.write("cam_1_pass: secret_pw\n")

    def _fetch_as_role(
        self,
        role: Role,
        path: str,
        *,
        assigned_cameras: list[str] | None = None,
        **kwargs: Any,
    ) -> HTTPResponse:
        """Issue an authenticated API request impersonating a specific Role."""
        user = User(
            name=f"User {role.value}",
            username=f"user_{role.value}",
            password="pw",
            role=role,
            assigned_cameras=assigned_cameras,
        )
        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=user,
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",
                return_value=True,
            ),
        ):
            return self.fetch_with_auth(path, **kwargs)

    def test_recording_endpoints_rbac(self) -> None:
        """Verify READ/WRITE/ADMIN role enforcement across /api/v1/recording/*."""
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(
                RECORDING_RELOAD_TARGET,
                return_value=ReloadResult(success=True, restart_required=False),
            ),
        ):
            # Role.READ is forbidden on every recording endpoint, including playback.
            assert (
                self._fetch_as_role(
                    Role.READ, "/api/v1/recording/settings", method="GET"
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.READ, "/api/v1/recording/directories", method="GET"
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.READ, "/api/v1/recording/playback", method="GET"
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.READ,
                    "/api/v1/recording/playback",
                    method="PUT",
                    body=json.dumps({"default_tab": "timeline"}),
                ).code
                == HTTPStatus.FORBIDDEN
            )

            # Role.WRITE can read playback summary, but cannot mutate or edit settings.
            write_pb_get = self._fetch_as_role(
                Role.WRITE, "/api/v1/recording/playback", method="GET"
            )
            assert write_pb_get.code == HTTPStatus.OK
            pb_data = json.loads(write_pb_get.body)
            assert pb_data["playback"]["default_tab"] == "events"
            assert pb_data["summary"]["camera_count"] == 2

            assert (
                self._fetch_as_role(
                    Role.WRITE,
                    "/api/v1/recording/playback",
                    method="PUT",
                    body=json.dumps({"default_tab": "timeline"}),
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.WRITE, "/api/v1/recording/settings", method="GET"
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.WRITE,
                    "/api/v1/recording/settings",
                    method="PUT",
                    body=json.dumps({"mode": "motion_only"}),
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.WRITE, "/api/v1/recording/directories", method="GET"
                ).code
                == HTTPStatus.FORBIDDEN
            )

            # Role.ADMIN succeeds across all endpoints.
            assert (
                self.fetch_with_auth("/api/v1/recording/settings", method="GET").code
                == HTTPStatus.OK
            )
            assert (
                self.fetch_with_auth("/api/v1/recording/directories", method="GET").code
                == HTTPStatus.OK
            )
            assert (
                self.fetch_with_auth("/api/v1/recording/playback", method="GET").code
                == HTTPStatus.OK
            )
            assert (
                self.fetch_with_auth(
                    "/api/v1/recording/playback",
                    method="PUT",
                    body=json.dumps({"default_playback_speed": 2}),
                ).code
                == HTTPStatus.OK
            )

    def test_directory_browser_and_safe_creation(self) -> None:
        """Browse root/subpath, create folders safely, and reject reserved/traversal."""
        sub_dir = os.path.join(self.tmp_dir.name, "browse_me")
        child_dir = os.path.join(sub_dir, "camera_archive")
        os.makedirs(child_dir, exist_ok=True)

        with patch(RECORDING_CONFIG_PATH_TARGET, self.config_path):
            root_resp = self.fetch_with_auth(
                "/api/v1/recording/directories", method="GET"
            )
            assert root_resp.code == HTTPStatus.OK
            root_data = json.loads(root_resp.body)
            assert root_data["is_root"] is True
            assert len(root_data["roots"]) >= 1
            assert any(
                qp["label"] == "Current Storage" for qp in root_data["quick_paths"]
            )

            sub_resp = self.fetch_with_auth(
                f"/api/v1/recording/directories?{urlencode({'path': sub_dir})}",
                method="GET",
            )
            assert sub_resp.code == HTTPStatus.OK
            sub_data = json.loads(sub_resp.body)
            assert sub_data["is_root"] is False
            assert sub_data["writable"] is True
            assert [d["name"] for d in sub_data["directories"]] == ["camera_archive"]

            missing_path = os.path.join(sub_dir, "missing")
            missing_resp = self.fetch_with_auth(
                f"/api/v1/recording/directories?{urlencode({'path': missing_path})}",
                method="GET",
            )
            assert missing_resp.code == HTTPStatus.NOT_FOUND

            reserved_browse = self.fetch_with_auth(
                f"/api/v1/recording/directories?{urlencode({'path': TEMP_DIR})}",
                method="GET",
            )
            assert reserved_browse.code == HTTPStatus.BAD_REQUEST

            create_resp = self.fetch_with_auth(
                "/api/v1/recording/directories/create",
                method="POST",
                body=json.dumps({"parent_path": sub_dir, "folder_name": "nvr_clips"}),
            )
            assert create_resp.code == HTTPStatus.CREATED
            created = json.loads(create_resp.body)
            assert created["created"] is True
            assert os.path.isdir(os.path.join(sub_dir, "nvr_clips"))

            traversal_resp = self.fetch_with_auth(
                "/api/v1/recording/directories/create",
                method="POST",
                body=json.dumps({"parent_path": sub_dir, "folder_name": "../escape"}),
            )
            assert traversal_resp.code == HTTPStatus.BAD_REQUEST

            reserved_create = self.fetch_with_auth(
                "/api/v1/recording/directories/create",
                method="POST",
                body=json.dumps({"parent_path": "/tmp/tns", "folder_name": "bad"}),
            )
            assert reserved_create.code == HTTPStatus.BAD_REQUEST

    def test_put_settings_storage_restart_vs_mode_hot_reload_and_validation(
        self,
    ) -> None:
        """Storage changes require restart; mode changes hot-reload; errors are 400."""
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(
                RECORDING_RELOAD_TARGET,
                return_value=ReloadResult(success=True, restart_required=False),
            ) as mock_reload,
        ):
            # Validation failure must return 400 and leave config.yaml untouched.
            bad_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"storage": {"recorder_path": "/tmp/tns"}}),
            )
            assert bad_resp.code == HTTPStatus.BAD_REQUEST
            mock_reload.assert_not_called()
            with open(self.config_path, encoding="utf-8") as cfg_file:
                assert cfg_file.read() == self.initial_yaml

            # Changing storage path updates tier 0 and sets restart_required: true.
            storage_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps(
                    {
                        "storage": {
                            "recorder_path": self.alt_storage_root,
                            "sync_snapshots_path": True,
                            "events": {"max_age_days": 14},
                        }
                    }
                ),
            )
            assert storage_resp.code == HTTPStatus.OK
            storage_body = json.loads(storage_resp.body)
            assert storage_body["success"] is True
            assert storage_body["storage_changed"] is True
            assert storage_body["restart_required"] is True
            mock_reload.assert_called_once_with(self.vis)

            with open(self.config_path, encoding="utf-8") as cfg_file:
                after_storage_text = cfg_file.read()
            assert "# TNS recording test config" in after_storage_text
            assert "!secret cam_1_pass" in after_storage_text
            loaded = YAML(typ="safe").load(
                after_storage_text.replace("!secret cam_1_pass", "secret_pw")
            )
            assert loaded["storage"]["recorder"]["tiers"][0][
                "path"
            ] == self.alt_storage_root.replace("\\", "/") or os.path.normpath(
                loaded["storage"]["recorder"]["tiers"][0]["path"]
            ) == os.path.normpath(self.alt_storage_root)
            assert (
                loaded["storage"]["recorder"]["tiers"][0]["events"]["max_age"]["days"]
                == 14
            )

            # Mode switch to ai_yolo without touching storage hot-reloads cleanly.
            mock_reload.reset_mock()
            yolo_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"mode": "ai_yolo"}),
            )
            assert yolo_resp.code == HTTPStatus.OK
            yolo_body = json.loads(yolo_resp.body)
            assert yolo_body["success"] is True
            assert yolo_body["storage_changed"] is False
            assert yolo_body["restart_required"] is False
            assert yolo_body["settings"]["mode"] == "ai_yolo"
            assert yolo_body["settings"]["cameras"]["cam_1"]["yolo"]["enabled"] is True
            mock_reload.assert_called_once_with(self.vis)

            # Switch back to motion_only hot-reloads cleanly as well.
            mock_reload.reset_mock()
            motion_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"mode": "motion_only"}),
            )
            assert motion_resp.code == HTTPStatus.OK
            motion_body = json.loads(motion_resp.body)
            assert motion_body["storage_changed"] is False
            assert motion_body["restart_required"] is False
            assert motion_body["settings"]["mode"] == "motion_only"
            assert (
                motion_body["settings"]["cameras"]["cam_1"]["motion_detector"][
                    "trigger_event_recording"
                ]
                is True
            )
            mock_reload.assert_called_once_with(self.vis)

        # Failed reload returns 400 with serialized errors.
        failed_reload = ReloadResult(
            success=False,
            restart_required=False,
            errors=[
                ComponentError(
                    source=ComponentErrorSource.VALIDATION,
                    message="Simulated reload error",
                    component_name="yolo",
                )
            ],
        )
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(RECORDING_RELOAD_TARGET, return_value=failed_reload),
        ):
            fail_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"mode": "ai_yolo"}),
            )
            assert fail_resp.code == HTTPStatus.BAD_REQUEST
            fail_body = json.loads(fail_resp.body)
            assert fail_body["success"] is False
            assert fail_body["errors"][0]["message"] == "Simulated reload error"

    def test_put_camera_recording_override_hot_reloads(self) -> None:
        """Per-camera recording override updates only target camera and hot-reloads."""
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(
                RECORDING_RELOAD_TARGET,
                return_value=ReloadResult(success=True, restart_required=False),
            ) as mock_reload,
        ):
            missing_resp = self.fetch_with_auth(
                "/api/v1/recording/cameras/nonexistent",
                method="PUT",
                body=json.dumps({"mode": "ai_yolo"}),
            )
            assert missing_resp.code == HTTPStatus.NOT_FOUND
            mock_reload.assert_not_called()

            cam_resp = self.fetch_with_auth(
                "/api/v1/recording/cameras/cam_2",
                method="PUT",
                body=json.dumps(
                    {
                        "mode": "ai_yolo",
                        "lookback": 12,
                        "idle_timeout": 25,
                    }
                ),
            )
            assert cam_resp.code == HTTPStatus.OK
            cam_body = json.loads(cam_resp.body)
            assert cam_body["success"] is True
            assert cam_body["camera_identifier"] == "cam_2"
            assert cam_body["restart_required"] is False
            assert cam_body["camera"]["mode"] == "ai_yolo"
            assert cam_body["camera"]["lookback"] == 12
            assert cam_body["camera"]["idle_timeout"] == 25
            assert cam_body["settings"]["cameras"]["cam_1"]["mode"] == "motion_only"
            mock_reload.assert_called_once_with(self.vis)

    def test_playback_settings_persist_without_reload(self) -> None:
        """PUT /recording/playback persists preferences with zero reload/restart."""
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(RECORDING_RELOAD_TARGET) as mock_reload,
        ):
            bad_speed = self.fetch_with_auth(
                "/api/v1/recording/playback",
                method="PUT",
                body=json.dumps({"default_playback_speed": True}),
            )
            assert bad_speed.code == HTTPStatus.BAD_REQUEST

            put_resp = self.fetch_with_auth(
                "/api/v1/recording/playback",
                method="PUT",
                body=json.dumps(
                    {
                        "default_tab": "timeline",
                        "default_playback_speed": 2,
                        "group_cameras": True,
                    }
                ),
            )
            assert put_resp.code == HTTPStatus.OK
            put_data = json.loads(put_resp.body)
            assert put_data["restart_required"] is False
            assert put_data["playback"]["default_tab"] == "timeline"
            assert put_data["playback"]["default_playback_speed"] == 2
            assert put_data["playback"]["group_cameras"] is True
            assert "summary" in put_data
            mock_reload.assert_not_called()

            get_resp = self.fetch_with_auth("/api/v1/recording/playback", method="GET")
            assert get_resp.code == HTTPStatus.OK
            get_data = json.loads(get_resp.body)
            assert get_data["playback"]["default_tab"] == "timeline"
            assert get_data["playback"]["default_playback_speed"] == 2
            assert get_data["summary"]["events_enabled"] is True

    def test_slow_network_settings(self) -> None:
        """Admins choose what happens on a slow network, and it applies at once."""
        path = "/api/v1/recording/slow_network"
        cameras = {
            "cam_2": MagicMock(can_record_sub_stream=False),
            "cam_1": MagicMock(can_record_sub_stream=True),
        }

        def _request(method: str = "GET", body: Any = None) -> tuple[int, Any]:
            response = self.fetch_with_auth(
                path, method=method, body=json.dumps(body) if body else None
            )
            return response.code, json.loads(response.body)

        with (
            patch.object(TNS, "get_registered_identifiers", return_value=cameras),
            patch(RECORDING_RELOAD_TARGET) as mock_reload,
        ):
            assert _request() == (
                HTTPStatus.OK,
                {
                    "action": "warn",
                    "full_quality": [],
                    "without_sub_stream": ["cam_2"],
                },
            )
            saved = {
                "action": "sub_stream",
                "full_quality": ["cam_1"],
                "without_sub_stream": ["cam_2"],
            }
            change = {"action": "sub_stream", "full_quality": ["cam_1"]}
            assert _request("PUT", change) == (HTTPStatus.OK, saved)
            assert _request() == (HTTPStatus.OK, saved)
            for wrong in (
                {"action": "delete"},
                {"full_quality": "cam_1"},
                {"full_quality": ["../cam_1"]},
                {"unknown": True},
            ):
                assert _request("PUT", wrong)[0] == HTTPStatus.BAD_REQUEST
            assert _request() == (HTTPStatus.OK, saved)
            mock_reload.assert_not_called()

            for role in (Role.READ, Role.WRITE):
                for method, body in (("GET", None), ("PUT", json.dumps(change))):
                    response = self._fetch_as_role(role, path, method=method, body=body)
                    assert response.code == HTTPStatus.FORBIDDEN

        with (
            patch.object(
                TNS,
                "get_registered_identifiers",
                side_effect=DomainNotRegisteredError("camera"),
            ),
            patch(
                "tns.components.webserver.api.v1.recording.save_slow_network_settings",
                side_effect=OSError("disk full"),
            ),
        ):
            # Without any camera
            assert _request()[1]["without_sub_stream"] == []
            code, _ = _request("PUT", {"action": "warn"})
            assert code == HTTPStatus.INTERNAL_SERVER_ERROR

    def test_post_cameras_and_nvr_bulk_sync_recording_defaults(self) -> None:
        """POST /cameras and /nvr/bulk sync recording triggers and saved defaults."""
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(CAMERAS_CONFIG_PATH_TARGET, self.config_path),
            patch(NVR_CONFIG_PATH_TARGET, self.config_path),
            patch(
                RECORDING_RELOAD_TARGET,
                return_value=ReloadResult(success=True, restart_required=False),
            ),
            patch(CAMERAS_RELOAD_TARGET),
            patch(NVR_RELOAD_TARGET),
        ):
            # Save global defaults first via PUT /recording/settings.
            save_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps(
                    {
                        "mode": "motion_only",
                        "lookback": 9,
                        "idle_timeout": 18,
                        "yolo": {
                            "model_path": "yolov8s.pt",
                            "scan_on_motion_only": False,
                            "labels": [
                                {
                                    "label": "car",
                                    "confidence": 0.65,
                                    "trigger_event_recording": True,
                                }
                            ],
                        },
                    }
                ),
            )
            assert save_resp.code == HTTPStatus.OK

            # Add motion-only camera via POST /api/v1/cameras.
            cam_resp = self.fetch_with_auth(
                "/api/v1/cameras",
                method="POST",
                body=json.dumps(
                    {
                        "identifier": "cam_motion_new",
                        "name": "Side Door",
                        "host": "192.168.1.30",
                        "port": 554,
                        "path": "/live",
                        "motion_detector": "background_subtractor",
                        "trigger_motion_recording": True,
                        "enable_yolo": False,
                    }
                ),
            )
            assert cam_resp.code == HTTPStatus.CREATED

            # Add YOLO-enabled camera via POST /api/v1/cameras.
            yolo_cam_resp = self.fetch_with_auth(
                "/api/v1/cameras",
                method="POST",
                body=json.dumps(
                    {
                        "identifier": "cam_yolo_new",
                        "name": "Driveway",
                        "host": "192.168.1.31",
                        "port": 554,
                        "path": "/live",
                        "motion_detector": "background_subtractor",
                        "enable_yolo": True,
                        "trigger_motion_recording": False,
                    }
                ),
            )
            assert yolo_cam_resp.code == HTTPStatus.CREATED

            # Bulk-add NVR channels with explicit lookback override.
            nvr_resp = self.fetch_with_auth(
                "/api/v1/nvr/bulk",
                method="POST",
                body=json.dumps(
                    {
                        "nvr_name": "Lobby NVR",
                        "identifier_prefix": "lobby_nvr",
                        "host": "192.168.1.40",
                        "port": 554,
                        "path_template": "/ch{ch}",
                        "channels": [{"channel": 1}],
                        "motion_detector": "background_subtractor",
                        "trigger_motion_recording": True,
                        "enable_yolo": False,
                        "lookback": 15,
                    }
                ),
            )
            assert nvr_resp.code == HTTPStatus.CREATED

        with open(self.config_path, encoding="utf-8") as cfg_file:
            raw_text = cfg_file.read()
        loaded = YAML(typ="safe").load(
            raw_text.replace("!secret cam_1_pass", "secret_pw")
        )

        # Motion-only camera inherits lookback/idle_timeout and trigger_event_recording.
        md_cams = loaded["background_subtractor"]["motion_detector"]["cameras"]
        assert md_cams["cam_motion_new"]["trigger_event_recording"] is True
        assert loaded["ffmpeg"]["camera"]["cam_motion_new"]["recorder"]["lookback"] == 9
        assert (
            loaded["ffmpeg"]["camera"]["cam_motion_new"]["recorder"]["idle_timeout"]
            == 18
        )

        # YOLO camera pulls saved model_path, labels, confidence, scan_on_motion_only.
        assert md_cams["cam_yolo_new"]["trigger_event_recording"] is False
        assert loaded["yolo"]["object_detector"]["model_path"] == "yolov8s.pt"
        yolo_cam_cfg = loaded["yolo"]["object_detector"]["cameras"]["cam_yolo_new"]
        assert yolo_cam_cfg["scan_on_motion_only"] is False
        assert yolo_cam_cfg["labels"][0]["label"] == "car"
        assert yolo_cam_cfg["labels"][0]["confidence"] == 0.65

        # NVR channel inherits trigger_event_recording and explicit lookback override.
        assert md_cams["lobby_nvr_ch1"]["trigger_event_recording"] is True
        assert loaded["ffmpeg"]["camera"]["lobby_nvr_ch1"]["recorder"]["lookback"] == 15
        assert (
            loaded["ffmpeg"]["camera"]["lobby_nvr_ch1"]["recorder"]["idle_timeout"]
            == 18
        )

    def test_browse_native_directory_endpoint_rbac_and_response(self) -> None:
        """POST /recording/directories/browse-native is admin-only and returns probe."""
        with patch(RECORDING_CONFIG_PATH_TARGET, self.config_path):
            assert (
                self._fetch_as_role(
                    Role.READ,
                    "/api/v1/recording/directories/browse-native",
                    method="POST",
                    body="",
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.WRITE,
                    "/api/v1/recording/directories/browse-native",
                    method="POST",
                    body="{}",
                ).code
                == HTTPStatus.FORBIDDEN
            )

            expected = {
                "supported": True,
                "cancelled": False,
                "path": self.alt_storage_root,
                "writable": True,
                "disk": {
                    "total_gb": 100.0,
                    "used_gb": 20.0,
                    "free_gb": 80.0,
                    "percent": 20.0,
                },
            }
            with patch(
                "tns.components.webserver.api.v1.recording.open_native_directory_dialog",
                return_value=expected,
            ) as mock_dialog:
                # Empty body falls back to current storage path cleanly.
                resp_empty = self.fetch_with_auth(
                    "/api/v1/recording/directories/browse-native",
                    method="POST",
                    body="",
                )
                assert resp_empty.code == HTTPStatus.OK
                assert json.loads(resp_empty.body) == expected
                mock_dialog.assert_called_once()

                # Explicit initial_dir is forwarded to the dialog helper.
                mock_dialog.reset_mock()
                resp_body = self.fetch_with_auth(
                    "/api/v1/recording/directories/browse-native",
                    method="POST",
                    body=json.dumps({"initial_dir": self.alt_storage_root}),
                )
                assert resp_body.code == HTTPStatus.OK
                mock_dialog.assert_called_once_with(self.alt_storage_root)

            # Invalid JSON returns 400.
            bad_json = self.fetch_with_auth(
                "/api/v1/recording/directories/browse-native",
                method="POST",
                body="{not-json",
            )
            assert bad_json.code == HTTPStatus.BAD_REQUEST

            # Reserved path error returns 400.
            with patch(
                "tns.components.webserver.api.v1.recording.open_native_directory_dialog",
                side_effect=ValueError("Path '/tmp' is a reserved temporary directory"),
            ):
                bad_path = self.fetch_with_auth(
                    "/api/v1/recording/directories/browse-native",
                    method="POST",
                    body="{}",
                )
                assert bad_path.code == HTTPStatus.BAD_REQUEST

    def test_open_native_directory_endpoint_rbac_and_resolution(self) -> None:
        """POST /recording/directories/open-native enforces RBAC and resolves paths."""
        cam1_segments = os.path.join(self.storage_root, "segments", "cam_1")
        os.makedirs(cam1_segments, exist_ok=True)

        with patch(RECORDING_CONFIG_PATH_TARGET, self.config_path):
            # Role.READ is forbidden.
            assert (
                self._fetch_as_role(
                    Role.READ,
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body="{}",
                ).code
                == HTTPStatus.FORBIDDEN
            )

            # Role.WRITE cannot open an unassigned camera or arbitrary path.
            assert (
                self._fetch_as_role(
                    Role.WRITE,
                    "/api/v1/recording/directories/open-native",
                    assigned_cameras=["cam_1"],
                    method="POST",
                    body=json.dumps({"camera_identifier": "cam_2"}),
                ).code
                == HTTPStatus.FORBIDDEN
            )
            assert (
                self._fetch_as_role(
                    Role.WRITE,
                    "/api/v1/recording/directories/open-native",
                    assigned_cameras=["cam_1"],
                    method="POST",
                    body=json.dumps({"path": self.alt_storage_root}),
                ).code
                == HTTPStatus.FORBIDDEN
            )

            # Invalid JSON or traversal camera_identifier returns 400.
            assert (
                self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body="{bad-json",
                ).code
                == HTTPStatus.BAD_REQUEST
            )
            assert (
                self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body=json.dumps({"camera_identifier": "../escape"}),
                ).code
                == HTTPStatus.BAD_REQUEST
            )

            with patch(
                "tns.components.webserver.api.v1.recording.open_native_directory_in_explorer",
                side_effect=lambda target: {
                    "supported": True,
                    "opened": True,
                    "path": target,
                },
            ) as mock_open:
                # Opening a folder on the server is Super Admin only, even for
                # a Live View + Playback user's own assigned camera.
                write_cam1 = self._fetch_as_role(
                    Role.WRITE,
                    "/api/v1/recording/directories/open-native",
                    assigned_cameras=["cam_1"],
                    method="POST",
                    body=json.dumps({"camera_identifier": "cam_1"}),
                )
                assert write_cam1.code == HTTPStatus.FORBIDDEN
                mock_open.assert_not_called()

                # Admin opening a camera with recordings hits segments/cam_1.
                admin_cam1 = self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body=json.dumps({"camera_identifier": "cam_1"}),
                )
                assert admin_cam1.code == HTTPStatus.OK
                assert json.loads(admin_cam1.body) == {
                    "supported": True,
                    "opened": True,
                    "path": cam1_segments,
                }
                mock_open.assert_called_once_with(cam1_segments)

                # Missing camera subfolder falls back to <recorder_path>.
                mock_open.reset_mock()
                admin_cam2 = self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body=json.dumps({"camera_identifier": "cam_2"}),
                )
                assert admin_cam2.code == HTTPStatus.OK
                assert json.loads(admin_cam2.body)["path"] == self.storage_root
                mock_open.assert_called_once_with(self.storage_root)

                # Admin opening explicit path uses that path.
                mock_open.reset_mock()
                admin_path = self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body=json.dumps({"path": self.alt_storage_root}),
                )
                assert admin_path.code == HTTPStatus.OK
                assert json.loads(admin_path.body)["path"] == self.alt_storage_root
                mock_open.assert_called_once_with(self.alt_storage_root)

                # Empty body opens configured <recorder_path>.
                mock_open.reset_mock()
                empty_resp = self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body="",
                )
                assert empty_resp.code == HTTPStatus.OK
                assert json.loads(empty_resp.body)["path"] == self.storage_root
                mock_open.assert_called_once_with(self.storage_root)

            # Reserved path error surfaces as 400.
            with patch(
                "tns.components.webserver.api.v1.recording"
                ".open_native_directory_in_explorer",
                side_effect=ValueError(
                    "Path '/tmp/tns' is a reserved temporary directory"
                ),
            ):
                reserved_resp = self.fetch_with_auth(
                    "/api/v1/recording/directories/open-native",
                    method="POST",
                    body=json.dumps({"path": "/tmp/tns"}),
                )
                assert reserved_resp.code == HTTPStatus.BAD_REQUEST

    def test_put_settings_recording_format_and_snapshots_sync(self) -> None:
        """recording_format updates codec/output_args and propagates to new cameras."""
        with (
            patch(RECORDING_CONFIG_PATH_TARGET, self.config_path),
            patch(CAMERAS_CONFIG_PATH_TARGET, self.config_path),
            patch(
                RECORDING_RELOAD_TARGET,
                return_value=ReloadResult(success=True, restart_required=False),
            ) as mock_reload,
            patch(CAMERAS_RELOAD_TARGET),
        ):
            # Invalid format rejected with 400.
            bad_fmt = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"recording_format": "mpeg2"}),
            )
            assert bad_fmt.code == HTTPStatus.BAD_REQUEST
            mock_reload.assert_not_called()

            # Set global recording_format to h265_plus (no restart needed).
            resp_fmt = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"recording_format": "h265_plus"}),
            )
            assert resp_fmt.code == HTTPStatus.OK
            fmt_body = json.loads(resp_fmt.body)
            assert fmt_body["storage_changed"] is False
            assert fmt_body["restart_required"] is False
            assert fmt_body["settings"]["recording_format"] == "h265_plus"
            assert fmt_body["settings"]["recorder"]["recording_format"] == "h265_plus"
            assert (
                fmt_body["settings"]["cameras"]["cam_1"]["recording_format"]
                == "h265_plus"
            )

            # New camera added via POST /cameras inherits h265_plus automatically.
            add_resp = self.fetch_with_auth(
                "/api/v1/cameras",
                method="POST",
                body=json.dumps(
                    {
                        "identifier": "cam_h265_new",
                        "name": "Warehouse",
                        "host": "192.168.1.99",
                        "port": 554,
                        "path": "/stream1",
                    }
                ),
            )
            assert add_resp.code == HTTPStatus.CREATED

            # Changing storage.recorder_path without snapshots_same_as_recorder syncs.
            sync_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"storage": {"recorder_path": self.alt_storage_root}}),
            )
            assert sync_resp.code == HTTPStatus.OK
            sync_body = json.loads(sync_resp.body)
            assert sync_body["storage_changed"] is True
            assert sync_body["settings"]["storage"]["sync_snapshots_path"] is True
            assert (
                sync_body["settings"]["storage"]["snapshots_same_as_recorder"] is True
            )

        with open(self.config_path, encoding="utf-8") as cfg_file:
            raw_text = cfg_file.read()
        loaded = YAML(typ="safe").load(
            raw_text.replace("!secret cam_1_pass", "secret_pw")
        )
        # Existing cameras are motion-triggered, so format update also forces
        # create_event_clip=True for disk/UI event clip parity.
        for existing_id in ("cam_1", "cam_2"):
            existing_rec = loaded["ffmpeg"]["camera"][existing_id]["recorder"]
            assert existing_rec["codec"] == "libx265"
            assert existing_rec["create_event_clip"] is True
            assert "-x265-params" in existing_rec["output_args"]

        new_rec = loaded["ffmpeg"]["camera"]["cam_h265_new"]["recorder"]
        assert new_rec["codec"] == "libx265"
        assert new_rec.get("create_event_clip") is True
        assert "-x265-params" in new_rec["output_args"]

    def test_post_cameras_and_nvr_bulk_everything_off_by_default(self) -> None:
        """Omitted options keep motion/YOLO/continuous off on fresh installs."""
        fresh_cfg = os.path.join(self.tmp_dir.name, "fresh_config.yaml")
        with open(fresh_cfg, "w", encoding="utf-8") as cfg_file:
            cfg_file.write("storage:\n  recorder:\n    tiers: []\n")

        with (
            patch(RECORDING_CONFIG_PATH_TARGET, fresh_cfg),
            patch(CAMERAS_CONFIG_PATH_TARGET, fresh_cfg),
            patch(NVR_CONFIG_PATH_TARGET, fresh_cfg),
            patch(
                RECORDING_RELOAD_TARGET,
                return_value=ReloadResult(success=True, restart_required=False),
            ),
            patch(CAMERAS_RELOAD_TARGET),
            patch(NVR_RELOAD_TARGET),
        ):
            fresh_resp = self.fetch_with_auth(
                "/api/v1/recording/settings", method="GET"
            )
            assert fresh_resp.code == HTTPStatus.OK
            fresh_data = json.loads(fresh_resp.body)
            assert fresh_data["mode"] == "off"
            assert fresh_data["recorder"]["continuous_recording"] is False
            assert fresh_data["recorder"]["create_event_clip"] is False
            assert fresh_data["motion_detector"]["engine"] == "none"
            assert fresh_data["motion_detector"]["trigger_event_recording"] is False
            assert fresh_data["yolo"]["enabled"] is False
            # Motion-gated by default; inert while YOLO is off, and every named
            # mode preset still sets its own value.
            assert fresh_data["yolo"]["scan_on_motion_only"] is True

            cam_resp = self.fetch_with_auth(
                "/api/v1/cameras",
                method="POST",
                body=json.dumps(
                    {
                        "identifier": "idle_single",
                        "name": "Idle Single",
                        "host": "192.168.1.51",
                        "port": 554,
                        "path": "/live",
                    }
                ),
            )
            assert cam_resp.code == HTTPStatus.CREATED

            nvr_resp = self.fetch_with_auth(
                "/api/v1/nvr/bulk",
                method="POST",
                body=json.dumps(
                    {
                        "nvr_name": "Idle NVR",
                        "identifier_prefix": "idle_nvr",
                        "host": "192.168.1.52",
                        "port": 554,
                        "path_template": "/ch{ch}",
                        "channels": [{"channel": 1}, {"channel": 2}],
                    }
                ),
            )
            assert nvr_resp.code == HTTPStatus.CREATED

            with open(fresh_cfg, encoding="utf-8") as cfg_file:
                loaded = YAML(typ="safe").load(cfg_file.read())

            for cam_id in ("idle_single", "idle_nvr_ch1", "idle_nvr_ch2"):
                assert (
                    loaded["ffmpeg"]["camera"][cam_id]["recorder"][
                        "continuous_recording"
                    ]
                    is False
                )
            assert "background_subtractor" not in loaded
            assert "mog2" not in loaded
            assert "yolo" not in loaded

            # Switching from motion_only to a non-motion preset clears motion engine.
            self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"mode": "motion_only"}),
            )
            off_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps({"mode": "ai_yolo"}),
            )
            assert off_resp.code == HTTPStatus.OK
            off_data = json.loads(off_resp.body)["settings"]
            assert off_data["motion_detector"]["engine"] == "none"
            assert off_data["yolo"]["enabled"] is True
            assert off_data["yolo"]["scan_on_motion_only"] is False

            # Preserve optional inference_concurrency & cpu_threads tuning knobs
            tuned_resp = self.fetch_with_auth(
                "/api/v1/recording/settings",
                method="PUT",
                body=json.dumps(
                    {
                        "yolo": {
                            "enabled": True,
                            "inference_concurrency": 2,
                            "cpu_threads": 6,
                        }
                    }
                ),
            )
            assert tuned_resp.code == HTTPStatus.OK
            tuned_data = json.loads(tuned_resp.body)["settings"]
            assert tuned_data["yolo"]["inference_concurrency"] == 2
            assert tuned_data["yolo"]["cpu_threads"] == 6

            with patch(
                "tns.components.webserver.api.v1.recording.trigger_yolo_warmup",
                return_value={
                    "status": "warming_up",
                    "model_path": "yolov8n.pt",
                    "device": "cpu",
                    "accelerator_tier": "cpu",
                    "half_precision": False,
                    "error": None,
                    "active_models": [],
                },
            ) as mock_warmup, patch(
                "tns.components.webserver.api.v1.recording.get_yolo_warmup_status",
                return_value={
                    "status": "ready",
                    "model_path": "yolov8n.pt",
                    "device": "cpu",
                    "accelerator_tier": "cpu",
                    "half_precision": False,
                    "error": None,
                    "active_models": [],
                },
            ):
                warmup_resp = self.fetch_with_auth(
                    "/api/v1/recording/yolo/warmup",
                    method="POST",
                    body=json.dumps({"model_path": "yolov8n.pt"}),
                )
                assert warmup_resp.code == HTTPStatus.OK
                assert json.loads(warmup_resp.body)["status"] == "warming_up"
                assert mock_warmup.call_count == 1
                assert mock_warmup.call_args.kwargs["inference_concurrency"] == 2
                assert mock_warmup.call_args.kwargs["cpu_threads"] == 6

                status_resp = self.fetch_with_auth("/api/v1/recording/yolo/status")
                assert status_resp.code == HTTPStatus.OK
                assert json.loads(status_resp.body)["status"] == "ready"
