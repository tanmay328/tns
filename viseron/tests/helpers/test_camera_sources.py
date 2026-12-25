"""Tests for camera vs NVR/DVR source registry and API source_type attachment."""

from __future__ import annotations

import json
import tempfile
from http import HTTPStatus
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

import tns.helpers.storage as storage_module
from tests.common import MockCamera
from tests.components.webserver.common import TestAppBaseNoAuth
from tns import TNS
from tns.components.storage import Storage as StorageComponent
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.api.v1.cameras import _add_camera_to_config
from tns.components.webserver.api.v1.nvr import _add_nvr_channels_to_config
from tns.helpers.camera_sources import (
    load_camera_sources,
    record_camera_source,
    record_camera_sources,
    resolve_camera_source_types,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def mock_storage_and_isolate_registry(tmp_path, monkeypatch) -> Iterator[None]:
    """Isolate .tns storage path and avoid PostgreSQL setup during API tests."""
    tns_dir = tmp_path / ".tns"
    tns_dir.mkdir(exist_ok=True)
    monkeypatch.setattr(storage_module, "STORAGE_PATH", str(tns_dir))

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=StorageComponent)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
    ):
        yield


def test_record_and_load_camera_sources() -> None:
    """Persisting single and batch camera sources round-trips cleanly."""
    vis = SimpleNamespace(data={})
    assert load_camera_sources(vis) == {}

    record_camera_source(vis, "front_door", "camera")
    record_camera_sources(
        vis,
        {
            "office_nvr_ch1": {"source_type": "nvr", "nvr_name": "Office NVR"},
            "office_nvr_ch2": {"source_type": "nvr", "nvr_name": "Office NVR"},
        },
    )

    loaded = load_camera_sources(vis)
    assert loaded == {
        "front_door": {"source_type": "camera", "nvr_name": None},
        "office_nvr_ch1": {"source_type": "nvr", "nvr_name": "Office NVR"},
        "office_nvr_ch2": {"source_type": "nvr", "nvr_name": "Office NVR"},
    }

    with pytest.raises(ValueError, match="Invalid source_type"):
        record_camera_source(vis, "bad_cam", "dvr")  # type: ignore[arg-type]


def test_resolve_camera_source_types_standalone_vs_nvr_fallbacks() -> None:
    """Standalone distinct IPs resolve to 'camera'; NVR heuristics & store work."""
    vis = SimpleNamespace(data={})
    cameras = {
        "cam_1": SimpleNamespace(
            identifier="cam_1",
            name="Front Gate",
            config={"host": "192.168.11.24"},
        ),
        "cam_2": SimpleNamespace(
            identifier="cam_2",
            name="Lobby Camera",
            config={"host": "192.168.11.25"},
        ),
        "cam_3": SimpleNamespace(
            identifier="cam_3",
            name="Parking Lot",
            config={"host": "192.168.11.26"},
        ),
        "hik_ch1": SimpleNamespace(
            identifier="hik_ch1",
            name="Warehouse Entry",
            config={"host": "192.168.11.50"},
        ),
        "custom_id": SimpleNamespace(
            identifier="custom_id",
            name="Main Building Ch 4",
            config={"host": "192.168.11.51"},
        ),
        "shared_a": SimpleNamespace(
            identifier="shared_a",
            name="North Wing",
            config={"host": "192.168.11.60"},
        ),
        "shared_b": SimpleNamespace(
            identifier="shared_b",
            name="South Wing",
            config={"host": "192.168.11.60"},
        ),
    }

    resolved = resolve_camera_source_types(vis, cameras)
    assert resolved == {
        "cam_1": "camera",
        "cam_2": "camera",
        "cam_3": "camera",
        "hik_ch1": "nvr",
        "custom_id": "nvr",
        "shared_a": "nvr",
        "shared_b": "nvr",
    }

    # Persisted store overrides fallback heuristics in both directions.
    record_camera_source(vis, "hik_ch1", "camera")
    record_camera_source(vis, "cam_1", "nvr", nvr_name="Branch NVR")
    overridden = resolve_camera_source_types(vis, cameras)
    assert overridden["hik_ch1"] == "camera"
    assert overridden["cam_1"] == "nvr"


def test_add_camera_and_add_nvr_persist_source_registry(tmp_path) -> None:
    """_add_camera_to_config records 'camera' and _add_nvr_channels records 'nvr'."""
    cfg_path = str(tmp_path / "config.yaml")
    vis = SimpleNamespace(data={})

    _add_camera_to_config(
        cfg_path,
        {
            "identifier": "standalone_cam",
            "name": "Gate Cam",
            "host": "192.168.11.24",
            "port": 554,
            "path": "/stream1",
            "stream_format": "rtsp",
        },
        vis=vis,
    )
    _add_nvr_channels_to_config(
        cfg_path,
        {
            "nvr_name": "HQ NVR",
            "identifier_prefix": "hq_nvr",
            "host": "192.168.11.80",
            "port": 554,
            "stream_format": "rtsp",
            "path_template": "/Streaming/Channels/{ch}01",
            "channels": [{"channel": 1, "name": "Reception"}],
        },
        vis=vis,
    )

    stored = load_camera_sources(vis)
    assert stored["standalone_cam"] == {"source_type": "camera", "nvr_name": None}
    assert stored["hq_nvr_ch1"] == {"source_type": "nvr", "nvr_name": "HQ NVR"}


class TestCamerasSourceTypeAPI(TestAppBaseNoAuth):
    """Verify GET /api/v1/cameras and /api/v1/cameras/failed include source_type."""

    def test_get_cameras_and_failed_attach_source_type_without_mutating_as_dict(
        self,
    ) -> None:
        """Endpoints attach source_type cleanly while keeping camera.as_dict intact."""
        cam_standalone = MockCamera(
            identifier="gate_cam",
            name="Gate Cam",
            config={"host": "192.168.11.24"},
        )
        base_standalone = {"identifier": "gate_cam", "name": "Gate Cam"}
        cam_standalone.as_dict.return_value = base_standalone

        cam_nvr = MockCamera(
            identifier="office_nvr_ch1",
            name="Office NVR Ch 1",
            config={"host": "192.168.11.90"},
        )
        base_nvr = {"identifier": "office_nvr_ch1", "name": "Office NVR Ch 1"}
        cam_nvr.as_dict.return_value = base_nvr

        failed_nvr = SimpleNamespace(
            identifier="office_nvr_ch2",
            name="Office NVR Ch 2",
            config={"host": "192.168.11.90"},
            as_dict=lambda: {
                "identifier": "office_nvr_ch2",
                "name": "Office NVR Ch 2",
                "failed": True,
            },
        )
        failed_standalone = SimpleNamespace(
            identifier="yard_cam",
            name="Yard Cam",
            config={"host": "192.168.11.25"},
            as_dict=lambda: {
                "identifier": "yard_cam",
                "name": "Yard Cam",
                "failed": True,
            },
        )

        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_cameras",
            return_value={
                "gate_cam": cam_standalone,
                "office_nvr_ch1": cam_nvr,
            },
        ):
            resp = self.fetch("/api/v1/cameras")

        assert resp.code == HTTPStatus.OK
        body = json.loads(resp.body)
        assert body["gate_cam"]["source_type"] == "camera"
        assert body["office_nvr_ch1"]["source_type"] == "nvr"
        # Underlying camera.as_dict return dicts were NOT mutated.
        assert "source_type" not in base_standalone
        assert "source_type" not in base_nvr

        with patch(
            "tns.components.webserver.request_handler.TNSRequestHandler._get_failed_cameras",
            return_value={
                "office_nvr_ch2": failed_nvr,
                "yard_cam": failed_standalone,
            },
        ):
            failed_resp = self.fetch("/api/v1/cameras/failed")

        assert failed_resp.code == HTTPStatus.OK
        failed_body = json.loads(failed_resp.body)
        assert failed_body["office_nvr_ch2"]["source_type"] == "nvr"
        assert failed_body["yard_cam"]["source_type"] == "camera"
        assert failed_body["yard_cam"]["failed"] is True

    def test_shared_host_across_active_and_failed_resolves_to_nvr(self) -> None:
        """Two cameras sharing an IP across active + failed both resolve to 'nvr'."""
        with tempfile.TemporaryDirectory():
            active_cam = MockCamera(
                vis=self.vis,
                identifier="dock_east",
                name="Dock East",
                config={"host": "10.0.0.50"},
            )
            active_cam.as_dict.return_value = {
                "identifier": "dock_east",
                "name": "Dock East",
            }
            failed_cam = SimpleNamespace(
                identifier="dock_west",
                name="Dock West",
                config={"host": "10.0.0.50"},
                as_dict=lambda: {
                    "identifier": "dock_west",
                    "name": "Dock West",
                    "failed": True,
                },
            )
            fake_failed_entry = SimpleNamespace(error_instance=failed_cam)
            with (
                patch.object(
                    self.vis.domain_registry,
                    "get_failed",
                    return_value={"dock_west": fake_failed_entry},
                ),
                patch(
                    "tns.components.webserver.request_handler.TNSRequestHandler._get_cameras",
                    return_value={"dock_east": active_cam},
                ),
            ):
                resp = self.fetch("/api/v1/cameras")

            assert resp.code == HTTPStatus.OK
            body = json.loads(resp.body)
            assert body["dock_east"]["source_type"] == "nvr"
