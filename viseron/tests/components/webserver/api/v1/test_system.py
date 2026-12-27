"""Test the System API handler."""

from __future__ import annotations

import asyncio
from collections import namedtuple
import json
import os
import socket
import tempfile
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, PropertyMock, patch

import pytest

from tns import TNS
from tns.components.storage.const import get_pg_port
from tns.components.ffmpeg.hwaccel_probe import (
    reset_global_hwaccel_state,
    trigger_global_hwaccel_fallback,
)
from tns.components.go2rtc.const import COMPONENT as GO2RTC_COMPONENT
from tns.components.storage import Storage
from tns.components.storage.const import (
    COMPONENT as STORAGE_COMPONENT,
    ENV_POSTGRES_DATABASE_URL,
)
from tns.components.webserver.api.v1 import system
from tns.components.webserver.auth import Role, User
from tns.const import LOADED
from tns.domain_registry import DomainState
from tns.domains.camera.const import DOMAIN as CAMERA_DOMAIN
from tns.domains.camera.stream_health import DATA_STREAM_HEALTH, StreamHealthMonitor
from tns.domains.motion_detector.const import DOMAIN as MOTION_DETECTOR_DOMAIN
from tns.helpers.stream_health import (
    CameraQualityTracker,
    Cause,
    Diagnosis,
    Quality,
    QualitySnapshot,
)

from tests.common import MockCamera
from tests.components.webserver.common import TestAppBaseAuth

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.mark.parametrize("wait", [False, True])
def test_go2rtc_is_asked_without_loading_certificates(wait: bool) -> None:
    """That takes up to a second, and the web server does nothing else meanwhile."""
    with (
        patch("ssl.create_default_context", side_effect=AssertionError),
        socket.socket() as closed,
    ):
        closed.bind(("127.0.0.1", 0))
        port = closed.getsockname()[1]
        streams, error = (
            system._fetch_go2rtc_streams_sync(port, 0.5)
            if wait
            else asyncio.run(system._fetch_go2rtc_streams(port, 0.5))
        )
    assert streams is None
    assert error is not None


@pytest.fixture(autouse=True)
def mock_storage_for_webserver() -> Iterator[None]:
    """Avoid PostgreSQL, tier paths and AI libraries during system API tests."""

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        storage.tiers = None
        storage.config = None
        storage._postgres_manager = None
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
        # Loading the libraries for the first time can outlast a request
        patch.object(
            system,
            "get_yolo_accelerator_info",
            return_value={
                "ai_accelerator": "cpu",
                "cuda_available": False,
                "openvino_available": False,
            },
        ),
    ):
        yield


class TestSystemApiHandler(TestAppBaseAuth):
    """Test the SystemAPIHandler."""

    def _fetch_as_role(
        self, path: str, role: Role, assigned_cameras: list[str] | None = None
    ):
        """Perform an authenticated request impersonating a specific Role."""
        with (
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.current_user",
                new_callable=PropertyMock,
                return_value=User(
                    name=f"Test {role.value}",
                    username=f"test_{role.value}",
                    password="test",
                    role=role,
                    assigned_cameras=assigned_cameras,
                ),
            ),
            patch(
                "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",
                return_value=True,
            ),
        ):
            return self.fetch_with_auth(path, method="GET")

    def test_get_dispatched_events_admin(self):
        """Test getting dispatched events as admin."""
        with patch(
            "tns.TNS.dispatched_events",
            new_callable=PropertyMock,
            return_value=["event1", "event2"],
        ):
            response = self.fetch_with_auth("/api/v1/system/dispatched_events")
            assert response.code == 200
            data = json.loads(response.body)
            assert data == {"events": ["event1", "event2"]}

    def test_get_dispatched_events_non_admin(self):
        """Test getting dispatched events as non-admin."""
        response = self._fetch_as_role("/api/v1/system/dispatched_events", Role.READ)
        assert response.code == 403

    def test_get_health_requires_admin_rbac(self):
        """Verify /system/health and /health enforce authentication and admin RBAC."""
        for path in ("/api/v1/system/health", "/api/v1/health"):
            unauth = self.fetch(path, raise_error=False)
            assert unauth.code == 401

            read_resp = self._fetch_as_role(path, Role.READ)
            assert read_resp.code == 403

            write_resp = self._fetch_as_role(path, Role.WRITE)
            assert write_resp.code == 403

    def test_get_system_health_native_services_and_schema(self):
        """Verify native TNS services, host vitals, and storage telemetry schema."""
        self.webserver._port = 8899
        fake_usage = namedtuple("DiskUsage", "total used free percent")(
            100 * 1024**3, 50 * 1024**3, 50 * 1024**3, 50.0
        )
        with (
            patch(
                "tns.components.webserver.api.v1.system._check_tcp_port",
                return_value=(True, 1.25),
            ) as mock_tcp,
            patch(
                "tns.components.webserver.api.v1.system.psutil.disk_usage",
                return_value=fake_usage,
            ),
        ):
            response = self.fetch_with_auth("/api/v1/system/health", method="GET")

        assert response.code == 200
        data = json.loads(response.body)

        assert data["status"] == "healthy"
        assert isinstance(data["timestamp"], (int, float))

        host = data["host"]
        assert isinstance(host["cpu_percent"], (int, float))
        assert host["cpu_count"] >= 1
        assert host["uptime_seconds"] >= 0
        assert host["process_uptime_seconds"] >= 0
        memory = host["memory"]
        for key in ("total_gb", "used_gb", "available_gb", "free_gb", "percent"):
            assert key in memory

        storage = data["storage"]
        for key in (
            "path",
            "drive",
            "total_gb",
            "used_gb",
            "free_gb",
            "percent",
            "status",
        ):
            assert key in storage

        services = data["services"]
        assert set(services.keys()) == {"webserver", "go2rtc", "postgresql"}
        assert "gateway" not in services
        assert "viseron" not in services

        assert services["webserver"]["name"] == "TNS Web Server"
        assert services["webserver"]["port"] == 8899
        assert services["webserver"]["status"] == "online"
        assert services["webserver"]["online"] is True
        assert services["webserver"]["latency_ms"] == 1.25

        assert services["go2rtc"]["name"] == "go2rtc Streamer"
        assert services["go2rtc"]["status"] == "not_configured"
        assert services["go2rtc"]["online"] is False
        assert services["go2rtc"]["configured"] is False

        assert services["postgresql"]["name"] == "PostgreSQL"
        assert services["postgresql"]["status"] == "online"
        assert services["postgresql"]["online"] is True

        probed_ports = {call.args[0] for call in mock_tcp.call_args_list}
        assert 8899 in probed_ports
        assert get_pg_port() in probed_ports

    def test_get_system_health_storage_tier_external_pg_and_offline_probe(self):
        """Verify tier path, external POSTGRES_DATABASE_URL, and offline probe."""
        with tempfile.TemporaryDirectory() as tier_dir:
            storage_mock = self.vis.data[STORAGE_COMPONENT]
            storage_mock.tiers = [MagicMock(path=tier_dir)]

            def _selective_tcp(
                port: int,
                host: str = "127.0.0.1",
                timeout: float = 0.2,  # noqa: ARG001
            ) -> tuple[bool, float | None]:
                if host == "db.internal" and port == 5439:
                    return False, None
                return True, 0.8

            fake_usage = namedtuple("DiskUsage", "total used free percent")(
                100 * 1024**3, 50 * 1024**3, 50 * 1024**3, 50.0
            )
            with (
                patch.dict(
                    os.environ,
                    {
                        ENV_POSTGRES_DATABASE_URL: (
                            "postgresql://tns:secret@db.internal:5439/tns"
                        )
                    },
                ),
                patch(
                    "tns.components.webserver.api.v1.system._check_tcp_port",
                    side_effect=_selective_tcp,
                ),
                patch(
                    "tns.components.webserver.api.v1.system.psutil.disk_usage",
                    return_value=fake_usage,
                ),
            ):
                response = self.fetch_with_auth("/api/v1/system/health", method="GET")

            assert response.code == 200
            data = json.loads(response.body)
            assert data["status"] == "degraded"
            assert os.path.normcase(data["storage"]["path"]) == os.path.normcase(
                os.path.abspath(tier_dir)
            )
            pg = data["services"]["postgresql"]
            assert pg["host"] == "db.internal"
            assert pg["port"] == 5439
            assert pg["external"] is True
            assert pg["status"] == "offline"
            assert pg["online"] is False

    def test_recording_quality_for_every_user(self):
        """Users see lost video of their own cameras, and never an address."""
        path = "/api/v1/system/recording_quality"
        assert self.fetch(path, raise_error=False).code == 401

        response = self._fetch_as_role(path, Role.READ)
        assert response.code == 200
        assert json.loads(response.body) == {
            "judged": 0,
            "poor": [],
            "not_saved": [],
            "on_sub_stream": [],
            "reconnecting": [],
            "late": [],
            "cause": None,
        }

        monitor = StreamHealthMonitor(self.vis)
        self.vis.data[DATA_STREAM_HEALTH] = monitor
        for identifier in ("cam_a", "cam_b"):
            tracker = CameraQualityTracker(0)
            tracker._snapshot = QualitySnapshot(Quality.POOR)
            monitor._trackers[identifier] = tracker
        monitor._diagnosis = Diagnosis(
            Cause.NETWORK,
            ("cam_a", "cam_b"),
            ("10.0.0.10", "10.0.0.11"),
            ("cam_a",),
        )

        response = self._fetch_as_role(path, Role.READ, assigned_cameras=["cam_b"])
        assert json.loads(response.body) == {
            "judged": 1,
            "poor": ["cam_b"],
            "not_saved": [],
            "on_sub_stream": [],
            "reconnecting": [],
            "late": [],
            "cause": "network",
        }
        assert b"10.0.0" not in self._fetch_as_role(path, Role.READ).body

        health = system._assemble_system_health(
            self.vis,
            {
                "host": {},
                "storage": {"status": "healthy"},
                "services": {},
                "hardware": {"x": 1},
                "now": 1.0,
            },
            {"cam_a": None},
        )
        assert health["recording_quality"]["hosts"] == ["10.0.0.10", "10.0.0.11"]
        assert health["cameras"][0]["recording_quality"] == "poor"

    def test_get_health_alias_and_camera_go2rtc_telemetry(self):
        """Verify /api/v1/health alias and camera + go2rtc producer telemetry."""
        go2rtc_mock = MagicMock()
        go2rtc_mock.configured_cameras.return_value = ["cam_live"]
        self.vis.data[GO2RTC_COMPONENT] = go2rtc_mock
        self.vis.data[LOADED][GO2RTC_COMPONENT] = go2rtc_mock

        cam_live = MockCamera(
            vis=self.vis,
            identifier="cam_live",
            resolution=(1920, 1080),
            output_fps=25,
            connected=True,
            is_on=True,
            is_recording=True,
            live_stream_available=True,
            config={"name": "Front Gate", "host": "10.0.0.10"},
        )
        cam_live.name = "Front Gate"
        assert cam_live.identifier == "cam_live"

        self.vis.domain_registry.register(
            component_name="ffmpeg",
            component_path="tns.components.ffmpeg",
            domain=CAMERA_DOMAIN,
            identifier="cam_down",
            config={"name": "Backyard", "protocol": "rtsp"},
        )
        self.vis.domain_registry.set_state(
            domain=CAMERA_DOMAIN,
            identifier="cam_down",
            state=DomainState.RETRYING,
            error="Connection refused",
        )

        go2rtc_streams: dict[str, Any] = {
            "cam_live": {
                "producers": [
                    {
                        "format_name": "rtsp",
                        "bytes_recv": 4096,
                        "receivers": [{"codec": {"codec_name": "H264"}}],
                    }
                ],
                "consumers": [{"id": "webrtc-1"}],
            }
        }

        fake_usage = namedtuple("DiskUsage", "total used free percent")(
            100 * 1024**3, 50 * 1024**3, 50 * 1024**3, 50.0
        )
        with (
            patch(
                "tns.components.webserver.api.v1.system._check_tcp_port",
                return_value=(True, 1.1),
            ),
            patch(
                "tns.components.webserver.api.v1.system._fetch_go2rtc_streams",
                new=AsyncMock(return_value=(go2rtc_streams, None)),
            ),
            patch(
                "tns.components.webserver.api.v1.system.psutil.disk_usage",
                return_value=fake_usage,
            ),
        ):
            response = self.fetch_with_auth("/api/v1/health", method="GET")

        assert response.code == 200
        data = json.loads(response.body)

        assert data["status"] == "healthy"
        assert data["services"]["go2rtc"]["status"] == "online"
        assert data["services"]["go2rtc"]["online"] is True

        summary = data["camera_summary"]
        assert summary["total"] == 2
        assert summary["online"] == 1
        assert summary["offline"] == 0
        assert summary["degraded"] == 1
        assert summary["reconnecting"] == 1
        assert summary["total_consumers"] == 1
        assert summary["go2rtc_reachable"] is True

        by_id = {cam["identifier"]: cam for cam in data["cameras"]}
        assert by_id["cam_live"]["name"] == "Front Gate"
        assert by_id["cam_live"]["status"] == "online"
        assert by_id["cam_live"]["connected"] is True
        assert by_id["cam_live"]["fps"] == 25.0
        assert by_id["cam_live"]["width"] == 1920
        assert by_id["cam_live"]["height"] == 1080
        assert by_id["cam_live"]["codec"] == "H264"
        assert by_id["cam_live"]["active_producers"] == 1
        assert by_id["cam_live"]["consumers"] == 1
        assert by_id["cam_live"]["active_consumers"] == 1
        assert by_id["cam_live"]["is_recording"] is True

        assert by_id["cam_down"]["name"] == "Backyard"
        assert by_id["cam_down"]["status"] == "degraded"
        assert by_id["cam_down"]["reconnecting"] is True
        assert by_id["cam_down"]["error"] == "Connection refused"

    def test_get_system_health_exposes_view_first_idle_per_camera(self):
        """Verify /api/v1/system/health exposes view_first_idle per camera."""
        go2rtc_mock = MagicMock()
        go2rtc_mock.configured_cameras.return_value = ["cam_idle", "cam_active"]
        self.vis.data[GO2RTC_COMPONENT] = go2rtc_mock
        self.vis.data[LOADED][GO2RTC_COMPONENT] = go2rtc_mock

        cam_idle = MockCamera(
            vis=self.vis,
            identifier="cam_idle",
            resolution=(1920, 1080),
            output_fps=1,
            connected=True,
            is_on=True,
            is_recording=False,
            view_first_idle=True,
            live_stream_available=True,
            config={"name": "Lobby Live Only", "host": "10.0.0.20"},
        )
        cam_idle.name = "Lobby Live Only"

        cam_active = MockCamera(
            vis=self.vis,
            identifier="cam_active",
            resolution=(1920, 1080),
            output_fps=5,
            connected=True,
            is_on=True,
            is_recording=True,
            view_first_idle=False,
            live_stream_available=True,
            config={"name": "Gate Recording", "host": "10.0.0.21"},
        )
        cam_active.name = "Gate Recording"

        go2rtc_streams: dict[str, Any] = {
            "cam_idle": {
                "producers": [{"url": "rtsp://10.0.0.20:554/stream1"}],
                "consumers": [],
            },
            "cam_idle__sub": {
                "producers": [
                    {
                        "url": "rtsp://10.0.0.20:554/stream2",
                        "bytes_recv": 4096,
                        "medias": ["video, recvonly, H264"],
                    }
                ],
                "consumers": [{"remote_addr": "127.0.0.1"}],
            },
            "cam_active": {"producers": [{"format_name": "rtsp"}], "consumers": []},
        }
        fake_usage = namedtuple("DiskUsage", "total used free percent")(
            100 * 1024**3, 50 * 1024**3, 50 * 1024**3, 50.0
        )
        with (
            patch(
                "tns.components.webserver.api.v1.system._check_tcp_port",
                return_value=(True, 1.0),
            ),
            patch(
                "tns.components.webserver.api.v1.system._fetch_go2rtc_streams",
                new=AsyncMock(return_value=(go2rtc_streams, None)),
            ),
            patch(
                "tns.components.webserver.api.v1.system.psutil.disk_usage",
                return_value=fake_usage,
            ),
        ):
            response = self.fetch_with_auth("/api/v1/system/health", method="GET")

        assert response.code == 200
        data = json.loads(response.body)
        by_id = {cam["identifier"]: cam for cam in data["cameras"]}
        assert "cam_idle__sub" not in by_id
        assert data["camera_summary"]["total"] == 2
        assert by_id["cam_idle"]["status"] == "online"
        assert by_id["cam_idle"]["view_first_idle"] is True
        assert by_id["cam_idle"]["consumers"] == 1
        assert by_id["cam_idle"]["bytes_recv"] == 4096
        assert by_id["cam_active"]["status"] == "online"
        assert by_id["cam_active"]["view_first_idle"] is False

    def test_get_system_health_hardware_and_camera_runtime_telemetry(self):
        """Verify hardware decode, AI accelerator, and per-camera motion telemetry."""
        MockCamera(
            vis=self.vis,
            identifier="cam_hw",
            connected=True,
            is_on=True,
            decode_mode="hw:d3d11va",
            config={"name": "Cam HW", "host": "10.0.0.30"},
        )
        MockCamera(
            vis=self.vis,
            identifier="cam_fb",
            connected=True,
            is_on=True,
            decode_mode="cpu_fallback",
            config={"name": "Cam FB", "host": "10.0.0.31"},
        )
        MockCamera(
            vis=self.vis,
            identifier="cam_idle",
            connected=True,
            is_on=True,
            decode_mode="idle",
            config={"name": "Cam Idle", "host": "10.0.0.32"},
        )

        self.vis.domain_registry.register(
            component_name="onvif",
            component_path="tns.components.onvif",
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_hw",
            config={},
        )
        self.vis.domain_registry.set_state(
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_hw",
            state=DomainState.LOADED,
            instance=MagicMock(active_motion_backend="onvif"),
        )
        self.vis.domain_registry.register(
            component_name="onvif",
            component_path="tns.components.onvif",
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_fb",
            config={},
        )
        self.vis.domain_registry.set_state(
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_fb",
            state=DomainState.LOADED,
            instance=MagicMock(active_motion_backend="mog2_fallback"),
        )

        fake_usage = namedtuple("DiskUsage", "total used free percent")(
            100 * 1024**3, 50 * 1024**3, 50 * 1024**3, 50.0
        )
        fake_yolo_info = {
            "ai_accelerator": "cuda",
            "cuda_available": True,
            "openvino_available": False,
        }

        reset_global_hwaccel_state()
        try:
            with (
                patch(
                    "tns.components.webserver.api.v1.system._check_tcp_port",
                    return_value=(True, 1.0),
                ),
                patch(
                    "tns.components.webserver.api.v1.system.psutil.disk_usage",
                    return_value=fake_usage,
                ),
                patch(
                    "tns.components.webserver.api.v1.system.get_yolo_accelerator_info",
                    return_value=fake_yolo_info,
                ),
            ):
                resp1 = self.fetch_with_auth("/api/v1/system/health", method="GET")
                assert resp1.code == 200
                data1 = json.loads(resp1.body)

                hw1 = data1["hardware"]
                assert hw1["hwaccel_backend"] == "d3d11va"
                assert hw1["global_hwaccel_fallback"] is False
                assert hw1["global_hwaccel_fallback_reason"] is None
                assert hw1["ai_accelerator"] == "cuda"
                assert hw1["cuda_available"] is True
                assert hw1["openvino_available"] is False
                assert hw1["active_frame_readers"] == 2

                by_id = {cam["identifier"]: cam for cam in data1["cameras"]}
                assert by_id["cam_hw"]["decode_mode"] == "hw:d3d11va"
                assert by_id["cam_hw"]["motion_backend"] == "onvif"
                assert by_id["cam_fb"]["decode_mode"] == "cpu_fallback"
                assert by_id["cam_fb"]["motion_backend"] == "mog2_fallback"
                assert by_id["cam_idle"]["decode_mode"] == "idle"
                assert by_id["cam_idle"]["motion_backend"] == "none"

                trigger_global_hwaccel_fallback(
                    "cam_hw", "d3d11va", "DXVA init failed"
                )
                resp2 = self.fetch_with_auth("/api/v1/system/health", method="GET")
                assert resp2.code == 200
                data2 = json.loads(resp2.body)
                hw2 = data2["hardware"]
                assert hw2["global_hwaccel_fallback"] is True
                assert hw2["global_hwaccel_fallback_reason"] == "DXVA init failed"
                assert hw2["hwaccel_backend"] == "cpu"
        finally:
            reset_global_hwaccel_state()

    def test_get_health_recording_only_openvino_and_motion_backends(self):
        """Verify recording_only exclusions, OpenVINO telemetry, and /health alias."""
        MockCamera(
            vis=self.vis,
            identifier="cam_rec_only",
            connected=True,
            is_on=True,
            is_recording=True,
            decode_mode="recording_only",
            config={"name": "Cam Rec Only", "host": "10.0.0.40"},
        )
        MockCamera(
            vis=self.vis,
            identifier="cam_mog2",
            connected=True,
            is_on=True,
            decode_mode="hw:vaapi",
            config={"name": "Cam MOG2", "host": "10.0.0.41"},
        )
        MockCamera(
            vis=self.vis,
            identifier="cam_unsup",
            connected=True,
            is_on=True,
            decode_mode="idle",
            config={"name": "Cam Unsup", "host": "10.0.0.42"},
        )

        self.vis.domain_registry.register(
            component_name="mog2",
            component_path="tns.components.mog2",
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_mog2",
            config={},
        )
        self.vis.domain_registry.set_state(
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_mog2",
            state=DomainState.LOADED,
            instance=MagicMock(active_motion_backend="mog2"),
        )
        self.vis.domain_registry.register(
            component_name="onvif",
            component_path="tns.components.onvif",
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_unsup",
            config={},
        )
        self.vis.domain_registry.set_state(
            domain=MOTION_DETECTOR_DOMAIN,
            identifier="cam_unsup",
            state=DomainState.LOADED,
            instance=MagicMock(active_motion_backend="onvif_unsupported"),
        )

        fake_usage = namedtuple("DiskUsage", "total used free percent")(
            100 * 1024**3, 50 * 1024**3, 50 * 1024**3, 50.0
        )
        fake_openvino = {
            "ai_accelerator": "openvino",
            "cuda_available": False,
            "openvino_available": True,
        }

        reset_global_hwaccel_state()
        try:
            with (
                patch(
                    "tns.components.webserver.api.v1.system._check_tcp_port",
                    return_value=(True, 1.0),
                ),
                patch(
                    "tns.components.webserver.api.v1.system.psutil.disk_usage",
                    return_value=fake_usage,
                ),
                patch(
                    "tns.components.webserver.api.v1.system.get_yolo_accelerator_info",
                    return_value=fake_openvino,
                ),
            ):
                resp1 = self.fetch_with_auth("/api/v1/health", method="GET")
                assert resp1.code == 200
                data1 = json.loads(resp1.body)
                hw1 = data1["hardware"]
                assert hw1["hwaccel_backend"] == "vaapi"
                assert hw1["global_hwaccel_fallback"] is False
                assert hw1["ai_accelerator"] == "openvino"
                assert hw1["cuda_available"] is False
                assert hw1["openvino_available"] is True
                # Only cam_mog2 runs a frame_reader; recording_only and idle do not.
                assert hw1["active_frame_readers"] == 1

                by_id = {cam["identifier"]: cam for cam in data1["cameras"]}
                assert by_id["cam_rec_only"]["decode_mode"] == "recording_only"
                assert by_id["cam_rec_only"]["motion_backend"] == "none"
                assert by_id["cam_mog2"]["decode_mode"] == "hw:vaapi"
                assert by_id["cam_mog2"]["motion_backend"] == "mog2"
                assert by_id["cam_unsup"]["decode_mode"] == "idle"
                assert by_id["cam_unsup"]["motion_backend"] == "none"

                trigger_global_hwaccel_fallback(
                    "cam_mog2", "vaapi", "VAAPI surface exhausted"
                )
                resp2 = self.fetch_with_auth("/api/v1/health", method="GET")
                assert resp2.code == 200
                data2 = json.loads(resp2.body)
                hw2 = data2["hardware"]
                assert hw2["global_hwaccel_fallback"] is True
                assert (
                    hw2["global_hwaccel_fallback_reason"] == "VAAPI surface exhausted"
                )
                assert hw2["hwaccel_backend"] == "cpu"
        finally:
            reset_global_hwaccel_state()
