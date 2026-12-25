"""Tests for multi-vendor NVR/DVR presets, probing, and bulk import API."""

from __future__ import annotations

import json
import subprocess
import tempfile
from http import HTTPStatus
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from ruamel.yaml import YAML

from tests.components.webserver.common import TestAppBaseAuth
from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.api.v1.nvr import _add_nvr_channels_to_config
from tns.components.webserver.auth import Role, User
from tns.helpers.nvr_presets import (
    NVR_BRAND_PRESETS,
    make_channel_identifier,
    probe_nvr_channels,
    render_channel_path,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def mock_storage_for_nvr_api() -> Iterator[None]:
    """Avoid PostgreSQL and tier path dependencies during API tests."""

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


def test_presets_and_render_channel_path() -> None:
    """All multi-vendor presets render valid channel URLs including zero-padding."""
    assert len(NVR_BRAND_PRESETS) >= 14
    assert render_channel_path("/Streaming/Channels/{ch}01", 3) == (
        "/Streaming/Channels/301"
    )
    assert render_channel_path("/h264Preview_{ch:02d}_main", 4) == (
        "/h264Preview_04_main"
    )
    assert render_channel_path("cam/realmonitor?channel={ch}&subtype=0", 12) == (
        "/cam/realmonitor?channel=12&subtype=0"
    )
    assert make_channel_identifier("Main Office NVR!", 2) == "main_office_nvr_ch2"


def test_probe_nvr_channels_classifies_online_auth_and_offline() -> None:
    """probe_nvr_channels distinguishes online, 401 auth error, and offline streams."""

    def _fake_run(cmd, **_kwargs):
        url = cmd[-1]
        if "channel=1" in url:
            return subprocess.CompletedProcess(
                cmd,
                0,
                stdout=json.dumps(
                    {
                        "streams": [
                            {
                                "codec_type": "video",
                                "codec_name": "h264",
                                "width": 1920,
                                "height": 1080,
                            }
                        ]
                    }
                ),
                stderr="",
            )
        if "channel=2" in url:
            return subprocess.CompletedProcess(
                cmd,
                1,
                stdout="",
                stderr=(
                    "rtsp://admin:secret@10.0.0.2:554/s: "
                    "Server returned 401 Unauthorized"
                ),
            )
        return subprocess.CompletedProcess(
            cmd,
            1,
            stdout="",
            stderr="rtsp://admin:secret@10.0.0.2:554/s: Server returned 404 Not Found",
        )

    with patch("tns.helpers.nvr_presets.subprocess.run", side_effect=_fake_run):
        res = probe_nvr_channels(
            host="10.0.0.2",
            port=554,
            stream_format="rtsp",
            path_template="/cam/realmonitor?channel={ch}&subtype=0",
            username="admin",
            password="secret",
            channels=[1, 2, 3],
        )

    assert res["online_count"] == 1
    assert res["total_probed"] == 3
    assert res["auth_failed"] is True
    by_ch = {item["channel"]: item for item in res["channels"]}
    assert by_ch[1]["status"] == "online"
    assert by_ch[1]["width"] == 1920
    assert by_ch[2]["status"] == "auth_error"
    assert "secret" not in (by_ch[2]["error"] or "")
    assert by_ch[3]["status"] == "offline"


def test_probe_nvr_channels_explicit_channel_paths_and_missing_error() -> None:
    """probe_nvr_channels probes explicit ONVIF channel_paths without path_template."""
    seen_urls: list[str] = []

    def _fake_run(cmd, **_kwargs):
        seen_urls.append(cmd[-1])
        return subprocess.CompletedProcess(
            cmd,
            0,
            stdout=json.dumps(
                {
                    "streams": [
                        {
                            "codec_type": "video",
                            "codec_name": "h264",
                            "width": 1920,
                            "height": 1080,
                        }
                    ]
                }
            ),
            stderr="",
        )

    with patch("tns.helpers.nvr_presets.subprocess.run", side_effect=_fake_run):
        res = probe_nvr_channels(
            host="10.0.0.5",
            port=554,
            stream_format="rtsp",
            path_template="",
            channel_paths={1: "/unicast/c1/s0/live", 2: "unicast/c2/s0/live"},
            username="admin",
            password="pw",
            channels=[1, 2],
        )

    assert res["online_count"] == 2
    assert set(seen_urls) == {
        "rtsp://admin:pw@10.0.0.5:554/unicast/c1/s0/live",
        "rtsp://admin:pw@10.0.0.5:554/unicast/c2/s0/live",
    }
    by_ch = {item["channel"]: item for item in res["channels"]}
    assert by_ch[1]["path"] == "/unicast/c1/s0/live"
    assert by_ch[2]["path"] == "/unicast/c2/s0/live"

    with pytest.raises(ValueError, match="Channel 2 has no explicit path"):
        probe_nvr_channels(
            host="10.0.0.5",
            port=554,
            stream_format="rtsp",
            path_template="",
            channel_paths={1: "/unicast/c1/s0/live"},
            channels=[1, 2],
        )


def test_add_nvr_channels_to_config_bulk_writes_and_skips_duplicates(tmp_path) -> None:
    """Bulk write preserves existing cameras/comments, adds substreams, skips dups."""
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text(
        "# TNS Config\nffmpeg:\n  camera:\n    hik_nvr_ch1:\n      name: Existing\n",
        encoding="utf-8",
    )

    with patch(
        "tns.components.webserver.api.v1.nvr.resolve_onvif_port",
        return_value=8899,
    ) as mock_resolve:
        result = _add_nvr_channels_to_config(
            str(cfg_path),
            {
                "nvr_name": "Hik NVR",
                "identifier_prefix": "hik_nvr",
                "brand": "hikvision",
                "host": "192.168.1.100",
                "port": 554,
                "stream_format": "rtsp",
                "path_template": "/Streaming/Channels/{ch}01",
                "substream_path_template": "/Streaming/Channels/{ch}02",
                "use_substream": True,
                "username": "admin",
                "password": "Pass@123",
                "channels": [
                    {"channel": 1, "name": "Gate"},
                    {"channel": 2, "name": "Lobby"},
                    {"channel": 3, "name": "Parking"},
                ],
                "enable_go2rtc": True,
                "motion_detector": "background_subtractor",
                "enable_yolo": False,
            },
        )

    mock_resolve.assert_called_once_with(
        "192.168.1.100",
        port="auto",
        username="admin",
        password="Pass@123",
    )
    assert result["onvif_enabled"] is True
    assert result["onvif_port"] == 8899
    assert [c["identifier"] for c in result["added"]] == ["hik_nvr_ch2", "hik_nvr_ch3"]
    assert [c["identifier"] for c in result["skipped"]] == ["hik_nvr_ch1"]

    text = cfg_path.read_text(encoding="utf-8")
    assert "# TNS Config" in text
    loaded = YAML(typ="safe").load(text)
    assert (
        loaded["ffmpeg"]["camera"]["hik_nvr_ch2"]["path"] == "/Streaming/Channels/201"
    )
    assert (
        loaded["ffmpeg"]["camera"]["hik_nvr_ch2"]["substream"]["path"]
        == "/Streaming/Channels/202"
    )
    assert loaded["go2rtc"]["streams"]["hik_nvr_ch3"] == [
        "rtsp://admin:Pass%40123@192.168.1.100:554/Streaming/Channels/301"
    ]
    assert loaded["go2rtc"]["streams"]["hik_nvr_ch3__sub"] == [
        "rtsp://admin:Pass%40123@192.168.1.100:554/Streaming/Channels/302"
    ]
    assert "hik_nvr_ch2" in loaded["nvr"]
    assert "hik_nvr_ch3" in loaded["nvr"]
    assert loaded["onvif"]["cameras"]["hik_nvr_ch2"] == {
        "port": 8899,
        "username": "admin",
        "password": "Pass@123",
    }
    assert loaded["onvif"]["cameras"]["hik_nvr_ch3"] == {
        "port": 8899,
        "username": "admin",
        "password": "Pass@123",
    }


class TestNvrAPI(TestAppBaseAuth):
    """Tornado API tests for /api/v1/nvr/presets, /probe, and /bulk."""

    def test_nvr_endpoints_require_admin_and_work(self) -> None:
        """Admin can fetch presets, probe channels, and bulk-add NVR channels."""
        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=User(
                    name="Reader",
                    username="reader",
                    password="pw",
                    role=Role.READ,
                ),
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",
                return_value=True,
            ),
        ):
            resp_forbidden = self.fetch_with_auth("/api/v1/nvr/presets", method="GET")
        assert resp_forbidden.code == HTTPStatus.FORBIDDEN

        resp_presets = self.fetch_with_auth("/api/v1/nvr/presets", method="GET")
        assert resp_presets.code == HTTPStatus.OK
        presets_body = json.loads(resp_presets.body)
        assert len(presets_body["presets"]) >= 14

        with patch(
            "tns.components.webserver.api.v1.nvr.probe_nvr_channels",
            return_value={
                "channels": [{"channel": 1, "status": "online"}],
                "online_count": 1,
                "total_probed": 1,
                "auth_failed": False,
            },
        ):
            resp_probe = self.fetch_with_auth(
                "/api/v1/nvr/probe",
                method="POST",
                body=json.dumps(
                    {
                        "host": "192.168.1.50",
                        "port": 554,
                        "path_template": "/Streaming/Channels/{ch}01",
                        "channels": [1],
                    }
                ),
            )
        assert resp_probe.code == HTTPStatus.OK
        assert json.loads(resp_probe.body)["online_count"] == 1

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.nvr.CONFIG_PATH", cfg_file),
                patch(
                    "tns.components.webserver.api.v1.nvr.reload_config"
                ) as mock_reload,
                patch(
                    "tns.components.webserver.api.v1.nvr.resolve_onvif_port",
                    return_value=8000,
                ) as mock_resolve,
            ):
                resp_bulk = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "Warehouse NVR",
                            "brand": "dahua",
                            "host": "192.168.1.50",
                            "port": 554,
                            "path_template": "/cam/realmonitor?channel={ch}&subtype=0",
                            "channels": [{"channel": 1}, {"channel": 2}],
                        }
                    ),
                )
                assert resp_bulk.code == HTTPStatus.CREATED
                bulk_data = json.loads(resp_bulk.body)
                assert len(bulk_data["added"]) == 2
                assert bulk_data["onvif_enabled"] is True
                assert bulk_data["onvif_port"] == 8000
                mock_resolve.assert_called_once()
                mock_reload.assert_called_once()

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())
            assert loaded["onvif"]["cameras"]["warehouse_nvr_ch1"] == {"port": 8000}
            assert loaded["onvif"]["cameras"]["warehouse_nvr_ch2"] == {"port": 8000}

    def test_nvr_bulk_per_channel_overrides_and_onvif_opt_out(self) -> None:
        """Supports per-channel RTSP path overrides, ONVIF opt-out, and validation."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.nvr.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.nvr.reload_config"),
            ):
                resp_override = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "HQ NVR",
                            "identifier_prefix": "hq_nvr",
                            "host": "192.168.1.60",
                            "port": 554,
                            "path_template": "/Streaming/Channels/{ch}01",
                            "substream_path_template": "/Streaming/Channels/{ch}02",
                            "use_substream": True,
                            "username": "nvr_user",
                            "password": "nvr_password",
                            "onvif_port": 8899,
                            "onvif_username": "onvif_user",
                            "onvif_password": "onvif_password",
                            "channels": [
                                {
                                    "channel": 1,
                                    "name": "Gate",
                                    "path": "onvif/ch1_main",
                                    "substream_path": "/onvif/ch1_sub",
                                },
                                {
                                    "channel": 2,
                                    "name": "Lobby",
                                },
                            ],
                        }
                    ),
                )
                assert resp_override.code == HTTPStatus.CREATED
                override_data = json.loads(resp_override.body)
                assert override_data["onvif_enabled"] is True
                assert override_data["onvif_port"] == 8899

                # enable_onvif=false skips probing and omits onvif entries.
                with patch(
                    "tns.components.webserver.api.v1.nvr.resolve_onvif_port"
                ) as mock_resolve:
                    resp_opt_out = self.fetch_with_auth(
                        "/api/v1/nvr/bulk",
                        method="POST",
                        body=json.dumps(
                            {
                                "nvr_name": "Legacy DVR",
                                "identifier_prefix": "legacy_dvr",
                                "host": "192.168.1.61",
                                "port": 554,
                                "path_template": "/ch{ch}",
                                "enable_onvif": False,
                                "channels": [
                                    {
                                        "channel": 1,
                                        "substream_path": "/onvif/legacy_sub1",
                                    }
                                ],
                            }
                        ),
                    )
                assert resp_opt_out.code == HTTPStatus.CREATED
                opt_out_data = json.loads(resp_opt_out.body)
                assert opt_out_data["onvif_enabled"] is False
                assert opt_out_data["onvif_port"] is None
                mock_resolve.assert_not_called()

                resp_bad_port = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "Bad Port NVR",
                            "host": "192.168.1.62",
                            "path_template": "/ch{ch}",
                            "onvif_port": "invalid",
                            "channels": [{"channel": 1}],
                        }
                    ),
                )
                assert resp_bad_port.code == HTTPStatus.BAD_REQUEST

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())

            assert loaded["ffmpeg"]["camera"]["hq_nvr_ch1"]["path"] == "/onvif/ch1_main"
            assert (
                loaded["ffmpeg"]["camera"]["hq_nvr_ch1"]["substream"]["path"]
                == "/onvif/ch1_sub"
            )
            assert (
                loaded["ffmpeg"]["camera"]["hq_nvr_ch2"]["path"]
                == "/Streaming/Channels/201"
            )
            assert (
                loaded["ffmpeg"]["camera"]["hq_nvr_ch2"]["substream"]["path"]
                == "/Streaming/Channels/202"
            )
            assert loaded["onvif"]["cameras"]["hq_nvr_ch1"] == {
                "port": 8899,
                "username": "onvif_user",
                "password": "onvif_password",
            }
            assert loaded["onvif"]["cameras"]["hq_nvr_ch2"] == {
                "port": 8899,
                "username": "onvif_user",
                "password": "onvif_password",
            }
            assert (
                loaded["ffmpeg"]["camera"]["legacy_dvr_ch1"]["substream"]["path"]
                == "/onvif/legacy_sub1"
            )
            assert "legacy_dvr_ch1" not in loaded["onvif"]["cameras"]

    def test_nvr_probe_and_bulk_pure_onvif_without_path_template(self) -> None:
        """Probe and bulk endpoints support pure ONVIF paths without path_template."""
        with patch(
            "tns.components.webserver.api.v1.nvr.probe_nvr_channels",
            return_value={
                "channels": [
                    {"channel": 1, "path": "/unicast/c1/s0/live", "status": "online"},
                    {"channel": 8, "path": "/unicast/c8/s0/live", "status": "online"},
                ],
                "online_count": 2,
                "total_probed": 2,
                "auth_failed": False,
            },
        ) as mock_probe:
            resp_probe_ok = self.fetch_with_auth(
                "/api/v1/nvr/probe",
                method="POST",
                body=json.dumps(
                    {
                        "host": "192.168.11.75",
                        "port": 554,
                        "channel_paths": {
                            "1": "/unicast/c1/s0/live",
                            "8": "/unicast/c8/s0/live",
                        },
                        "channels": [1, 8],
                    }
                ),
            )
        assert resp_probe_ok.code == HTTPStatus.OK
        assert json.loads(resp_probe_ok.body)["online_count"] == 2
        mock_probe.assert_called_once()
        probe_kwargs = mock_probe.call_args.kwargs
        assert probe_kwargs["path_template"] == ""
        assert probe_kwargs["channel_paths"] == {
            1: "/unicast/c1/s0/live",
            8: "/unicast/c8/s0/live",
        }

        resp_probe_incomplete = self.fetch_with_auth(
            "/api/v1/nvr/probe",
            method="POST",
            body=json.dumps(
                {
                    "host": "192.168.11.75",
                    "channel_paths": {"1": "/unicast/c1/s0/live"},
                    "channels": [1, 8],
                }
            ),
        )
        assert resp_probe_incomplete.code == HTTPStatus.BAD_REQUEST

        resp_probe_missing = self.fetch_with_auth(
            "/api/v1/nvr/probe",
            method="POST",
            body=json.dumps(
                {
                    "host": "192.168.11.75",
                    "channels": [1],
                }
            ),
        )
        assert resp_probe_missing.code == HTTPStatus.BAD_REQUEST

        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.nvr.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.nvr.reload_config"),
                patch(
                    "tns.components.webserver.api.v1.nvr.resolve_onvif_port",
                    return_value=80,
                ),
            ):
                resp_bulk_ok = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "CP NVR",
                            "identifier_prefix": "cp_nvr",
                            "host": "192.168.11.75",
                            "port": 554,
                            "onvif_port": 80,
                            "username": "admin",
                            "password": "pw",
                            "channels": [
                                {
                                    "channel": 1,
                                    "name": "TRANING ENTRY",
                                    "path": "/unicast/c1/s0/live",
                                    "substream_path": "/unicast/c1/s1/live",
                                },
                                {
                                    "channel": 8,
                                    "name": "MAIN ENTRY",
                                    "path": "/unicast/c8/s0/live",
                                    "port": 8554,
                                },
                            ],
                        }
                    ),
                )
                assert resp_bulk_ok.code == HTTPStatus.CREATED

                resp_bulk_missing_path = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "Missing Path NVR",
                            "host": "192.168.11.76",
                            "channels": [{"channel": 1, "name": "Cam 1"}],
                        }
                    ),
                )
                assert resp_bulk_missing_path.code == HTTPStatus.BAD_REQUEST

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())

            ch1_cfg = loaded["ffmpeg"]["camera"]["cp_nvr_ch1"]
            assert ch1_cfg["name"] == "TRANING ENTRY"
            assert ch1_cfg["path"] == "/unicast/c1/s0/live"
            assert ch1_cfg["port"] == 554
            assert ch1_cfg["substream"]["path"] == "/unicast/c1/s1/live"
            assert ch1_cfg["substream"]["port"] == 554

            ch8_cfg = loaded["ffmpeg"]["camera"]["cp_nvr_ch8"]
            assert ch8_cfg["name"] == "MAIN ENTRY"
            assert ch8_cfg["path"] == "/unicast/c8/s0/live"
            assert ch8_cfg["port"] == 8554
            assert "substream" not in ch8_cfg
            assert loaded["go2rtc"]["streams"]["cp_nvr_ch8"] == [
                "rtsp://admin:pw@192.168.11.75:8554/unicast/c8/s0/live"
            ]

    def test_nvr_bulk_everything_off_by_default_when_fields_omitted(self) -> None:
        """POST /api/v1/nvr/bulk with omitted options persists Everything Off."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.nvr.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.nvr.reload_config"),
                patch(
                    "tns.components.webserver.api.v1.nvr.resolve_onvif_port",
                    return_value=80,
                ),
            ):
                resp_bulk = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "Idle NVR",
                            "identifier_prefix": "idle_nvr",
                            "host": "192.168.11.90",
                            "port": 554,
                            "path_template": "/Streaming/Channels/{ch}01",
                            "channels": [{"channel": 1}, {"channel": 2}],
                        }
                    ),
                )
                assert resp_bulk.code == HTTPStatus.CREATED

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())

            assert "background_subtractor" not in loaded
            assert "mog2" not in loaded
            assert "yolo" not in loaded
            for ch_id in ("idle_nvr_ch1", "idle_nvr_ch2"):
                cam_cfg = loaded["ffmpeg"]["camera"][ch_id]
                assert cam_cfg["recorder"] == {"continuous_recording": False}
                assert ch_id in loaded["go2rtc"]["streams"]

    def test_nvr_bulk_accepts_onvif_motion_detector(self) -> None:
        """POST /api/v1/nvr/bulk accepts motion_detector='onvif' and falls back."""
        with tempfile.TemporaryDirectory() as tmp_dir:
            cfg_file = f"{tmp_dir}/config.yaml"
            with (
                patch("tns.components.webserver.api.v1.nvr.CONFIG_PATH", cfg_file),
                patch("tns.components.webserver.api.v1.nvr.reload_config"),
                patch(
                    "tns.components.webserver.api.v1.nvr.resolve_onvif_port",
                    return_value=80,
                ),
            ):
                resp_onvif = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "ONVIF Motion NVR",
                            "identifier_prefix": "onvif_nvr",
                            "host": "192.168.11.91",
                            "port": 554,
                            "path_template": "/Streaming/Channels/{ch}01",
                            "channels": [{"channel": 1}, {"channel": 2}],
                            "enable_onvif": True,
                            "motion_detector": "onvif",
                            "trigger_motion_recording": True,
                        }
                    ),
                )
                assert resp_onvif.code == HTTPStatus.CREATED

                resp_fallback = self.fetch_with_auth(
                    "/api/v1/nvr/bulk",
                    method="POST",
                    body=json.dumps(
                        {
                            "nvr_name": "Manual RTSP NVR",
                            "identifier_prefix": "rtsp_nvr",
                            "host": "192.168.11.92",
                            "port": 554,
                            "path_template": "/Streaming/Channels/{ch}01",
                            "channels": [{"channel": 1}],
                            "enable_onvif": False,
                            "motion_detector": "onvif",
                            "trigger_motion_recording": True,
                        }
                    ),
                )
                assert resp_fallback.code == HTTPStatus.CREATED

            with open(cfg_file, encoding="utf-8") as cfg_handle:
                loaded = YAML(typ="safe").load(cfg_handle.read())

            assert "onvif_nvr_ch1" in loaded["onvif"]["motion_detector"]["cameras"]
            assert "onvif_nvr_ch2" in loaded["onvif"]["motion_detector"]["cameras"]
            assert "rtsp_nvr_ch1" in loaded["mog2"]["motion_detector"]["cameras"]
