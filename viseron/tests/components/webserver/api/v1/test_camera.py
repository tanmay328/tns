"""Tests for CameraAPIHandler manual recording endpoint."""

from __future__ import annotations

import datetime
import json
import os
import tempfile
import types
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, PropertyMock, patch

import cv2
import numpy as np

from tns.components.nvr.nvr import OperationState
from tns.components.storage.const import LATEST_SNAPSHOT_FILENAME
from tns.components.storage.models import TriggerTypes
from tns.components.webserver.api.v1.camera import CameraAPIHandler
from tns.components.webserver.auth import Role, User
from tns.domains.camera import AbstractCamera

from tests.common import MockCamera
from tests.components.webserver.common import TestAppBaseAuth

if TYPE_CHECKING:
    from collections.abc import Callable

    from tns.domains.camera.recorder import ManualRecording


async def _fast_sleep(*_: object, **__: object) -> None:
    """Async no-op used to bypass real sleeping in wait loops."""


def _ticking_time(start: int = 0) -> Callable[[], float]:
    """Return a time.time replacement that increments on each call."""
    current = start

    def _time() -> float:
        nonlocal current
        current += 1
        return float(current)

    return _time


class TestCameraAPIHandlerManualRecording(TestAppBaseAuth):
    """Test manual recording start/stop flows."""

    def _build_camera_and_nvr(
        self,
        *,
        is_recording: bool,
        connected: bool = True,
        is_on: bool = True,
    ) -> tuple[MockCamera, MagicMock]:
        camera = MockCamera(identifier="test")
        camera.is_recording = is_recording
        camera.connected = connected
        camera.is_on = is_on
        camera.recorder.active_recording = (
            MagicMock(trigger_type=TriggerTypes.MANUAL) if is_recording else None
        )

        nvr = MagicMock()
        nvr.camera = camera
        return camera, nvr

    def test_manual_recording_start_success(self):
        """Start manual recording succeeds when NVR flips recording state."""
        camera, nvr = self._build_camera_and_nvr(is_recording=False)

        def start_manual_recording(_: ManualRecording) -> None:
            nvr.camera.is_recording = True
            nvr.camera.recorder.active_recording = MagicMock(
                trigger_type=TriggerTypes.MANUAL
            )

        nvr.start_manual_recording = MagicMock(side_effect=start_manual_recording)

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
            patch(
                "tns.components.webserver.api.v1.camera.asyncio.sleep",
                new=_fast_sleep,
            ),
            patch(
                "tns.components.webserver.api.v1.camera.time.time",
                new=_ticking_time(),
            ),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start", "duration": 5}),
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        assert nvr.start_manual_recording.call_count == 1
        assert nvr.camera.is_recording is True
        assert nvr.camera.recorder.active_recording.trigger_type == TriggerTypes.MANUAL

    def test_manual_recording_start_timeout(self):
        """Start manual recording returns 500 when recording never becomes active."""
        camera, nvr = self._build_camera_and_nvr(is_recording=False)
        nvr.start_manual_recording = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
            patch(
                "tns.components.webserver.api.v1.camera.asyncio.sleep",
                new=_fast_sleep,
            ),
            patch(
                "tns.components.webserver.api.v1.camera.time.time",
                new=_ticking_time(),
            ),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start"}),
            )

        assert response.code == 500
        assert json.loads(response.body) == {
            "error": "Failed to start manual recording",
            "status": 500,
        }
        assert nvr.start_manual_recording.call_count == 1
        assert nvr.camera.is_recording is False

    def test_manual_recording_stop_success(self):
        """Stop manual recording succeeds when NVR clears recording state."""
        camera, nvr = self._build_camera_and_nvr(is_recording=True)

        def stop_manual_recording() -> None:
            nvr.camera.is_recording = False
            nvr.camera.recorder.active_recording = None

        nvr.stop_manual_recording = MagicMock(side_effect=stop_manual_recording)

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
            patch(
                "tns.components.webserver.api.v1.camera.asyncio.sleep",
                new=_fast_sleep,
            ),
            patch(
                "tns.components.webserver.api.v1.camera.time.time",
                new=_ticking_time(),
            ),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "stop"}),
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        assert nvr.stop_manual_recording.call_count == 1
        assert nvr.camera.is_recording is False
        assert nvr.camera.recorder.active_recording is None

    def test_manual_recording_stop_timeout(self):
        """Stop manual recording returns 500 when recording never stops."""
        camera, nvr = self._build_camera_and_nvr(is_recording=True)
        nvr.stop_manual_recording = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
            patch(
                "tns.components.webserver.api.v1.camera.asyncio.sleep",
                new=_fast_sleep,
            ),
            patch(
                "tns.components.webserver.api.v1.camera.time.time",
                new=_ticking_time(),
            ),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "stop"}),
            )

        assert response.code == 500
        assert json.loads(response.body) == {
            "error": "Failed to stop manual recording",
            "status": 500,
        }
        assert nvr.stop_manual_recording.call_count == 1
        assert nvr.camera.is_recording is True

    def test_manual_recording_camera_not_found(self):
        """Returns 404 when camera is missing."""
        with patch(
            ("tns.components.webserver.request_handler.TNSRequestHandler._get_camera"),
            return_value=None,
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start"}),
            )

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "Camera test not found",
            "status": 404,
        }

    def test_manual_recording_camera_off(self):
        """Returns 400 when a connected camera is powered off."""
        camera, nvr = self._build_camera_and_nvr(
            is_recording=False, connected=True, is_on=False
        )
        nvr.start_manual_recording = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start"}),
            )

        assert response.code == 400
        assert json.loads(response.body) == {
            "error": "Camera is off or disconnected",
            "status": 400,
        }
        assert nvr.start_manual_recording.call_count == 0
        assert nvr.camera.is_recording is False

    def test_manual_recording_camera_disconnected(self):
        """Returns 400 when a powered-on camera is disconnected."""
        camera, nvr = self._build_camera_and_nvr(
            is_recording=False, connected=False, is_on=True
        )
        nvr.start_manual_recording = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start"}),
            )

        assert response.code == 400
        assert json.loads(response.body) == {
            "error": "Camera is off or disconnected",
            "status": 400,
        }
        assert nvr.start_manual_recording.call_count == 0
        assert nvr.camera.is_recording is False

    def test_manual_recording_nvr_not_found(self):
        """Returns 404 when NVR domain is missing."""
        camera = MockCamera(identifier="test")

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=None),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start"}),
            )

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "NVR for camera test not found",
            "status": 404,
        }

    def test_manual_recording_start_when_idle(self):
        """Idle NVR accepts manual start once recording becomes active."""
        camera, nvr = self._build_camera_and_nvr(
            is_recording=False, connected=True, is_on=True
        )
        nvr.operation_state = OperationState.IDLE

        def start_manual_recording(_: ManualRecording) -> None:
            nvr.camera.is_recording = True
            nvr.camera.recorder.active_recording = MagicMock(
                trigger_type=TriggerTypes.MANUAL
            )

        nvr.start_manual_recording = MagicMock(side_effect=start_manual_recording)

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
            patch(
                "tns.components.webserver.api.v1.camera.asyncio.sleep",
                new=_fast_sleep,
            ),
            patch(
                "tns.components.webserver.api.v1.camera.time.time",
                new=_ticking_time(),
            ),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start", "duration": 5}),
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        assert nvr.start_manual_recording.call_count == 1
        assert nvr.start_manual_recording.call_args.args[0].duration == 5
        assert nvr.camera.is_recording is True
        assert nvr.camera.recorder.active_recording.trigger_type == TriggerTypes.MANUAL

    def test_manual_recording_start_timeout_when_idle(self):
        """Idle NVR start times out when recording never becomes active."""
        camera, nvr = self._build_camera_and_nvr(
            is_recording=False, connected=True, is_on=True
        )
        nvr.operation_state = OperationState.IDLE
        nvr.start_manual_recording = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=nvr),
            patch(
                "tns.components.webserver.api.v1.camera.asyncio.sleep",
                new=_fast_sleep,
            ),
            patch(
                "tns.components.webserver.api.v1.camera.time.time",
                new=_ticking_time(),
            ),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/manual_recording",
                method="POST",
                body=json.dumps({"action": "start", "duration": 5}),
            )

        assert response.code == 500
        assert json.loads(response.body) == {
            "error": "Failed to start manual recording",
            "status": 500,
        }
        assert nvr.start_manual_recording.call_count == 1
        assert nvr.start_manual_recording.call_args.args[0].duration == 5
        assert nvr.camera.is_recording is False

    def test_manual_recording_invalid_body(self):
        """Invalid action schema returns 400 without hitting handler logic."""
        response = self.fetch_with_auth(
            "/api/v1/camera/test/manual_recording",
            method="POST",
            body=json.dumps({"action": "invalid"}),
        )

        assert response.code == 400
        body = json.loads(response.body)
        assert body["status"] == 400
        assert "Invalid body" in body["error"]

    def test_start_camera_success(self):
        """Start camera triggers start_camera when off."""
        camera = MockCamera(identifier="test")
        camera.is_on = False

        def start_camera() -> None:
            camera.is_on = True

        camera.start_camera = MagicMock(side_effect=start_camera)

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=MagicMock()),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/start",
                method="POST",
                body="",
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        assert camera.start_camera.call_count == 1
        assert camera.is_on is True

    def test_start_camera_already_on(self):
        """Start camera is a no-op when already on."""
        camera = MockCamera(identifier="test")
        camera.is_on = True
        camera.start_camera = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=MagicMock()),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/start",
                method="POST",
                body="",
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        camera.start_camera.assert_not_called()

    def test_start_camera_not_found(self):
        """Start camera returns 404 when camera missing."""
        with patch(
            ("tns.components.webserver.request_handler.TNSRequestHandler._get_camera"),
            return_value=None,
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/start",
                method="POST",
                body="",
            )

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "Camera test not found",
            "status": 404,
        }

    def test_start_camera_nvr_not_found(self):
        """Start camera returns 404 when NVR missing."""
        camera = MockCamera(identifier="test")
        camera.is_on = False

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=None),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/start",
                method="POST",
                body="",
            )

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "NVR for camera test not found",
            "status": 404,
        }

    def test_stop_camera_success(self):
        """Stop camera triggers stop_camera when on."""
        camera = MockCamera(identifier="test")
        camera.is_on = True

        def stop_camera() -> None:
            camera.is_on = False

        camera.stop_camera = MagicMock(side_effect=stop_camera)

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=MagicMock()),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/stop",
                method="POST",
                body="",
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        assert camera.stop_camera.call_count == 1
        assert camera.is_on is False

    def test_stop_camera_already_off(self):
        """Stop camera is a no-op when already off."""
        camera = MockCamera(identifier="test")
        camera.is_on = False
        camera.stop_camera = MagicMock()

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=MagicMock()),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/stop",
                method="POST",
                body="",
            )

        assert response.code == 200
        assert json.loads(response.body) == {"success": True}
        camera.stop_camera.assert_not_called()

    def test_stop_camera_not_found(self):
        """Stop camera returns 404 when camera missing."""
        with patch(
            ("tns.components.webserver.request_handler.TNSRequestHandler._get_camera"),
            return_value=None,
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/stop",
                method="POST",
                body="",
            )

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "Camera test not found",
            "status": 404,
        }

    def test_stop_camera_nvr_not_found(self):
        """Stop camera returns 404 when NVR missing."""
        camera = MockCamera(identifier="test")
        camera.is_on = True

        with (
            patch(
                (
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler._get_camera"
                ),
                return_value=camera,
            ),
            patch.object(self.vis, "get_registered_domain", return_value=None),
        ):
            response = self.fetch_with_auth(
                "/api/v1/camera/test/stop",
                method="POST",
                body="",
            )

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "NVR for camera test not found",
            "status": 404,
        }


GET_CAMERA = "tns.components.webserver.request_handler.TNSRequestHandler._get_camera"


NOW = datetime.datetime(2026, 1, 1, 12, 0, tzinfo=datetime.timezone.utc)


class TestCameraAPIHandlerNotifications(TestAppBaseAuth):
    """Test pausing and resuming camera notifications."""

    def setUp(self) -> None:
        """Freeze the clock at NOW."""
        super().setUp()
        patcher = patch("tns.helpers.notifications.utcnow", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _post(self, body: dict, camera: MockCamera | None):
        with patch(GET_CAMERA, return_value=camera):
            return self.fetch_with_auth(
                "/api/v1/camera/test/notifications",
                method="POST",
                body=json.dumps(body),
            )

    def test_pause_with_duration(self):
        """A duration pauses notifications for that many seconds."""
        camera = MockCamera(identifier="test")

        response = self._post({"action": "pause", "duration": 900}, camera)

        assert response.code == 200
        camera.pause_notifications.assert_called_once_with(
            NOW + datetime.timedelta(seconds=900)
        )

    def test_pause_until(self):
        """An until datetime pauses notifications until then."""
        camera = MockCamera(identifier="test")

        response = self._post(
            {"action": "pause", "until": "2026-01-01T16:00:00+02:00"}, camera
        )

        assert response.code == 200
        camera.pause_notifications.assert_called_once_with(
            NOW + datetime.timedelta(hours=2)
        )

    def test_pause_until_resumed(self):
        """No duration pauses notifications until resumed."""
        camera = MockCamera(identifier="test")

        response = self._post({"action": "pause"}, camera)

        assert response.code == 200
        camera.pause_notifications.assert_called_once_with(None)

    def test_resume(self):
        """Resume clears the pause."""
        camera = MockCamera(identifier="test")

        response = self._post({"action": "resume"}, camera)

        assert response.code == 200
        camera.resume_notifications.assert_called_once_with()
        camera.pause_notifications.assert_not_called()

    def test_invalid_body(self):
        """Invalid bodies are rejected."""
        for body in (
            {"action": "pause", "duration": 0},
            {"action": "mute"},
            {"action": "resume", "duration": 60},
            {"action": "pause", "duration": 60, "until": "2026-01-01T13:00:00Z"},
            {"action": "pause", "until": "2026-01-01T11:00:00Z"},
            {"action": "pause", "until": "2026-01-01T13:00:00"},
            {"action": "pause", "until": "tomorrow"},
        ):
            camera = MockCamera(identifier="test")

            response = self._post(body, camera)

            assert response.code == 400, body
            camera.pause_notifications.assert_not_called()
            camera.resume_notifications.assert_not_called()

    def test_camera_not_found(self):
        """Returns 404 when camera is missing."""
        response = self._post({"action": "pause"}, None)

        assert response.code == 404
        assert json.loads(response.body) == {
            "error": "Camera test not found",
            "status": 404,
        }

    def test_non_admin_forbidden(self):
        """Only admins can pause notifications."""
        for role in (Role.READ, Role.WRITE):
            camera = MockCamera(identifier="test")
            with (
                patch(
                    "tns.components.webserver.request_handler.TNSRequestHandler.current_user",  # pylint: disable=line-too-long
                    new_callable=PropertyMock,
                    return_value=User(
                        name="Test",
                        username="test",
                        password="test",
                        role=role,
                    ),
                ),
                patch(
                    "tns.components.webserver.request_handler.TNSRequestHandler.validate_access_token",  # pylint: disable=line-too-long
                    return_value=True,
                ),
            ):
                response = self._post({"action": "pause"}, camera)

            assert response.code == 403, role
            camera.pause_notifications.assert_not_called()


class TestCameraAPIHandlerViewFirstSnapshotCache(TestAppBaseAuth):
    """Test zero-burst GET /snapshot and POST /snapshot/cache endpoints."""

    def _build_idle_camera(self, cache_dir: str) -> MockCamera:
        camera = MockCamera(identifier="idle_cam")
        camera.view_first_idle = True
        camera.still_image_configured = False
        camera._still_image_width = None
        camera._still_image_height = None
        camera._still_image_available = False
        camera.snapshots_folder = None
        camera.snapshots_object_folder = cache_dir
        camera.temp_segments_folder = cache_dir
        camera.get_cached_snapshot_path = types.MethodType(
            AbstractCamera.get_cached_snapshot_path, camera
        )
        camera.cache_latest_snapshot = types.MethodType(
            AbstractCamera.cache_latest_snapshot, camera
        )
        camera.cached_snapshot_time = types.MethodType(
            AbstractCamera.cached_snapshot_time, camera
        )
        CameraAPIHandler.camera_snapshots.pop("idle_cam", None)
        return camera

    def test_get_snapshot_view_first_idle_cold_and_cached_zero_subprocess(self):
        """Cold view_first_idle camera returns 404; cached serves JPEG with 0 calls."""
        ok, encoded = cv2.imencode(".jpg", np.zeros((120, 160, 3), dtype=np.uint8))
        assert ok is True
        jpeg_bytes = encoded.tobytes()

        with tempfile.TemporaryDirectory() as tmp_dir:
            camera = self._build_idle_camera(tmp_dir)
            with (
                patch(GET_CAMERA, return_value=camera),
                patch.object(
                    CameraAPIHandler,
                    "_snapshot_from_url",
                    side_effect=AssertionError("go2rtc/URL snapshot forbidden"),
                ),
                patch.object(
                    CameraAPIHandler,
                    "_snapshot_from_memory",
                    side_effect=AssertionError("FFmpeg memory snapshot forbidden"),
                ),
                patch(
                    "tns.components.webserver.api.v1.camera.httpx.get",
                    side_effect=AssertionError("httpx.get forbidden"),
                ),
            ):
                cold_resp = self.fetch(
                    "/api/v1/camera/idle_cam/snapshot?access_token=test_access_token",
                    method="GET",
                )
                assert cold_resp.code == 404
                assert json.loads(cold_resp.body) == {
                    "error": "No cached snapshot available",
                    "status": 404,
                }

                # Write cached snapshot directly and verify zero-burst retrieval.
                cache_path = os.path.join(tmp_dir, LATEST_SNAPSHOT_FILENAME)
                with open(cache_path, "wb") as snapshot_file:
                    snapshot_file.write(jpeg_bytes)

                cached_resp = self.fetch(
                    "/api/v1/camera/idle_cam/snapshot?access_token=test_access_token",
                    method="GET",
                )
                assert cached_resp.code == 200
                assert cached_resp.headers["Content-Type"] == "image/jpeg"
                assert cached_resp.body == jpeg_bytes

                resized_resp = self.fetch(
                    "/api/v1/camera/idle_cam/snapshot"
                    "?access_token=test_access_token&width=80&height=60",
                    method="GET",
                )
                assert resized_resp.code == 200
                assert resized_resp.body[:2] == b"\xff\xd8"
                arr = np.frombuffer(resized_resp.body, dtype=np.uint8)
                decoded = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
                assert decoded is not None
                assert decoded.shape[:2] == (60, 80)

    def test_post_snapshot_cache_roles_limits_validation_and_atomic_write(self):
        """POST /snapshot/cache validates JPEG, 2 MiB cap, roles, and 0 subprocess."""
        ok, encoded = cv2.imencode(".jpg", np.zeros((90, 160, 3), dtype=np.uint8))
        assert ok is True
        jpeg_bytes = encoded.tobytes()

        with tempfile.TemporaryDirectory() as tmp_dir:
            camera = self._build_idle_camera(tmp_dir)
            with (
                patch(GET_CAMERA, return_value=camera),
                patch("subprocess.Popen", side_effect=AssertionError("No Popen")),
                patch("subprocess.run", side_effect=AssertionError("No sp.run")),
            ):
                # Reject payloads > 2 MiB with 413.
                oversized = b"\xff\xd8" + (b"\x00" * (2 * 1024 * 1024))
                resp_413 = self.fetch_with_auth(
                    "/api/v1/camera/idle_cam/snapshot/cache",
                    method="POST",
                    headers={"Content-Type": "image/jpeg"},
                    body=oversized,
                )
                assert resp_413.code == 413

                # Reject empty or non-JPEG payloads with 400.
                for bad_body in (b"", b"PNGDATA", b"\x89PNG\r\n\x1a\n"):
                    resp_400 = self.fetch_with_auth(
                        "/api/v1/camera/idle_cam/snapshot/cache",
                        method="POST",
                        headers={"Content-Type": "image/jpeg"},
                        body=bad_body,
                    )
                    assert resp_400.code == 400, bad_body

                # Accept ADMIN, WRITE, and READ users.
                for role in (Role.ADMIN, Role.WRITE, Role.READ):
                    with (
                        patch(
                            "tns.components.webserver.request_handler."
                            "TNSRequestHandler.current_user",
                            new_callable=PropertyMock,
                            return_value=User(
                                name=f"User {role.value}",
                                username=f"user_{role.value}",
                                password="pw",
                                role=role,
                            ),
                        ),
                        patch(
                            "tns.components.webserver.request_handler."
                            "TNSRequestHandler.validate_access_token",
                            return_value=True,
                        ),
                    ):
                        resp_ok = self.fetch_with_auth(
                            "/api/v1/camera/idle_cam/snapshot/cache",
                            method="POST",
                            headers={"Content-Type": "image/jpeg"},
                            body=jpeg_bytes,
                        )
                    assert resp_ok.code == 200, role
                    assert json.loads(resp_ok.body) == {
                        "success": True,
                        "cached": True,
                        "bytes": len(jpeg_bytes),
                    }

            cache_path = os.path.join(tmp_dir, LATEST_SNAPSHOT_FILENAME)
            assert os.path.isfile(cache_path)
            with open(cache_path, "rb") as saved:
                assert saved.read() == jpeg_bytes
            assert CameraAPIHandler.camera_snapshots["idle_cam"] == jpeg_bytes
            assert camera.still_image_available is True

        # Missing camera returns 404.
        with patch(GET_CAMERA, return_value=None):
            resp_404 = self.fetch_with_auth(
                "/api/v1/camera/missing/snapshot/cache",
                method="POST",
                headers={"Content-Type": "image/jpeg"},
                body=jpeg_bytes,
            )
            assert resp_404.code == 404

    def test_get_snapshot_hd_uses_mainstream_still(self):
        """hd=1 returns a fresh mainstream JPEG and skips SD memory frames."""
        frame = np.full((720, 1280, 3), 90, dtype=np.uint8)

        camera = MagicMock()
        camera.identifier = "hd_cam"
        camera.view_first_idle = False
        camera.is_recording_only = False
        camera.still_image_configured = False
        camera.still_image = {"use_last_snapshot_on_error": False}
        camera.access_tokens = ["test_access_token"]
        camera.grab_mainstream_still.return_value = frame

        with (
            patch(GET_CAMERA, return_value=camera),
            patch.object(
                CameraAPIHandler,
                "_snapshot_from_memory",
                side_effect=AssertionError("SD memory snapshot forbidden for hd=1"),
            ),
        ):
            resp = self.fetch(
                "/api/v1/camera/hd_cam/snapshot?hd=1&access_token=test_access_token",
                method="GET",
            )

        assert resp.code == 200
        assert resp.headers["Content-Type"] == "image/jpeg"
        assert "no-store" in resp.headers.get("Cache-Control", "")
        assert resp.body[:2] == b"\xff\xd8"
        assert len(resp.body) > 1000
        camera.grab_mainstream_still.assert_called_once()

    def test_get_snapshot_recording_only_falls_back_to_cached_snapshot(self):
        """Recording-only cameras serve cached snapshots and 404 when cold."""
        ok, encoded = cv2.imencode(".jpg", np.zeros((120, 160, 3), dtype=np.uint8))
        assert ok is True
        jpeg_bytes = encoded.tobytes()

        with tempfile.TemporaryDirectory() as tmp_dir:
            camera = self._build_idle_camera(tmp_dir)
            camera.view_first_idle = False
            camera.is_recording_only = True
            camera.current_frame = None

            with patch(GET_CAMERA, return_value=camera):
                cold_resp = self.fetch(
                    "/api/v1/camera/idle_cam/snapshot?access_token=test_access_token",
                    method="GET",
                )
                assert cold_resp.code == 404

                cache_path = os.path.join(tmp_dir, LATEST_SNAPSHOT_FILENAME)
                with open(cache_path, "wb") as snapshot_file:
                    snapshot_file.write(jpeg_bytes)

                cached_resp = self.fetch(
                    "/api/v1/camera/idle_cam/snapshot?access_token=test_access_token",
                    method="GET",
                )
                assert cached_resp.code == 200
                assert cached_resp.body == jpeg_bytes

    def test_card_of_a_recording_camera_shows_its_newest_recording(self):
        """The first picture is awaited, later ones are made in the background."""
        ok, encoded = cv2.imencode(".jpg", np.zeros((120, 160, 3), dtype=np.uint8))
        assert ok is True
        url = "/api/v1/camera/idle_cam/snapshot?access_token=test_access_token"

        with tempfile.TemporaryDirectory() as tmp_dir:
            camera = self._build_idle_camera(tmp_dir)
            camera.view_first_idle = False
            camera.is_recording_only = True
            camera.current_frame = None
            camera.cache_recorded_picture = MagicMock(
                side_effect=lambda: camera.cache_latest_snapshot(
                    encoded.tobytes(), 1_700_000_000.0
                )
            )
            CameraAPIHandler.recorded_picture_due.pop("idle_cam", None)
            with patch(GET_CAMERA, return_value=camera):
                for _ in range(3):
                    response = self.fetch(url, method="GET")
                    assert response.code == 200
                    assert response.headers["X-Picture-Time"] == "1700000000"
            camera.cache_recorded_picture.assert_called_once_with()

    def test_saving_a_picture_needs_the_permission(self):
        """Viewers may look, but not keep a picture, unless they are allowed to."""
        camera = self._build_idle_camera("unused")
        camera.name = 'Gate: "north" / 1'
        url = "/api/v1/camera/idle_cam/snapshot/save"
        granted = {"grant": ["live.snapshot"], "revoke": []}
        for role, overrides, code in (
            (Role.READ, None, 403),
            (Role.READ, granted, 200),
            (Role.WRITE, None, 200),
        ):
            user = User(
                name="Test",
                username="test",
                password="test",
                role=role,
                permission_overrides=overrides,
            )
            with (
                patch(GET_CAMERA, return_value=camera),
                patch(
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler.current_user",
                    new_callable=PropertyMock,
                    return_value=user,
                ),
                patch(
                    "tns.components.webserver.request_handler."
                    "TNSRequestHandler.validate_access_token",
                    return_value=True,
                ),
            ):
                response = self.fetch_with_auth(url, method="POST", body="")
            assert response.code == code, role
            if code == 200:
                name = json.loads(response.body)["filename"]
                assert name.startswith("Gate_ _north_ _ 1_20")
                assert name.endswith(".jpg")
