"""Tests for /api/v1/provision (camera administration)."""

from __future__ import annotations

import json
import time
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
from tns.helpers.camera_provisioning import (
    PasswordChange,
    ProvisionError,
    ScannedCamera,
)
from tns.helpers.item_jobs import ItemJobs

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

MODULE = "tns.components.webserver.api.v1.provision"
REQUEST_HANDLER = "tns.components.webserver.request_handler.TNSRequestHandler"

CONFIG = """\
# keep this comment
ffmpeg:
  camera:
    gate:
      name: Gate
      host: 192.0.2.20
      port: 554
      path: /main
      username: admin
      password: oldpass123
      stream_format: rtsp
    gate_wide:
      name: Gate wide
      host: 192.0.2.20
      port: 554
      path: /wide
      username: admin
      password: oldpass123
    yard:
      name: Yard
      host: 192.0.2.21
      port: 554
      path: /main
      username: admin
      password: oldpass123
    site_ch1:
      name: Recorder channel
      host: 192.0.2.10
      port: 554
      path: /c1
go2rtc:
  streams:
    gate:
      - rtsp://admin:oldpass123@192.0.2.20:554/main
    gate_wide:
      - rtsp://admin:oldpass123@192.0.2.20:554/wide
    yard:
      - rtsp://admin:oldpass123@192.0.2.21:554/main
onvif:
  cameras:
    gate:
      port: 8000
      username: admin
      password: oldpass123
    yard:
      port: 80
"""
SOURCES = {
    "gate": {
        "source_type": "camera",
        "device": {"manufacturer": "Brand", "mac": "02:00:00:00:00:01"},
    },
    "gate_wide": {"source_type": "camera"},
    "yard": {"source_type": "camera"},
    "site_ch1": {"source_type": "nvr", "nvr_name": "Site"},
}


@pytest.fixture(autouse=True)
def isolate_provision_api() -> Iterator[None]:
    """No PostgreSQL, network or job state shared between tests."""

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
        patch(f"{MODULE}.load_camera_sources", return_value=SOURCES),
        patch("tns.helpers.camera_sources.load_camera_sources", return_value=SOURCES),
        patch(f"{MODULE}.refresh_saved_streams"),
        patch(f"{MODULE}.reload_config", side_effect=RuntimeError("reload")),
        patch(f"{MODULE}.JOBS", ItemJobs()),
    ):
        yield


class TestProvisionAPI(TestAppBaseAuth):
    """The endpoints, their jobs and what they save."""

    @pytest.fixture(autouse=True)
    def _config_file(self, tmp_path: Path) -> Iterator[None]:
        self.path = tmp_path / "config.yaml"
        self.path.write_text(CONFIG, encoding="utf-8")
        with patch(f"{MODULE}.CONFIG_PATH", str(self.path)):
            yield

    def _config(self) -> dict[str, Any]:
        return YAML(typ="safe").load(self.path.read_text(encoding="utf-8"))

    def _request(
        self, path: str, body: Any = None, role: Role = Role.ADMIN, method: str = "POST"
    ) -> tuple[int, Any]:
        user = User(
            id="u1",
            name="U",
            username="u",
            password="x",
            role=role,  # noqa: S106
        )
        with (
            patch(
                f"{REQUEST_HANDLER}.current_user",
                new_callable=PropertyMock,
                return_value=user,
            ),
            patch(f"{REQUEST_HANDLER}.validate_access_token", return_value=True),
        ):
            response = self.fetch_with_auth(
                f"/api/v1/provision/{path}",
                method=method,
                body=None if method == "GET" else json.dumps(body or {}),
            )
        return response.code, json.loads(response.body)

    def _run(self, path: str, body: Any) -> dict[str, Any]:
        code, data = self._request(path, body)
        assert code == HTTPStatus.ACCEPTED, data
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            _, job = self._request(f"jobs/{data['job_id']}", method="GET")
            if job["done"]:
                return job
            time.sleep(0.02)
        raise AssertionError("job did not finish")

    def test_routes_are_admin_only(self) -> None:
        """No other role can see addresses or change a camera."""
        for path in ("scan", "find-moved", "password", "network", "time", "adopt"):
            for role in (Role.READ, Role.WRITE):
                assert self._request(path, {}, role)[0] == HTTPStatus.FORBIDDEN

    def test_password_is_saved_for_every_camera_on_the_device(self) -> None:
        """Two TNS cameras on one device are changed once and saved together."""
        with patch(
            f"{MODULE}.change_password", return_value=PasswordChange(onvif_changed=True)
        ) as change:
            job = self._run(
                "password",
                {"identifiers": ["gate", "gate_wide"], "new_password": "newpass456"},
            )
        change.assert_called_once()
        device = change.call_args.args[0]
        assert (device.onvif_enabled, device.onvif_port, device.mac) == (
            True,
            8000,
            "02:00:00:00:00:01",
        )
        assert [item["status"] for item in job["items"]] == ["ok"]
        assert "newpass456" not in json.dumps(job)
        config = self._config()
        cameras = config["ffmpeg"]["camera"]
        assert cameras["gate"]["password"] == "newpass456"  # noqa: S105
        assert cameras["gate_wide"]["password"] == "newpass456"  # noqa: S105
        assert cameras["yard"]["password"] == "oldpass123"  # noqa: S105
        assert config["go2rtc"]["streams"]["gate"] == [
            "rtsp://admin:newpass456@192.0.2.20:554/main"
        ]
        assert config["onvif"]["cameras"]["gate"]["password"] == "newpass456"  # noqa: S105
        assert "# keep this comment" in self.path.read_text(encoding="utf-8")

    def test_failed_camera_keeps_config_and_others_continue(self) -> None:
        """One refusal leaves its config alone and does not stop the next."""

        def _change(device: Any, _password: str) -> PasswordChange:
            if device.host == "192.0.2.20":
                raise ProvisionError("refused")
            return PasswordChange(onvif_changed=False)

        with patch(f"{MODULE}.change_password", side_effect=_change):
            job = self._run(
                "password",
                {"identifiers": ["gate", "yard"], "new_password": "newpass456"},
            )
        assert {item["key"]: item["status"] for item in job["items"]} == {
            "gate": "failed",
            "yard": "ok",
        }
        cameras = self._config()["ffmpeg"]["camera"]
        assert cameras["gate"]["password"] == "oldpass123"  # noqa: S105
        assert cameras["yard"]["password"] == "newpass456"  # noqa: S105

    def test_recorder_channels_are_refused(self) -> None:
        """A recorder's own login and address are not changed from here."""
        with patch(f"{MODULE}.change_password") as change:
            job = self._run(
                "password",
                {"identifiers": ["site_ch1"], "new_password": "newpass456"},
            )
        change.assert_not_called()
        assert job["items"][0]["status"] == "failed"

    def test_bad_password_is_refused_without_logging_it(self) -> None:
        """The reason is shown, and the password is not written to the log."""
        with patch(f"{MODULE}.LOGGER") as logger:
            code, data = self._request(
                "password", {"identifiers": ["gate"], "new_password": "short1"}
            )
        assert code == HTTPStatus.BAD_REQUEST
        assert "characters" in data["error"]
        assert logger.mock_calls == []

    def test_invalid_body_does_not_echo_password(self) -> None:
        """A malformed request must not put its password in the log."""
        with patch("tns.components.webserver.api.handlers.LOGGER") as logger:
            code, data = self._request(
                "password", {"identifiers": [], "new_password": "secret12345"}
            )
        assert code == HTTPStatus.BAD_REQUEST
        assert "secret12345" not in data["error"]
        assert "secret12345" not in str(logger.mock_calls)

    def test_address_change_is_followed(self) -> None:
        """Every TNS camera on the device moves to the new address."""
        with patch(f"{MODULE}.change_address") as change:
            job = self._run(
                "network",
                {
                    "cameras": [{"identifier": "gate", "ip": "192.0.2.30"}],
                    "prefix": 24,
                    "gateway": "192.0.2.1",
                },
            )
        assert change.call_args.args[1].netmask == "255.255.255.0"
        assert job["items"][0]["message"] == "Now at 192.0.2.30"
        config = self._config()
        assert config["ffmpeg"]["camera"]["gate_wide"]["host"] == "192.0.2.30"
        assert config["ffmpeg"]["camera"]["gate"]["password"] == "oldpass123"  # noqa: S105
        assert config["go2rtc"]["streams"]["gate"] == [
            "rtsp://admin:oldpass123@192.0.2.30:554/main"
        ]

    def test_address_requests_are_validated(self) -> None:
        """Duplicate and impossible addresses never reach a camera."""
        base = {"prefix": 24, "gateway": "192.0.2.1"}
        for cameras in (
            [
                {"identifier": "gate", "ip": "192.0.2.30"},
                {"identifier": "yard", "ip": "192.0.2.30"},
            ],
            [{"identifier": "gate", "ip": "192.0.2.255"}],
            [{"identifier": "gate", "ip": "nonsense"}],
        ):
            code, _ = self._request("network", {**base, "cameras": cameras})
            assert code == HTTPStatus.BAD_REQUEST

    def test_time_and_unknown_items(self) -> None:
        """Clock jobs save nothing; unknown cameras and jobs are 404."""
        before = self.path.read_bytes()
        with patch(f"{MODULE}.sync_clock", return_value="Clock set") as sync:
            job = self._run("time", {"identifiers": ["gate", "yard"]})
        assert sync.call_count == 2  # noqa: PLR2004
        assert all(item["message"] == "Clock set" for item in job["items"])
        assert self.path.read_bytes() == before
        assert self._request("time", {"identifiers": ["gone"]})[0] == (
            HTTPStatus.NOT_FOUND
        )
        assert self._request(f"jobs/{'0' * 32}", method="GET")[0] == (
            HTTPStatus.NOT_FOUND
        )

    def test_activate(self) -> None:
        """New cameras are activated by address, before they are in TNS."""
        with patch(f"{MODULE}.activate_camera", return_value="Password set") as run:
            job = self._run(
                "activate",
                {
                    "cameras": [{"host": "192.0.2.64", "brand": "hikvision"}],
                    "password": "newpass456",
                },
            )
        run.assert_called_once_with("192.0.2.64", "hikvision", "newpass456", 80)
        assert job["items"][0]["status"] == "ok"

    def test_find_moved_and_adopt(self) -> None:
        """A known camera at a new address is offered, checked, then saved."""
        scanned = [ScannedCamera(host="192.0.2.99", mac="02:00:00:00:00:01")]
        with patch(f"{MODULE}.scan_cameras", return_value=scanned):
            code, data = self._request("find-moved")
        assert code == HTTPStatus.OK
        assert [(cam["identifier"], cam["new_host"]) for cam in data["moved"]] == [
            ("gate", "192.0.2.99")
        ]
        assert len(data["unidentified"]) == 2  # noqa: PLR2004
        assert all(isinstance(name, str) for name in data["unidentified"])
        with patch(f"{MODULE}.confirm_moved") as confirm:
            self._run(
                "adopt", {"cameras": [{"identifier": "gate", "host": "192.0.2.99"}]}
            )
        confirm.assert_called_once()
        assert self._config()["ffmpeg"]["camera"]["gate"]["host"] == "192.0.2.99"
