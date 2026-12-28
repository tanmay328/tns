"""Tests for the space that 24/7 recordings need, and for keeping them."""

from __future__ import annotations

import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
from ruamel.yaml import YAML

from tns.components.webserver.api.v1 import cameras as cameras_api
from tns.components.webserver.api.v1.nvr import _add_nvr_channels_to_config
from tns.components.storage.models import Files
from tns.helpers import recording_space, utcnow
from tns.helpers.disk_space import GB

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from sqlalchemy.orm import Session

RECORDER_OFF = {"continuous_recording": False}


def _load(path: Path) -> dict[str, Any]:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8"))


def _camera(**settings: Any) -> dict[str, Any]:
    return cameras_api.ADD_CAMERA_SCHEMA(
        {
            "identifier": "gate",
            "name": "Gate",
            "host": "192.0.2.20",
            "path": "/main",
            "enable_onvif": False,
            **settings,
        }
    )


@pytest.fixture(name="config")
def fixture_config(tmp_path: Path) -> Path:
    """Return a configuration with cameras that do not record around the clock."""
    path = tmp_path / "config.yaml"
    folder = (tmp_path / "recordings").as_posix()
    path.write_text(
        "ffmpeg:\n  camera:\n"
        "    old: {name: Old, host: 192.0.2.10, path: /a}\n"
        "    chosen:\n      name: Chosen\n      host: 192.0.2.11\n      path: /a\n"
        "      recorder: {continuous_recording: true, lookback: 9}\n"
        "storage:\n  recorder:\n    tiers:\n"
        f"      - path: {folder}\n        events: {{max_age: {{days: 30}}}}\n",
        encoding="utf-8",
    )
    return path


def test_a_new_24_7_camera_is_kept_at_once(config: Path) -> None:
    """The storage rule comes with the camera, and nothing else changes."""
    storage = MagicMock()
    vis = SimpleNamespace(data={"storage": storage})
    with patch.object(cameras_api, "record_camera_sources_safe"):
        cameras_api._add_camera_to_config(
            str(config), _camera(continuous_recording=True), vis
        )
    data = _load(config)
    tier = data["storage"]["recorder"]["tiers"][0]
    assert tier["continuous"] == {"max_age": {"days": 7}}
    assert tier["events"] == {"max_age": {"days": 30}}
    assert tier["path"].rstrip("\\/").endswith("recordings")
    cameras = data["ffmpeg"]["camera"]
    assert cameras["gate"]["recorder"]["continuous_recording"] is True
    assert cameras["old"]["recorder"] == RECORDER_OFF
    assert cameras["chosen"]["recorder"] == {
        "continuous_recording": True,
        "lookback": 9,
    }
    storage.keep_continuous.assert_called_once_with({"days": 7})


@pytest.mark.parametrize("choice", [False, None])
def test_nothing_changes_without_24_7(config: Path, choice: bool | None) -> None:
    """Cameras that are only watched need no storage."""
    before = _load(config)
    with patch.object(cameras_api, "record_camera_sources_safe"):
        cameras_api._add_camera_to_config(
            str(config), _camera(continuous_recording=choice), None
        )
    after = _load(config)
    assert after["storage"] == before["storage"]
    assert after["ffmpeg"]["camera"]["old"] == before["ffmpeg"]["camera"]["old"]


def test_the_rule_of_the_user_stays(config: Path) -> None:
    """Somebody chose how long recordings are kept."""
    text = config.read_text(encoding="utf-8")
    config.write_text(
        f"{text}        continuous: {{max_age: {{days: 90}}}}\n", encoding="utf-8"
    )
    before = _load(config)
    with patch.object(cameras_api, "record_camera_sources_safe"):
        cameras_api._add_camera_to_config(
            str(config), _camera(continuous_recording=True), None
        )
    after = _load(config)
    assert after["storage"] == before["storage"]
    assert "recorder" not in after["ffmpeg"]["camera"]["old"]


def test_channels_of_a_large_recorder_are_kept(tmp_path: Path) -> None:
    """A clean installation records the 200th channel of a recorder."""
    path = tmp_path / "config.yaml"
    _add_nvr_channels_to_config(
        str(path),
        {
            "nvr_name": "Site",
            "host": "192.0.2.30",
            "path_template": "/Streaming/Channels/{ch}01",
            "channels": [{"channel": 199}, {"channel": 200}],
            "continuous_recording": True,
            "enable_onvif": False,
        },
        None,
    )
    data = _load(path)
    assert data["storage"]["recorder"]["tiers"][0]["continuous"]
    recorders = [c["recorder"] for c in data["ffmpeg"]["camera"].values()]
    assert recorders == [{"continuous_recording": True}] * 2
    assert "site_ch200" in data["ffmpeg"]["camera"]


@pytest.mark.parametrize("disk_action", ["warn", "delete_oldest"])
def test_recording_space(disk_action: str) -> None:
    """What is recorded already makes room for new recordings."""
    camera = {"effective_continuous_recording": True}
    settings = {
        "storage": {
            "recorder_path": "D:\\recordings\\",
            "disk": {"total_gb": 1000, "free_gb": 60},
            "continuous": {
                "enabled": True,
                "max_age_days": 7,
                "max_age_hours": 12,
                "max_size_gb": 0,
            },
        },
        "cameras": {
            "a": camera,
            "b": camera,
            "c": {"effective_continuous_recording": False},
        },
    }
    module = "tns.helpers.recording_space"
    with (
        patch(f"{module}.get_recording_settings", return_value=settings),
        patch(f"{module}._recorded", return_value=(100 * GB, {"a": 20, "c": 40})),
        patch(
            f"{module}.get_alert_settings",
            return_value={"disk_reserve_gb": 50, "disk_action": disk_action},
        ),
    ):
        space = recording_space.recording_space(None, "config.yaml")
    assert space == {
        "path": "D:\\recordings\\",
        "usable_bytes": 110 * GB,
        "bytes_per_day": {"a": 20, "b": None},
        "typical_bytes_per_day": 30,
        "keep_days": 7.5,
        "size_limit_bytes": None,
        "deletes_oldest": disk_action == "delete_oldest",
    }


def test_measured_recordings(get_db_session: Callable[[], Session]) -> None:
    """Only the last day of this folder counts, and only enough of it."""

    def _file(number: int, **values: Any) -> Files:
        return Files(
            **{
                "tier_id": 0,
                "tier_path": "D:\\",
                "camera_identifier": "a",
                "category": "recorder",
                "subcategory": "segments",
                "path": f"D:\\{number}.m4s",
                "directory": "D:\\",
                "filename": f"{number}.m4s",
                "size": 1000,
                "duration": 60.0,
                "orig_ctime": utcnow(),
                **values,
            }
        )

    long_ago = utcnow() - datetime.timedelta(days=3)
    with get_db_session() as session:
        session.add_all(
            [
                _file(1),
                _file(2, size=3000),
                _file(3, size=10**7, orig_ctime=long_ago),
                _file(4, camera_identifier="b", duration=5.0),
                _file(5, camera_identifier="b", tier_path="E:\\"),
                _file(6, subcategory="thumbnails"),
            ]
        )
        session.commit()
    vis = SimpleNamespace(
        data={"storage": SimpleNamespace(get_session=get_db_session)}
    )
    recorded, per_day = recording_space._recorded(vis, "D:\\")
    assert recorded == 1000 + 3000 + 10**7 + 1000
    assert per_day == {"a": 4000 / 120 * 86400, "b": int(2000 / 65 * 86400)}
