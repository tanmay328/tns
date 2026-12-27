"""Tests for /api/v1/onvif/* discovery, profile probing, and enable-all endpoints."""

from __future__ import annotations

import json
import os
import tempfile
from http import HTTPStatus
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from ruamel.yaml import YAML

from tests.components.webserver.common import TestAppBaseAuth

from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.auth import Role, User
from tns.helpers.onvif_discovery import (
    OnvifAuthError,
    OnvifConnectionError,
    OnvifDiscoveryError,
)
from tns.reload import ReloadResult

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tornado.httpclient import HTTPResponse


@pytest.fixture(autouse=True)
def mock_storage_for_onvif_api() -> Iterator[None]:
    """Avoid PostgreSQL and storage tier dependencies during ONVIF API tests."""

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


@pytest.fixture(autouse=True)
def isolate_onvif_config_path(tmp_path) -> Iterator[None]:
    """Keep handlers off the developer machine's real config.yaml.

    Discovery merges configured camera hosts into its hint list, so a box with
    cameras configured would otherwise change what discover_onvif_devices sees.
    Tests that need a config patch CONFIG_PATH themselves, which overrides this.
    """
    with (
        patch(
            "tns.components.webserver.api.v1.onvif.CONFIG_PATH",
            str(tmp_path / "config.yaml"),
        ),
        patch(
            "tns.components.webserver.api.v1.onvif._DISCOVERY_SUBNETS_PATH",
            str(tmp_path / "onvif_discovery_subnets.json"),
        ),
    ):
        yield


class TestOnvifAPI(TestAppBaseAuth):
    """Tornado API and RBAC tests for /api/v1/onvif/*."""

    def _fetch_as_role(
        self,
        role: Role,
        path: str,
        **kwargs: Any,
    ) -> HTTPResponse:
        """Issue an authenticated request impersonating a specific Role."""
        user = User(
            name=f"User {role.value}",
            username=f"user_{role.value}",
            password="pw",
            role=role,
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

    def test_onvif_endpoints_rbac(self) -> None:
        """Unauthenticated gets 401 and non-admin (READ/WRITE) gets 403."""
        endpoints = (
            ("/api/v1/onvif/discover", "{}"),
            ("/api/v1/onvif/profiles", json.dumps({"host": "192.168.1.20"})),
            ("/api/v1/onvif/enable-all", "{}"),
        )
        for path, body in endpoints:
            resp_unauth = self.fetch(path, method="POST", body=body)
            assert resp_unauth.code == HTTPStatus.UNAUTHORIZED

            for non_admin in (Role.READ, Role.WRITE):
                resp_forbidden = self._fetch_as_role(
                    non_admin, path, method="POST", body=body
                )
                assert resp_forbidden.code == HTTPStatus.FORBIDDEN

    def test_discover_endpoint_returns_devices_and_validates_input(self) -> None:
        """POST /api/v1/onvif/discover returns devices and validates payload."""
        fake_devices = [
            {
                "host": "192.168.1.20",
                "port": 8899,
                "use_https": False,
                "name": "Front Gate",
                "hardware": "IPC-HDW",
                "location": None,
                "hostname": "cam-front",
                "xaddrs": ["http://192.168.1.20:8899/onvif/device_service"],
                "scopes": [],
                "types": [],
                "services": [],
            }
        ]
        with patch(
            "tns.components.webserver.api.v1.onvif.discover_onvif_devices",
            return_value=fake_devices,
        ) as mock_discover:
            resp_empty = self.fetch_with_auth(
                "/api/v1/onvif/discover",
                method="POST",
                body="",
            )
            assert resp_empty.code == HTTPStatus.OK
            data_empty = json.loads(resp_empty.body)
            assert data_empty == {"devices": fake_devices, "count": 1}
            mock_discover.assert_called_once_with(
                timeout=4.0, interface=None, search=None
            )

            mock_discover.reset_mock()
            resp_params = self.fetch_with_auth(
                "/api/v1/onvif/discover",
                method="POST",
                body=json.dumps(
                    {
                        "timeout": 2,
                        "search": "nv",
                        "interface": "192.168.1.5",
                    }
                ),
            )
            assert resp_params.code == HTTPStatus.OK
            # The first scan's device subnet is remembered and auto-scanned next time
            mock_discover.assert_called_once_with(
                timeout=2.0,
                interface="192.168.1.5",
                search="nv",
                known_subnets=["192.168.1.0/24"],
            )

        resp_bad_timeout = self.fetch_with_auth(
            "/api/v1/onvif/discover",
            method="POST",
            body=json.dumps({"timeout": 99}),
        )
        assert resp_bad_timeout.code == HTTPStatus.BAD_REQUEST

        resp_bool_timeout = self.fetch_with_auth(
            "/api/v1/onvif/discover",
            method="POST",
            body=json.dumps({"timeout": True}),
        )
        assert resp_bool_timeout.code == HTTPStatus.BAD_REQUEST

        resp_bad_json = self.fetch_with_auth(
            "/api/v1/onvif/discover",
            method="POST",
            body="{bad",
        )
        assert resp_bad_json.code == HTTPStatus.BAD_REQUEST

        with patch(
            "tns.components.webserver.api.v1.onvif.discover_onvif_devices",
            side_effect=OnvifDiscoveryError("onvif-python missing"),
        ):
            resp_err = self.fetch_with_auth(
                "/api/v1/onvif/discover",
                method="POST",
                body="{}",
            )
            assert resp_err.code == HTTPStatus.BAD_GATEWAY
            assert json.loads(resp_err.body)["error"] == "onvif_discovery_failed"

        with patch(
            "tns.components.webserver.api.v1.onvif.discover_onvif_devices",
            return_value=[],
        ) as mock_discover_subnets:
            resp_subnets = self.fetch_with_auth(
                "/api/v1/onvif/discover",
                method="POST",
                body=json.dumps(
                    {
                        "subnets": ["192.168.11.0/24"],
                        "hint_hosts": ["192.168.11.75"],
                    }
                ),
            )
            assert resp_subnets.code == HTTPStatus.OK
            mock_discover_subnets.assert_called_once_with(
                timeout=4.0,
                interface=None,
                search=None,
                subnets=["192.168.11.0/24"],
                hint_hosts=["192.168.11.75"],
            )

        resp_oversized_subnet = self.fetch_with_auth(
            "/api/v1/onvif/discover",
            method="POST",
            body=json.dumps({"subnets": ["192.168.0.0/16"]}),
        )
        assert resp_oversized_subnet.code == HTTPStatus.BAD_REQUEST

    def test_profiles_endpoint_success_and_error_mappings(self) -> None:
        """POST /api/v1/onvif/profiles returns profiles and maps ONVIF errors."""
        probe_payload = {
            "host": "192.168.1.25",
            "resolved_port": 8899,
            "use_https": False,
            "device_info": {"manufacturer": "Hikvision", "model": "DS-2CD"},
            "ptz_supported": True,
            "profiles": [
                {
                    "token": "Profile_1",
                    "name": "mainStream",
                    "video_source_token": "vs_1",
                    "encoding": "H264",
                    "width": 1920,
                    "height": 1080,
                    "fps": 25.0,
                    "bitrate": 4096,
                    "has_ptz": True,
                    "rtsp_url": "rtsp://192.168.1.25:554/Streaming/Channels/101",
                    "rtsp_path": "/Streaming/Channels/101",
                    "rtsp_port": 554,
                }
            ],
            "channels": [
                {
                    "video_source_token": "vs_1",
                    "channel_index": 1,
                    "channel_name": "Front Gate",
                    "rtsp_port": 554,
                    "main_profile": "Profile_1",
                    "substream_profile": "Profile_2",
                    "main_path": "/Streaming/Channels/101",
                    "substream_path": "/Streaming/Channels/102",
                    "profiles": [],
                }
            ],
            "recommended_main_profile": "Profile_1",
            "recommended_substream_profile": "Profile_2",
            "recommended_main_path": "/Streaming/Channels/101",
            "recommended_substream_path": "/Streaming/Channels/102",
            "recommended_rtsp_port": 554,
        }

        with patch(
            "tns.components.webserver.api.v1.onvif.probe_onvif_profiles",
            return_value=probe_payload,
        ) as mock_probe:
            resp_ok = self.fetch_with_auth(
                "/api/v1/onvif/profiles",
                method="POST",
                body=json.dumps(
                    {
                        "host": "192.168.1.25",
                        "port": "auto",
                        "username": "admin",
                        "password": "secret_password_123",
                    }
                ),
            )
            assert resp_ok.code == HTTPStatus.OK
            data = json.loads(resp_ok.body)
            assert data["resolved_port"] == 8899
            assert data["recommended_main_path"] == "/Streaming/Channels/101"
            assert data["recommended_substream_path"] == "/Streaming/Channels/102"
            assert data["recommended_rtsp_port"] == 554
            assert len(data["profiles"]) == 1
            assert data["profiles"][0]["rtsp_port"] == 554
            assert len(data["channels"]) == 1
            assert data["channels"][0]["channel_name"] == "Front Gate"
            assert data["channels"][0]["rtsp_port"] == 554
            mock_probe.assert_called_once_with(
                host="192.168.1.25",
                port="auto",
                username="admin",
                password="secret_password_123",
                use_https=False,
                timeout=5.0,
            )

        with patch(
            "tns.components.webserver.api.v1.onvif.probe_onvif_profiles",
            side_effect=OnvifAuthError("bad auth"),
        ):
            resp_auth = self.fetch_with_auth(
                "/api/v1/onvif/profiles",
                method="POST",
                body=json.dumps(
                    {
                        "host": "192.168.1.25",
                        "username": "admin",
                        "password": "super_secret_password",
                    }
                ),
            )
            assert resp_auth.code == HTTPStatus.UNAUTHORIZED
            auth_body = json.loads(resp_auth.body)
            assert auth_body["error"] == "onvif_auth_failed"
            assert "message" in auth_body
            assert "super_secret_password" not in resp_auth.body.decode("utf-8")

        with patch(
            "tns.components.webserver.api.v1.onvif.probe_onvif_profiles",
            side_effect=OnvifConnectionError("No responsive ONVIF ports"),
        ):
            resp_conn = self.fetch_with_auth(
                "/api/v1/onvif/profiles",
                method="POST",
                body=json.dumps({"host": "192.168.1.25"}),
            )
            assert resp_conn.code == HTTPStatus.BAD_GATEWAY
            assert json.loads(resp_conn.body)["error"] == "onvif_connection_failed"

        # Invalid ports and missing/blank host return 400.
        for bad_payload in (
            {},
            {"host": "   "},
            {"host": "192.168.1.25", "port": "bad"},
            {"host": "192.168.1.25", "port": 70000},
            {"host": "192.168.1.25", "port": -1},
            {"host": "192.168.1.25", "port": True},
        ):
            resp_bad = self.fetch_with_auth(
                "/api/v1/onvif/profiles",
                method="POST",
                body=json.dumps(bad_payload),
            )
            assert resp_bad.code == HTTPStatus.BAD_REQUEST

    def test_enable_all_preserves_secrets_and_reloads_only_when_added(self) -> None:
        """POST /api/v1/onvif/enable-all adds missing cameras and reloads once."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.yaml")
            with open(cfg_path, "w", encoding="utf-8") as cfg_file:
                cfg_file.write(
                    "# Keep this comment\n"
                    "ffmpeg:\n"
                    "  camera:\n"
                    "    cam_existing:\n"
                    "      name: Existing Cam\n"
                    "      host: 192.168.1.10\n"
                    "      port: 554\n"
                    "      path: /stream1\n"
                    "      username: admin\n"
                    "      password: !secret cam_existing_pw\n"
                    "    cam_missing:\n"
                    "      name: Missing Cam\n"
                    "      host: 192.168.1.11\n"
                    "      port: 554\n"
                    "      path: /stream1\n"
                    "      username: cam_admin\n"
                    "      password: !secret cam_missing_pw\n"
                    "onvif:\n"
                    "  cameras:\n"
                    "    cam_existing:\n"
                    "      port: 8899\n"
                    "      username: custom_onvif_user\n"
                    "      password: !secret cam_existing_onvif_pw\n"
                )

            with (
                patch("tns.components.webserver.api.v1.onvif.CONFIG_PATH", cfg_path),
                patch(
                    "tns.components.webserver.api.v1.onvif.reload_config",
                    return_value=ReloadResult(success=True, restart_required=False),
                ) as mock_reload,
                patch(
                    "tns.helpers.onvif_discovery.resolve_onvif_port",
                    return_value=8000,
                ) as mock_resolve,
            ):
                resp_first = self.fetch_with_auth(
                    "/api/v1/onvif/enable-all",
                    method="POST",
                    body="",
                )
                assert resp_first.code == HTTPStatus.OK
                first_body = json.loads(resp_first.body)
                assert first_body["added"] == ["cam_missing"]
                assert first_body["skipped"] == ["cam_existing"]
                assert first_body["failed"] == []
                assert first_body["total_configured"] == 2
                assert first_body["reloaded"] is True
                mock_reload.assert_called_once()
                mock_resolve.assert_called_once()
                raw_resp = resp_first.body.decode("utf-8")
                assert "cam_missing_pw" not in raw_resp
                assert "cam_existing_onvif_pw" not in raw_resp
                assert "cam_admin" not in raw_resp

                # Verify YAML preserved comments, !secret tags, and existing entry.
                with open(cfg_path, encoding="utf-8") as cfg_file:
                    saved_text = cfg_file.read()
                assert "# Keep this comment" in saved_text
                assert "!secret cam_existing_onvif_pw" in saved_text
                assert "!secret cam_missing_pw" in saved_text
                assert "&id" not in saved_text
                assert "*id" not in saved_text

                safe_yaml = YAML(typ="safe").load(
                    saved_text.replace("!secret ", "SECRET_")
                )
                assert safe_yaml["onvif"]["cameras"]["cam_existing"] == {
                    "port": 8899,
                    "username": "custom_onvif_user",
                    "password": "SECRET_cam_existing_onvif_pw",
                }
                assert safe_yaml["onvif"]["cameras"]["cam_missing"] == {
                    "port": 8000,
                    "username": "cam_admin",
                    "password": "SECRET_cam_missing_pw",
                }

                # Second call has nothing to add -> reload_config must NOT run.
                mock_reload.reset_mock()
                resp_second = self.fetch_with_auth(
                    "/api/v1/onvif/enable-all",
                    method="POST",
                    body=json.dumps({"probe_ports": False}),
                )
                assert resp_second.code == HTTPStatus.OK
                second_body = json.loads(resp_second.body)
                assert second_body["added"] == []
                assert second_body["skipped"] == ["cam_existing", "cam_missing"]
                assert second_body["reloaded"] is False
                mock_reload.assert_not_called()

    def test_native_optimize_endpoint_rbac_and_validation(self) -> None:
        """Native optimize is admin-only and rejects bad channel numbers."""
        path = "/api/v1/onvif/encoders/optimize-substreams-native"
        body = json.dumps({"host": "10.0.0.5"})
        assert self.fetch(path, method="POST", body=body).code == (
            HTTPStatus.UNAUTHORIZED
        )
        for non_admin in (Role.READ, Role.WRITE):
            resp = self._fetch_as_role(non_admin, path, method="POST", body=body)
            assert resp.code == HTTPStatus.FORBIDDEN

        bad = self.fetch_with_auth(
            path,
            method="POST",
            body=json.dumps({"host": "10.0.0.5", "channels": [0]}),
        )
        assert bad.code == HTTPStatus.BAD_REQUEST

    def test_native_optimize_endpoint_reuses_stored_credentials(self) -> None:
        """Credentials come from the stored config; channels pass through."""
        fake_result = {
            "host": "10.0.0.5",
            "supported": True,
            "adapter": "dahua",
            "guidance": None,
            "updated_count": 2,
            "skipped_count": 0,
            "failed_count": 0,
            "results": [],
        }
        with (
            patch(
                "tns.components.webserver.api.v1.onvif."
                "resolve_device_credentials_from_config",
                return_value=("stored_user", "stored_pw", None, False),
            ),
            patch(
                "tns.components.webserver.api.v1.onvif.apply_short_gop_native",
                return_value=fake_result,
            ) as mock_apply,
        ):
            resp = self.fetch_with_auth(
                "/api/v1/onvif/encoders/optimize-substreams-native",
                method="POST",
                body=json.dumps({"host": "10.0.0.5", "channels": [1, 2]}),
            )
        assert resp.code == HTTPStatus.OK
        assert json.loads(resp.body) == fake_result
        kwargs = mock_apply.call_args.kwargs
        assert kwargs["username"] == "stored_user"
        assert kwargs["password"] == "stored_pw"
        assert kwargs["channels"] == [1, 2]
        assert kwargs["http_port"] == 80
        assert kwargs["include_bitrate"] is False

    def test_encoder_endpoints_pick_onvif_or_device_login(self) -> None:
        """ONVIF calls use the saved ONVIF login and port; vendor APIs the camera's."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_path = os.path.join(tmp_dir, "config.yaml")
            with open(cfg_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "ffmpeg:\n"
                    "  camera:\n"
                    "    lobby:\n"
                    "      host: 192.0.2.20\n"
                    "      username: webadmin\n"
                    "      password: web-secret\n"
                    "onvif:\n"
                    "  cameras:\n"
                    "    lobby:\n"
                    "      port: 8899\n"
                    "      username: onvifuser\n"
                    "      password: onvif-secret\n"
                )
            with (
                patch("tns.components.webserver.api.v1.onvif.CONFIG_PATH", cfg_path),
                patch(
                    "tns.components.webserver.api.v1.onvif.get_onvif_encoder_configs",
                    return_value={"encoders": []},
                ) as mock_get,
                patch(
                    "tns.components.webserver.api.v1.onvif.apply_short_gop_native",
                    return_value={"supported": True, "results": []},
                ) as mock_native,
            ):
                get_resp = self.fetch_with_auth(
                    "/api/v1/onvif/encoders",
                    method="POST",
                    body=json.dumps({"host": "192.0.2.20"}),
                )
                native_resp = self.fetch_with_auth(
                    "/api/v1/onvif/encoders/optimize-substreams-native",
                    method="POST",
                    body=json.dumps({"host": "192.0.2.20"}),
                )
        assert get_resp.code == HTTPStatus.OK
        get_kwargs = mock_get.call_args.kwargs
        assert get_kwargs["username"] == "onvifuser"
        assert get_kwargs["password"] == "onvif-secret"
        assert get_kwargs["port"] == 8899
        assert native_resp.code == HTTPStatus.OK
        native_kwargs = mock_native.call_args.kwargs
        assert native_kwargs["username"] == "webadmin"
        assert native_kwargs["password"] == "web-secret"

    def test_native_optimize_endpoint_never_500s_on_device_fault(self) -> None:
        """A device exception maps to a structured 502, not a server error."""
        with (
            patch(
                "tns.components.webserver.api.v1.onvif."
                "resolve_device_credentials_from_config",
                return_value=("", "", None, False),
            ),
            patch(
                "tns.components.webserver.api.v1.onvif.apply_short_gop_native",
                side_effect=RuntimeError("boom"),
            ),
        ):
            resp = self.fetch_with_auth(
                "/api/v1/onvif/encoders/optimize-substreams-native",
                method="POST",
                body=json.dumps({"host": "10.0.0.5"}),
            )
        assert resp.code == HTTPStatus.BAD_GATEWAY
        assert json.loads(resp.body)["error"] == "native_control_failed"

    def test_devices_endpoint_tags_topology_role(self) -> None:
        """/onvif/devices tags each grouped host as nvr or standalone."""
        with patch(
            "tns.components.webserver.api.v1.onvif.detect_topology",
            return_value=[
                {"host": "10.0.0.5", "camera_count": 4, "role": "nvr"},
                {"host": "10.0.0.9", "camera_count": 1, "role": "standalone"},
            ],
        ):
            resp = self.fetch_with_auth("/api/v1/onvif/devices", method="GET")
        assert resp.code == HTTPStatus.OK
        data = json.loads(resp.body)
        assert data["count"] == 2
        assert [d["role"] for d in data["devices"]] == ["nvr", "standalone"]
