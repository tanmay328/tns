"""Tests for /api/v1/direct (cameras connected without an NVR / DVR)."""

from __future__ import annotations

import json
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from ruamel.yaml import YAML

from tests.components.webserver.common import TestAppBaseAuth
from tns import TNS
from tns.components.storage import Storage
from tns.components.storage.const import COMPONENT as STORAGE_COMPONENT
from tns.components.webserver.api.v1 import direct
from tns.components.webserver.auth import Role, User
from tns.helpers.direct_undo import forget_snapshots, undoable_cameras
from tns.helpers.storage import Storage as FileStorage

if TYPE_CHECKING:
    from collections.abc import Iterator

NVR_HOST = "192.0.2.10"
MODULE = "tns.components.webserver.api.v1.direct"
REQUEST_HANDLER = "tns.components.webserver.request_handler.TNSRequestHandler"
CAMERAS_MODULE = "tns.components.webserver.api.v1.cameras"

NVR_CONFIG = f"""\
# keep this comment
ffmpeg:
  camera:
    site_ch1:
      name: Gate
      host: {NVR_HOST}
      port: 554
      path: /unicast/c1/s0/live
      username: nvradmin
      password: nvr-secret
      stream_format: rtsp
      substream:
        path: /unicast/c1/s1/live
        port: 5540
        stream_format: rtsp
      recorder:
        lookback: 7
    site_ch2:
      name: Yard
      host: {NVR_HOST}
      port: 554
      path: /unicast/c2/s0/live
      username: nvradmin
      password: nvr-secret
nvr:
  site_ch1:
  site_ch2:
go2rtc:
  streams:
    site_ch1:
      - rtsp://nvradmin:nvr-secret@{NVR_HOST}:554/unicast/c1/s0/live
    site_ch1__sub:
      - rtsp://nvradmin:nvr-secret@{NVR_HOST}:5540/unicast/c1/s1/live
    site_ch2:
      - rtsp://nvradmin:nvr-secret@{NVR_HOST}:554/unicast/c2/s0/live
onvif:
  cameras:
    site_ch1:
      port: 8000
      username: nvradmin
      password: nvr-secret
  motion_detector:
    cameras:
      site_ch1:
        channel_token: VideoSource_1
"""


@pytest.fixture(autouse=True)
def isolate_direct_api() -> Iterator[None]:
    """No PostgreSQL, network, ffprobe, or undo state shared between tests."""

    def _fake_storage_setup(vis: TNS, _config: object) -> bool:
        storage = MagicMock(spec=Storage)
        storage.camera_requested_files_count = {}
        vis.data[STORAGE_COMPONENT] = storage
        return True

    direct._UNDO_SNAPSHOTS.clear()
    _undo_file().unlink(missing_ok=True)
    with (
        patch("tns.components.storage.config._check_path_exists"),
        patch("tns.components.storage.setup", side_effect=_fake_storage_setup),
        patch.object(TNS, "start_event_writer"),
        patch(f"{MODULE}.lookup_neighbor_mac", return_value=None),
        patch(f"{MODULE}.resolve_onvif_port", return_value=8899),
        patch(
            f"{CAMERAS_MODULE}.resolve_onvif_port",
            side_effect=lambda _host, port, **_kwargs: port,
        ),
        patch(f"{MODULE}.load_camera_sources", return_value={}),
        patch(f"{MODULE}.record_camera_sources_safe"),
        patch(
            f"{MODULE}.probe_camera_stream",
            return_value={"status": "online", "error": None},
        ),
    ):
        yield
    direct._UNDO_SNAPSHOTS.clear()


def _undo_file() -> Path:
    return Path(FileStorage(None, "direct_undo").path)


def _plain(text: str) -> Any:
    """Return settings with their !secret references, but without comments."""
    yaml = YAML(typ="safe")
    yaml.constructor.add_constructor("!secret", lambda _loader, node: f"@{node.value}")
    return yaml.load(text)


def _load(path: Path) -> dict[str, Any]:
    return YAML(typ="safe").load(path.read_text(encoding="utf-8")) or {}


def _camera(number: int, **overrides: Any) -> dict[str, Any]:
    return direct.BULK_CAMERA_SCHEMA(
        {
            "identifier": f"cam_{number}",
            "name": f"Camera {number}",
            "host": f"198.51.100.{number}",
            "path": "/media/video1",
            "substream_path": "/media/video2",
            "username": "admin",
            "password": f"pw{number}",
            **overrides,
        }
    )


def _bulk(path: Path, cameras: list[dict[str, Any]], **shared: Any) -> dict[str, Any]:
    return direct._add_cameras_to_config(str(path), {"cameras": cameras, **shared})


def _move(number: int = 1, **overrides: Any) -> dict[str, Any]:
    camera = direct.MIGRATE_SCHEMA(
        {
            "cameras": [
                {
                    "identifier": f"site_ch{number}",
                    "host": f"198.51.100.{number}",
                    "path": "/media/video1",
                    "substream_path": "/media/video2",
                    "username": "camadmin",
                    "password": "cam-secret",
                    **overrides,
                }
            ]
        }
    )
    return camera["cameras"][0]


@pytest.mark.parametrize("count", [1, 3, 20])
def test_bulk_add_keeps_each_cameras_own_connection(tmp_path: Path, count: int) -> None:
    """N cameras are written in one save, each with its own host and login."""
    cfg = tmp_path / "config.yaml"
    cameras = [_camera(n, device={"serial": f"SN{n}"}) for n in range(1, count + 1)]
    with (
        patch(f"{MODULE}._atomic_write_yaml", wraps=direct._atomic_write_yaml) as write,
        patch(f"{MODULE}.record_camera_sources_safe") as record,
    ):
        result = _bulk(cfg, cameras)

    assert len(result["added"]) == count
    assert result["skipped"] == []
    assert write.call_count == 1
    assert record.call_count == 1
    data = _load(cfg)
    for number in range(1, count + 1):
        entry = data["ffmpeg"]["camera"][f"cam_{number}"]
        assert entry["host"] == f"198.51.100.{number}"
        assert entry["password"] == f"pw{number}"
        assert data["onvif"]["cameras"][f"cam_{number}"]["port"] == 8899
        assert f"cam_{number}" in data["nvr"]
        assert f"cam_{number}__sub" in data["go2rtc"]["streams"]
    source = record.call_args.args[1]["cam_1"]
    assert source == {
        "source_type": "camera",
        "connection": "onvif",
        "device": {"serial": "SN1"},
    }


def test_bulk_add_skips_bad_cameras_and_adds_the_rest(tmp_path: Path) -> None:
    """Duplicates, bad IDs and bad ports are reported; good cameras still land."""
    cfg = tmp_path / "config.yaml"
    _bulk(cfg, [_camera(1)])
    result = _bulk(
        cfg,
        [
            _camera(1, identifier="other_id"),
            _camera(2, identifier="cam_1"),
            _camera(3, identifier="Bad Id!"),
            _camera(4, onvif_port="nonsense"),
            _camera(5),
        ],
    )
    assert [cam["identifier"] for cam in result["added"]] == ["cam_5"]
    reasons = {cam["identifier"]: cam["reason"] for cam in result["skipped"]}
    assert set(reasons) == {"other_id", "cam_1", "Bad Id!", "cam_4"}
    assert reasons["other_id"] == "Already added as 'cam_1'"
    assert set(_load(cfg)["ffmpeg"]["camera"]) == {"cam_1", "cam_5"}


def test_bulk_add_writes_nothing_when_every_camera_is_skipped(tmp_path: Path) -> None:
    """A request that adds nothing leaves the config file alone."""
    cfg = tmp_path / "config.yaml"
    result = _bulk(cfg, [_camera(1, identifier="Bad Id!")])
    assert result["added"] == []
    assert not cfg.exists()


def test_bulk_add_without_onvif(tmp_path: Path) -> None:
    """An RTSP-only camera never gets an ONVIF entry or a port scan."""
    cfg = tmp_path / "config.yaml"
    with patch(f"{MODULE}.resolve_onvif_port") as resolve:
        _bulk(cfg, [_camera(1, enable_onvif=False, connection="rtsp")])
    resolve.assert_not_called()
    assert "onvif" not in _load(cfg)


def test_migrate_keeps_id_and_replaces_connection(tmp_path: Path) -> None:
    """The camera ID, name and recorder settings survive; the NVR login does not."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    with patch(f"{MODULE}.record_camera_sources_safe") as record:
        result = direct._migrate_cameras(str(cfg), [_move()])

    assert [cam["identifier"] for cam in result["migrated"]] == ["site_ch1"]
    assert result["failed"] == []
    assert "# keep this comment" in cfg.read_text(encoding="utf-8")
    data = _load(cfg)
    entry = data["ffmpeg"]["camera"]["site_ch1"]
    assert entry["name"] == "Gate"
    assert entry["recorder"] == {"lookback": 7}
    assert (entry["host"], entry["path"]) == ("198.51.100.1", "/media/video1")
    assert entry["substream"] == {
        "path": "/media/video2",
        "port": 554,
        "stream_format": "rtsp",
    }
    assert data["go2rtc"]["streams"]["site_ch1"] == [
        "rtsp://camadmin:cam-secret@198.51.100.1:554/media/video1"
    ]
    assert data["go2rtc"]["streams"]["site_ch1__sub"] == [
        "rtsp://camadmin:cam-secret@198.51.100.1:554/media/video2"
    ]
    assert data["onvif"]["cameras"]["site_ch1"]["port"] == 8899
    assert data["onvif"]["cameras"]["site_ch1"]["password"] == "cam-secret"
    assert not data["onvif"]["motion_detector"]["cameras"]["site_ch1"]
    assert data["ffmpeg"]["camera"]["site_ch2"]["host"] == NVR_HOST

    source = record.call_args.args[1]["site_ch1"]
    assert source["source_type"] == "camera"
    assert source["migrated_from"]["host"] == NVR_HOST
    assert "nvr-secret" not in json.dumps(source)


def test_migrate_never_reuses_the_recorder_password(tmp_path: Path) -> None:
    """A blank camera password must not fall back to the recorder's."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    direct._migrate_cameras(str(cfg), [_move(username="viewer", password="")])
    data = _load(cfg)
    assert "password" not in data["ffmpeg"]["camera"]["site_ch1"]
    streams = data["go2rtc"]["streams"]
    assert "nvr-secret" not in json.dumps(
        [streams["site_ch1"], streams["site_ch1__sub"]]
    )


def test_migrate_isolates_failures(tmp_path: Path) -> None:
    """A camera that does not play stays on its recorder; others move."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")

    def _probe(host: str, *_args: Any) -> dict[str, Any]:
        if host.endswith(".1"):
            return {"status": "auth_error", "error": "Wrong password"}
        return {"status": "online", "error": None}

    with patch(f"{MODULE}.probe_camera_stream", side_effect=_probe):
        result = direct._migrate_cameras(str(cfg), [_move(1), _move(2)])
    assert [cam["identifier"] for cam in result["migrated"]] == ["site_ch2"]
    assert result["failed"] == [{"identifier": "site_ch1", "reason": "Wrong password"}]
    assert _load(cfg)["ffmpeg"]["camera"]["site_ch1"]["host"] == NVR_HOST


def test_migrate_rejects_same_camera_for_two_channels(tmp_path: Path) -> None:
    """Two channels cannot be paired with one physical camera stream."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    result = direct._migrate_cameras(
        str(cfg), [_move(1), _move(2, host="198.51.100.1")]
    )
    assert len(result["migrated"]) == 1
    assert "already used by 'site_ch1'" in result["failed"][0]["reason"]


@pytest.mark.parametrize(
    ("entry", "carried"),
    [
        (
            "{channel_token: V, area: 0.2, fallback_to_mog2: no, fps: 2}",
            {"area": 0.2, "fps": 2},
        ),
        ("", {}),
    ],
)
def test_motion_detection_stays_on_without_onvif(
    tmp_path: Path, entry: str, carried: dict[str, Any]
) -> None:
    """This PC takes over from the recorder, and undo gives it back."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        NVR_CONFIG.replace(
            "site_ch1:\n        channel_token: VideoSource_1", f"site_ch1: {entry}"
        ),
        encoding="utf-8",
    )
    before = _load(cfg)
    result = direct._migrate_cameras(
        str(cfg), [_move(enable_onvif=False, connection="rtsp")]
    )
    assert result["migrated"][0]["motion_on_this_pc"] is True
    moved = _load(cfg)
    assert moved["mog2"]["motion_detector"]["cameras"] == {"site_ch1": carried}

    direct._undo_migration(str(cfg), ["site_ch1"])
    assert _load(cfg) == before


def test_motion_on_this_pc_is_not_part_of_the_connection(tmp_path: Path) -> None:
    """Undo keeps the motion settings of a camera that this PC analysed anyway."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        NVR_CONFIG.partition("  motion_detector:")[0]
        + "mog2:\n  motion_detector:\n    cameras:\n      site_ch1: {area: 0.2}\n",
        encoding="utf-8",
    )
    result = direct._migrate_cameras(
        str(cfg), [_move(enable_onvif=False, connection="rtsp")]
    )
    assert result["migrated"][0]["motion_on_this_pc"] is False
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("area: 0.2", "area: 0.3"),
        encoding="utf-8",
    )
    direct._undo_migration(str(cfg), ["site_ch1"])
    cameras = _load(cfg)["mog2"]["motion_detector"]["cameras"]
    assert cameras == {"site_ch1": {"area": 0.3}}


def test_undo_restores_connection_but_keeps_later_edits(tmp_path: Path) -> None:
    """Undo puts the NVR connection back without reverting newer settings."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    before = _load(cfg)
    direct._migrate_cameras(str(cfg), [_move(enable_onvif=False, connection="rtsp")])
    moved = _load(cfg)
    assert "onvif" not in moved
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("name: Gate", "name: Main gate"),
        encoding="utf-8",
    )

    result = direct._undo_migration(str(cfg), ["site_ch1"])
    assert result["restored"] == ["site_ch1"]
    assert result["results"][0]["go2rtc"]["url"].endswith("/unicast/c1/s0/live")
    before["ffmpeg"]["camera"]["site_ch1"]["name"] = "Main gate"
    assert _load(cfg) == before

    again = direct._undo_migration(str(cfg), ["site_ch1"])
    assert again["restored"] == []
    assert again["failed"][0]["identifier"] == "site_ch1"


@pytest.mark.parametrize("password", ["password: nvr-secret", "password: !secret nvr"])
def test_undo_works_after_a_restart_without_a_saved_login(
    tmp_path: Path, password: str
) -> None:
    """The login comes from another camera that is still on the recorder."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        NVR_CONFIG.replace("password: nvr-secret", password), encoding="utf-8"
    )
    (tmp_path / "secrets.yaml").write_text("nvr: nvr-secret", encoding="utf-8")
    before = cfg.read_text(encoding="utf-8")
    direct._migrate_cameras(str(cfg), [_move()])

    saved = _undo_file().read_text(encoding="utf-8")
    assert "nvr-secret" not in saved
    assert "nvradmin" not in saved
    assert undoable_cameras(None) == {"site_ch1"}

    direct._UNDO_SNAPSHOTS.clear()
    result = direct._undo_migration(str(cfg), ["site_ch1"])
    assert (result["restored"], result["failed"]) == (["site_ch1"], [])
    assert _plain(cfg.read_text(encoding="utf-8")) == _plain(before)
    assert undoable_cameras(None) == set()


def test_undo_after_a_restart_says_when_the_login_is_gone(tmp_path: Path) -> None:
    """Without another camera on the recorder nobody knows its login."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    direct._migrate_cameras(str(cfg), [_move(1), _move(2)])
    moved = cfg.read_text(encoding="utf-8")
    direct._UNDO_SNAPSHOTS.clear()

    result = direct._undo_migration(str(cfg), ["site_ch1"])
    assert result["restored"] == []
    assert NVR_HOST in result["failed"][0]["reason"]
    assert cfg.read_text(encoding="utf-8") == moved
    assert undoable_cameras(None) == {"site_ch1", "site_ch2"}


def test_undo_is_not_saved_when_an_address_contains_the_password(
    tmp_path: Path,
) -> None:
    """Some recorders take the login as a part of the path."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        NVR_CONFIG.replace("/unicast/c1/s0/live", "/live?pw=nvr-secret"),
        encoding="utf-8",
    )
    direct._migrate_cameras(str(cfg), [_move(1), _move(2)])
    assert undoable_cameras(None) == {"site_ch2"}
    assert "nvr-secret" not in _undo_file().read_text(encoding="utf-8")
    # Until TNS restarts it still works
    assert direct._undo_migration(str(cfg), ["site_ch1"])["restored"] == ["site_ch1"]


def test_removed_camera_can_not_be_moved_back(tmp_path: Path) -> None:
    """A new camera may get the same ID."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    direct._migrate_cameras(str(cfg), [_move(1), _move(2)])
    forget_snapshots(None, ["site_ch1", "unknown"])
    assert undoable_cameras(None) == {"site_ch2"}


def test_undo_refuses_when_the_camera_changed_since(tmp_path: Path) -> None:
    """A camera re-pointed after the move is not overwritten by undo."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(NVR_CONFIG, encoding="utf-8")
    direct._migrate_cameras(str(cfg), [_move()])
    cfg.write_text(
        cfg.read_text(encoding="utf-8").replace("198.51.100.1", "198.51.100.77"),
        encoding="utf-8",
    )
    result = direct._undo_migration(str(cfg), ["site_ch1"])
    assert result["restored"] == []
    assert _load(cfg)["ffmpeg"]["camera"]["site_ch1"]["host"] == "198.51.100.77"


def test_configured_preview_uses_the_substream_and_secrets(tmp_path: Path) -> None:
    """An existing camera is previewed through its own stored connection."""
    cfg = tmp_path / "config.yaml"
    cfg.write_text(
        NVR_CONFIG.replace("password: nvr-secret", "password: !secret nvr_pw", 1),
        encoding="utf-8",
    )
    (tmp_path / "secrets.yaml").write_text("nvr_pw: from-secrets", encoding="utf-8")
    with patch(f"{MODULE}.grab_preview_jpeg", return_value=b"x") as grab:
        assert direct._grab_configured_preview(str(cfg), "site_ch1") == b"x"
        assert direct._grab_configured_preview(str(cfg), "missing") is None
    grab.assert_called_once_with(
        NVR_HOST, 5540, "/unicast/c1/s1/live", "nvradmin", "from-secrets"
    )


class TestDirectAPI(TestAppBaseAuth):
    """HTTP contract and access control."""

    def _post(self, path: str, body: dict[str, Any]) -> Any:
        return self.fetch_with_auth(
            f"/api/v1/direct/{path}", method="POST", body=json.dumps(body)
        )

    def test_every_route_is_admin_only(self) -> None:
        """Other roles and anonymous callers are refused on every route."""
        for route in direct.DirectAPIHandler.routes:
            path = f"/api/v1{route['path_pattern']}"
            assert self.fetch(path, method="POST", body="{}").code == (
                HTTPStatus.UNAUTHORIZED
            )
            for role in (Role.READ, Role.WRITE):
                user = User(name="U", username="u", password="pw", role=role)
                with (
                    patch(
                        f"{REQUEST_HANDLER}.current_user",
                        new_callable=PropertyMock,
                        return_value=user,
                    ),
                    patch(
                        f"{REQUEST_HANDLER}.validate_access_token", return_value=True
                    ),
                ):
                    resp = self.fetch_with_auth(path, method="POST", body="{}")
                assert resp.code == HTTPStatus.FORBIDDEN, path

    def test_bulk_reloads_once_and_rejects_empty(self) -> None:
        """One reload per request; an empty list or bad host is a 400."""
        camera = {
            "identifier": "cam_1",
            "name": "Camera 1",
            "host": "198.51.100.1",
            "path": "/a",
        }
        saved = {"added": [{"identifier": "cam_1"}], "skipped": []}
        with (
            patch(f"{MODULE}._add_cameras_to_config", return_value=saved),
            patch(f"{MODULE}.reload_config") as reload_mock,
        ):
            assert self._post("bulk", {"cameras": [camera]}).code == HTTPStatus.CREATED
            assert reload_mock.call_count == 1
            assert self._post("bulk", {"cameras": []}).code == HTTPStatus.BAD_REQUEST
            bad = {**camera, "host": "1.2.3.4/x?y"}
            assert self._post("bulk", {"cameras": [bad]}).code == HTTPStatus.BAD_REQUEST

    def test_preview_returns_inline_image_or_null(self) -> None:
        """A failed grab is an empty preview, not an error."""
        body = {"host": "198.51.100.1", "path": "/a"}
        for grabbed, expected in (
            (b"jpg", "data:image/jpeg;base64,anBn"),
            (None, None),
        ):
            with patch(f"{MODULE}.grab_preview_jpeg", return_value=grabbed):
                resp = self._post("preview", body)
            assert resp.code == HTTPStatus.OK
            assert json.loads(resp.body)["image"] == expected

    def test_channel_sources_unknown_host_is_404(self) -> None:
        """A host with no configured channels is not probed."""
        with patch(f"{MODULE}._load_config", return_value=(None, {})):
            resp = self._post("channel-sources", {"host": NVR_HOST})
        assert resp.code == HTTPStatus.NOT_FOUND

    def test_migrate_applies_go2rtc_and_hides_internals(self) -> None:
        """Internal go2rtc payloads (with logins) never reach the client."""
        outcome = {
            "migrated": [{"identifier": "site_ch1"}],
            "failed": [],
            "results": [{"go2rtc": {"url": "rtsp://a:secret@h/x"}}],
        }
        with (
            patch(f"{MODULE}._migrate_cameras", return_value=outcome),
            patch(f"{MODULE}.apply_saved_connections") as apply_mock,
        ):
            resp = self._post(
                "migrate",
                {"cameras": [{"identifier": "site_ch1", "host": "h", "path": "/x"}]},
            )
        assert resp.code == HTTPStatus.OK
        assert b"secret" not in resp.body
        assert apply_mock.call_count == 1
