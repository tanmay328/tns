"""Tests for the alerts API."""

from __future__ import annotations

import json
from unittest.mock import MagicMock

from tns.components.webserver.api.v1 import alerts
from tns.components.webserver.auth import Role
from tns.helpers.alert_monitor import DATA_ALERT_MONITOR
from tns.helpers.alerts import Alert, AlertKind
from tns.helpers.notifications import register_alert_channel

from tests.components.webserver.common import TestAppBaseAuth


class TestAlertsAPIHandler(TestAppBaseAuth):
    """Test the alerts API."""

    def setUp(self) -> None:
        """Add a camera alert and a drive alert."""
        super().setUp()
        monitor = MagicMock()
        monitor.recent.return_value = [
            Alert(
                AlertKind.CAMERA_OFFLINE,
                {"camera1": "Gate", "camera2": "Vault"},
                1.0,
                failing={"camera1", "camera2"},
                id=1,
            ),
            Alert(AlertKind.DISK_LOW, {"C:": "C:"}, 1.0, {"free_bytes": 1}, id=2),
            Alert(AlertKind.CAMERA_OFFLINE, {"camera2": "Vault"}, 1.0, id=3),
        ]
        self.vis.data[DATA_ALERT_MONITOR] = monitor

    def _titles(self, role: Role, cameras: list[str] | None) -> list[str]:
        user = MagicMock(role=role, assigned_cameras=cameras)
        handler = MagicMock(current_user=user, _vis=self.vis)
        handler.request_arguments = {"limit": 50}
        handler.run_in_executor = _run
        handler.response_success = _Answer()
        self.io_loop.run_sync(lambda: alerts.AlertsAPIHandler.get_alerts(handler))
        return [item["title"] for item in handler.response_success.got["alerts"]]

    def test_users_see_what_concerns_them(self) -> None:
        """Administrators see all, others only cameras that they may see."""
        assert len(self._titles(Role.ADMIN, None)) == 3
        assert self._titles(Role.READ, None) == [
            "2 cameras (Gate and Vault) offline",
            "1 camera (Vault) offline",
        ]
        assert self._titles(Role.READ, ["camera1"]) == ["1 camera (Gate) offline"]
        assert not self._titles(Role.READ, [])

    def test_get_alerts(self) -> None:
        """The route works, also before the monitor runs."""
        response = self.fetch_with_auth("/api/v1/alerts?limit=1")
        assert response.code == 200
        (alert,) = json.loads(response.body)["alerts"]
        assert alert["kind"] == "camera_offline"
        assert alert["critical"] is True
        assert alert["closed_at"] is None
        del self.vis.data[DATA_ALERT_MONITOR]
        response = self.fetch_with_auth("/api/v1/alerts")
        assert json.loads(response.body) == {"alerts": []}
        assert self.fetch("/api/v1/alerts").code == 401

    def test_settings(self) -> None:
        """Changes are saved, and wrong ones refused."""
        send = MagicMock()
        register_alert_channel(self.vis, "telegram", send)
        response = self.fetch_with_auth("/api/v1/alerts/settings")
        defaults = json.loads(response.body)
        assert defaults == {
            "offline_after_seconds": 60,
            "channels": [],
            "disk_action": "warn",
            "disk_reserve_gb": None,
            "available_channels": ["telegram"],
        }
        for wrong in (
            {"offline_after_seconds": -1},
            {"disk_action": "delete_all"},
            {"disk_reserve_gb": 0},
            {"unknown": 1},
        ):
            assert self._put(wrong)[0] == 400
        code, saved = self._put({"channels": ["telegram"], "disk_reserve_gb": 20})
        assert code == 200
        assert saved == {**defaults, "channels": ["telegram"], "disk_reserve_gb": 20}
        code, saved = self._put({"disk_reserve_gb": None})
        assert saved["disk_reserve_gb"] is None
        assert saved["channels"] == ["telegram"]

        response = self.fetch_with_auth("/api/v1/alerts/test", method="POST", body="")
        assert json.loads(response.body) == {"channels": ["telegram"]}

    def test_dismiss(self) -> None:
        """Only what is open can be dismissed."""
        monitor = self.vis.data[DATA_ALERT_MONITOR]
        path = "/api/v1/alerts/7/dismiss"
        for known, code in ((True, 200), (False, 404)):
            monitor.dismiss.return_value = known
            assert self.fetch_with_auth(path, method="POST", body="").code == code
        monitor.dismiss.assert_called_with(7)
        assert self.fetch(path, method="POST", body="").code == 401

    def _put(self, body: dict) -> tuple[int, dict]:
        response = self.fetch_with_auth(
            "/api/v1/alerts/settings", method="PUT", body=json.dumps(body)
        )
        return response.code, json.loads(response.body)


class _Answer:
    """Keep what a handler answers."""

    def __init__(self) -> None:
        self.got: dict = {}

    async def __call__(self, response: dict) -> None:
        self.got = response


async def _run(func, *args):  # noqa: ANN001, ANN002, ANN202
    return func(*args)
